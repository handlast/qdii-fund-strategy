"""遗传算法优化regime检测：找到最优特征组合+阈值。

思路：
    1. 从市场数据构建特征（动量、波动率、VIX、利率等）
    2. 用CSI300回撤标注真实regime（训练目标）
    3. GA搜索最优特征权重+阈值，使regime分类的仓位收益最大化

支持多窗口对比（5/10/15/20年），验证特征稳健性。

用法：
    python scripts/regime_evolve.py
    python scripts/regime_evolve.py --years 10
    python scripts/regime_evolve.py --compare    # 5/10/15/20年对比
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.config import DATA_DIR

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
log = logging.getLogger(__name__)

INDEX_DIR = DATA_DIR / "raw" / "market" / "index"
MACRO_DIR = DATA_DIR / "raw" / "market" / "macro"
OUT_DIR = DATA_DIR / "factor" / "regime_evolved"


# ── 数据加载 ──────────────────────────────────────────────────────────────────


def load_market_data(years: int) -> pd.DataFrame:
    """加载市场数据，构建月度特征矩阵。

    Args:
        years: 回溯年数。

    Returns:
        DataFrame，index=月末日期，columns=特征。
    """
    # 加载CSI300
    csi = pd.read_csv(INDEX_DIR / "sh000300.csv", parse_dates=["date"])
    csi = csi.set_index("date").sort_index()
    csi = csi[csi.index >= pd.Timestamp.now() - pd.Timedelta(days=years * 365)]

    # 月末重采样
    monthly = csi["close"].resample("ME").last().dropna()
    monthly_ret = monthly.pct_change(fill_method=None)

    # 构建特征
    features = pd.DataFrame(index=monthly.index)

    # 特征1: 3月动量
    features["mom_3m"] = monthly.pct_change(3, fill_method=None) * 100

    # 特征2: 6月动量
    features["mom_6m"] = monthly.pct_change(6, fill_method=None) * 100

    # 特征3: 60日波动率（年化）
    daily_ret = csi["close"].pct_change(fill_method=None)
    vol_60d = daily_ret.rolling(60).std() * np.sqrt(252) * 100
    features["vol_60d"] = vol_60d.resample("ME").last()

    # 特征4: 最大回撤（近3月）
    def rolling_max_dd(s: pd.Series, window: int = 3) -> pd.Series:
        result = pd.Series(index=s.index, dtype=float)
        for i in range(window, len(s)):
            chunk = s.iloc[i - window:i]
            peak = chunk.cummax()
            dd = (chunk - peak) / peak
            result.iloc[i] = float(dd.min()) * 100
        return result

    features["max_dd_3m"] = rolling_max_dd(monthly, 3)

    # 加载宏观数据
    macro_features = _load_macro_features(monthly.index)
    features = features.join(macro_features, how="left")

    # 前向填充缺失值
    features = features.ffill().bfill()

    # 删除全为NaN的行
    features = features.dropna(how="all")

    return features


def _load_macro_features(dates: pd.DatetimeIndex) -> pd.DataFrame:
    """加载宏观数据并重采样到月末。"""
    macro = pd.DataFrame(index=dates)

    macro_files = {
        "vix": "VIX",
        "us10y": "US10Y",
        "dxy": "DXY",
        "crude_oil": "CrudeOil",
        "gold": "Gold",
        "yield_spread_cn": "YieldSpreadCN",
        "yield_spread_us": "YieldSpreadUS",
    }

    for filename, col_name in macro_files.items():
        path = MACRO_DIR / f"{filename}.csv"
        if not path.exists():
            continue
        df = pd.read_csv(path, parse_dates=["date"])
        df = df.set_index("date").sort_index()
        s = df["value"].resample("ME").last()
        macro[col_name] = s

    # 计算变化率
    for col in ["VIX", "US10Y", "DXY", "CrudeOil", "Gold", "YieldSpreadCN", "YieldSpreadUS"]:
        if col in macro.columns:
            macro[f"{col}_chg"] = macro[col].pct_change(3, fill_method=None) * 100

    return macro


# ── 标注真实regime ────────────────────────────────────────────────────────────


def label_regimes(
    csi_monthly: pd.Series,
    threshold_dd: float = -15,
    threshold_up: float = 15,
    window: int = 3,
) -> pd.Series:
    """用CSI300回撤/涨幅标注真实regime。

    Args:
        csi_monthly: CSI300月末收盘价。
        threshold_dd: 回撤阈值（%），低于此值标为bear。
        threshold_up: 涨幅阈值（%），高于此值标为bull。
        window: 动量窗口（月）。

    Returns:
        Series，value="bull"/"bear"/"neutral"。
    """
    peak = csi_monthly.cummax()
    dd_pct = (csi_monthly - peak) / peak * 100

    # 滚动涨幅
    mom = csi_monthly.pct_change(window, fill_method=None) * 100

    regimes = pd.Series("neutral", index=csi_monthly.index)

    # 熊市：从高点回撤超过阈值
    regimes[dd_pct < threshold_dd] = "bear"

    # 牛市：滚动涨幅超过阈值（且不在熊市）
    regimes[(mom > threshold_up) & (regimes != "bear")] = "bull"

    return regimes


# ── 遗传算法 ──────────────────────────────────────────────────────────────────


def evolve_regime(
    features: pd.DataFrame,
    true_regimes: pd.Series,
    generations: int = 30,
    population: int = 300,
) -> list[dict]:
    """用遗传算法搜索最优regime分类规则。

    个体编码：
        [w1, w2, ..., wn, threshold_bull, threshold_bear]
        w1~wn: 特征权重（0~1）
        threshold_bull: 牛市阈值
        threshold_bear: 熊市阈值

    适应度：regime分类准确率 × 仓位收益提升

    Returns:
        排序后的结果列表 [{weights, threshold_bull, threshold_bear, accuracy, fitness}]
    """
    from deap import algorithms, base, creator, tools

    # 准备数据
    feature_cols = [c for c in features.columns if features[c].notna().sum() > len(features) * 0.5]
    X = features[feature_cols].copy()
    X = X.replace([np.inf, -np.inf], np.nan).fillna(0).values
    y = true_regimes.reindex(features.index).fillna("neutral").values
    n_features = len(feature_cols)

    # 标准化特征
    from sklearn.preprocessing import StandardScaler
    scaler = StandardScaler()
    X_scaled = scaler.fit_transform(X)

    # 预计算月度收益（避免evaluate内重复读文件）
    csi = pd.read_csv(INDEX_DIR / "sh000300.csv", parse_dates=["date"]).set_index("date")["close"]
    csi_monthly = csi.resample("ME").last().reindex(features.index).ffill()
    monthly_rets = csi_monthly.pct_change(fill_method=None).fillna(0).values

    # 编码：[权重1..权重n, 阈值牛, 阈值熊]
    IND_SIZE = n_features + 2

    # DEAP设置
    if hasattr(creator, "FitnessMax"):
        del creator.FitnessMax
    if hasattr(creator, "Individual"):
        del creator.Individual

    creator.create("FitnessMax", base.Fitness, weights=(1.0,))
    creator.create("Individual", list, fitness=creator.FitnessMax)

    toolbox = base.Toolbox()
    toolbox.register("attr_float", np.random.uniform, 0, 1)
    toolbox.register("individual", tools.initRepeat, creator.Individual, toolbox.attr_float, n=IND_SIZE)
    toolbox.register("population", tools.initRepeat, list, toolbox.individual)

    def evaluate(individual: list[float]) -> tuple[float]:
        """评估适应度。"""
        weights = np.array(individual[:n_features])
        threshold_bull = individual[n_features] * 30 + 5      # 5~35%
        threshold_bear = -(individual[n_features + 1] * 25 + 5)  # -5~-30%

        # 加权评分
        scores = X_scaled @ weights
        scores = np.where(np.isfinite(scores), scores, 0)

        # 分类
        pred = np.where(scores > threshold_bull / 10, "bull",
                       np.where(scores < threshold_bear / 10, "bear", "neutral"))

        # 准确率
        accuracy = np.mean(pred == y)

        # 仓位收益（简化）：牛=100%，中性=100%，熊=30%
        position_map = {"bull": 1.0, "neutral": 1.0, "bear": 0.3}
        positions = np.array([position_map.get(p, 1.0) for p in pred])

        # 策略收益 = 仓位 × 市场收益
        strategy_ret = np.sum(positions * monthly_rets)
        buy_hold_ret = np.sum(monthly_rets)

        # 适应度 = 策略收益 / 买入持有收益（>1表示跑赢）
        if abs(buy_hold_ret) < 1e-8:
            fitness = accuracy
        else:
            fitness = accuracy * 0.3 + (strategy_ret / max(abs(buy_hold_ret), 0.01)) * 0.7

        return (fitness,)

    toolbox.register("evaluate", evaluate)
    toolbox.register("mate", tools.cxBlend, alpha=0.5)
    toolbox.register("mutate", tools.mutGaussian, mu=0, sigma=0.1, indpb=0.2)
    toolbox.register("select", tools.selTournament, tournsize=3)

    # 运行进化
    pop = toolbox.population(n=population)
    hof = tools.HallOfFame(50)

    log.info("开始regime遗传进化 (gen=%d, pop=%d, features=%d)...",
             generations, population, n_features)

    algorithms.eaSimple(pop, toolbox, cxpb=0.7, mutpb=0.2,
                        ngen=generations, halloffame=hof, verbose=False)

    # 提取结果
    results = []
    seen = set()
    for ind in hof:
        weights = list(ind[:n_features])
        threshold_bull = ind[n_features] * 30 + 5
        threshold_bear = -(ind[n_features + 1] * 25 + 5)

        # 去重（近似解）
        key = (round(threshold_bull, 1), round(threshold_bear, 1))
        if key in seen:
            continue
        seen.add(key)

        # 计算详细指标
        scores = X_scaled @ np.array(weights)
        pred = np.where(scores > threshold_bull / 10, "bull",
                       np.where(scores < threshold_bear / 10, "bear", "neutral"))
        accuracy = float(np.mean(pred == y))

        # 各regime准确率
        bull_mask = y == "bull"
        bear_mask = y == "bear"
        neutral_mask = y == "neutral"

        bull_acc = float(np.mean(pred[bull_mask] == "bull")) if bull_mask.any() else 0
        bear_acc = float(np.mean(pred[bear_mask] == "bear")) if bear_mask.any() else 0
        neutral_acc = float(np.mean(pred[neutral_mask] == "neutral")) if neutral_mask.any() else 0

        # 特征重要性（权重绝对值）
        feature_importance = sorted(
            zip(feature_cols, weights),
            key=lambda x: abs(x[1]),
            reverse=True,
        )

        results.append({
            "fitness": round(float(ind.fitness.values[0]), 6),
            "accuracy": round(accuracy, 4),
            "bull_accuracy": round(bull_acc, 4),
            "bear_accuracy": round(bear_acc, 4),
            "neutral_accuracy": round(neutral_acc, 4),
            "threshold_bull": round(threshold_bull, 2),
            "threshold_bear": round(threshold_bear, 2),
            "top_features": [
                {"name": name, "weight": round(w, 4)}
                for name, w in feature_importance[:5]
            ],
            "all_weights": {name: round(w, 4) for name, w in zip(feature_cols, weights)},
        })

    results.sort(key=lambda x: x["fitness"], reverse=True)
    log.info("进化完成: %d 个候选规则", len(results))
    return results


# ── 多窗口对比 ────────────────────────────────────────────────────────────────


def run_compare(years_list: list[int], generations: int, population: int) -> None:
    """多窗口对比运行。"""
    all_results: dict[int, list[dict]] = {}

    for years in years_list:
        print(f"\n{'='*70}")
        print(f"  窗口: {years}年")
        print(f"{'='*70}")

        features = load_market_data(years)
        csi = pd.read_csv(INDEX_DIR / "sh000300.csv", parse_dates=["date"])
        csi = csi.set_index("date").sort_index()
        csi_monthly = csi["close"].resample("ME").last()
        csi_monthly = csi_monthly[csi_monthly.index >= features.index[0]]
        true_regimes = label_regimes(csi_monthly)

        # 样本充足性检查
        regime_counts = true_regimes.value_counts()
        if regime_counts.get("bull", 0) < 5 or regime_counts.get("bear", 0) < 5:
            print(f"  [WARN] 样本不足: {dict(regime_counts)}, 结果可信度低")

        # 打印regime分布
        regime_counts = true_regimes.value_counts()
        print(f"  Regime分布: {dict(regime_counts)}")

        results = evolve_regime(features, true_regimes, generations, population)
        all_results[years] = results

        # 打印Top 3
        for i, r in enumerate(results[:3], 1):
            print(f"\n  Top {i}: fitness={r['fitness']:.4f} accuracy={r['accuracy']:.2%}")
            print(f"    牛市阈值={r['threshold_bull']:.1f}% 熊市阈值={r['threshold_bear']:.1f}%")
            print(f"    牛准确率={r['bull_accuracy']:.2%} 熊准确率={r['bear_accuracy']:.2%}")
            print(f"    Top特征: {', '.join(f['name']+'('+str(f['weight'])+')' for f in r['top_features'])}")

    # 保存对比结果
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out_file = OUT_DIR / f"regime_compare_{date.today().isoformat()}.json"
    out_data = {
        "date": date.today().isoformat(),
        "windows": years_list,
        "results": {str(y): r[:5] for y, r in all_results.items()},
    }
    out_file.write_text(json.dumps(out_data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n保存: {out_file}")

    # 稳健性分析
    print(f"\n{'='*70}")
    print(f"  稳健性分析：跨窗口特征一致性")
    print(f"{'='*70}")
    _analyze_robustness(all_results)


def _analyze_robustness(all_results: dict[int, list[dict]]) -> None:
    """分析跨窗口特征一致性。"""
    # 收集每个窗口的Top 1特征
    top_features: dict[int, list[str]] = {}
    for years, results in all_results.items():
        if results:
            top_features[years] = [f["name"] for f in results[0]["top_features"][:3]]

    # 统计特征出现频率
    feature_freq: dict[str, int] = {}
    for years, feats in top_features.items():
        for f in feats:
            feature_freq[f] = feature_freq.get(f, 0) + 1

    n_windows = len(top_features)
    print(f"\n  各窗口Top 3特征:")
    for years, feats in top_features.items():
        print(f"    {years}年: {', '.join(feats)}")

    print(f"\n  特征出现频率 ({n_windows}个窗口):")
    for feat, count in sorted(feature_freq.items(), key=lambda x: -x[1]):
        bar = "#" * count
        robust = "★ 稳健" if count >= n_windows * 0.75 else "  普通"
        print(f"    {feat:<20s} {count}/{n_windows}  {bar}  {robust}")


# ── CLI ───────────────────────────────────────────────────────────────────────


def main() -> None:
    parser = argparse.ArgumentParser(description="遗传算法优化regime检测")
    parser.add_argument("--years", type=int, default=10, help="回溯年数")
    parser.add_argument("--generations", type=int, default=30, help="进化代数")
    parser.add_argument("--population", type=int, default=300, help="种群大小")
    parser.add_argument("--compare", action="store_true", help="多窗口对比(5/10/15/20)")
    args = parser.parse_args()

    if args.compare:
        run_compare([5, 10, 15, 20], args.generations, args.population)
    else:
        features = load_market_data(args.years)
        csi = pd.read_csv(INDEX_DIR / "sh000300.csv", parse_dates=["date"])
        csi = csi.set_index("date").sort_index()
        csi_monthly = csi["close"].resample("ME").last()
        csi_monthly = csi_monthly[csi_monthly.index >= features.index[0]]
        true_regimes = label_regimes(csi_monthly)

        results = evolve_regime(features, true_regimes, args.generations, args.population)

        print(f"\n{'='*70}")
        print(f"  Regime GA优化 Top 5")
        print(f"{'='*70}")
        for i, r in enumerate(results[:5], 1):
            print(f"\n  {i}. fitness={r['fitness']:.4f} accuracy={r['accuracy']:.2%}")
            print(f"     牛市阈值={r['threshold_bull']:.1f}% 熊市阈值={r['threshold_bear']:.1f}%")
            print(f"     牛={r['bull_accuracy']:.2%} 熊={r['bear_accuracy']:.2%} 中性={r['neutral_accuracy']:.2%}")
            print(f"     特征: {', '.join(f['name']+'('+str(f['weight'])+')' for f in r['top_features'])}")

        OUT_DIR.mkdir(parents=True, exist_ok=True)
        out_file = OUT_DIR / f"regime_evolved_{date.today().isoformat()}.json"
        out_data = {
            "date": date.today().isoformat(),
            "years": args.years,
            "generations": args.generations,
            "population": args.population,
            "results": results[:10],
        }
        out_file.write_text(json.dumps(out_data, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\n保存: {out_file}")


if __name__ == "__main__":
    main()
