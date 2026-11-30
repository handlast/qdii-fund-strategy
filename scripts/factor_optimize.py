"""用优化算法优化tsfresh因子组合权重。

4种优化器对比：
  - Adam: 自适应学习率
  - AdamW: Adam + 权重衰减（解耦正则化）
  - Momentum: SGD + 动量
  - Simulated Annealing: 全局搜索，不怕局部最优

目标：找到权重向量 w，使组合因子 f = X @ w 的截面ICIR最大化。

用法：
    python scripts/factor_optimize.py
    python scripts/factor_optimize.py --epochs 200 --lr 0.01
    python scripts/factor_optimize.py --optimizer adamw --seed 42
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

import numpy as np
import pandas as pd
from scipy import stats
from core.config import DATA_DIR

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
log = logging.getLogger(__name__)

NAV_DIR = DATA_DIR / "nav"
TSFRESH_DIR = DATA_DIR / "factor" / "tsfresh"
OUT_DIR = DATA_DIR / "factor" / "optimized"


# ── 数据加载 ────────────────────────────────────────────────────────────────

def load_features_and_returns(
    forward_days: int = 20,
    min_funds: int = 30,
) -> tuple[np.ndarray, np.ndarray, list[str], list[str], list[pd.Timestamp]]:
    """加载tsfresh特征矩阵和对应的截面前瞻收益。

    Returns:
        (X, Y, feature_names, fund_codes, dates)
        X: (n_dates, n_funds, n_features) — 每个截面日期的特征矩阵
        Y: (n_dates, n_funds) — 每个截面日期的前瞻收益
    """
    feat_file = TSFRESH_DIR / "tsfresh_features.csv"
    if not feat_file.exists():
        log.error("找不到 tsfresh_features.csv，先跑 factor_tsfresh.py")
        sys.exit(1)

    features = pd.read_csv(feat_file, index_col=0)
    feature_names = list(features.columns)
    fund_codes = list(features.index)
    log.info("加载特征: %d 基金, %d 特征", len(fund_codes), len(feature_names))

    # 加载NAV宽表
    nav_data: dict[str, pd.Series] = {}
    for f in NAV_DIR.glob("*.csv"):
        code = f.stem
        if code not in fund_codes:
            continue
        try:
            df = pd.read_csv(f, parse_dates=["date"]).sort_values("date")
            if len(df) >= 252:
                nav_data[code] = df.set_index("date")["nav"]
        except Exception:
            continue

    nav_wide = pd.DataFrame(nav_data).sort_index().ffill()
    log.info("NAV宽表: %d 日期, %d 基金", len(nav_wide), len(nav_wide.columns))

    # 月度截面日期
    monthly = nav_wide.index.to_period("M").unique()
    month_ends: list[pd.Timestamp] = []
    for period in monthly:
        mask = nav_wide.index.to_period("M") == period
        if mask.any():
            month_ends.append(nav_wide.index[mask][-1])

    # 构建截面数据
    X_list: list[np.ndarray] = []
    Y_list: list[np.ndarray] = []
    valid_dates: list[pd.Timestamp] = []

    feature_arr = features.values  # (n_funds, n_features)

    for dt in month_ends:
        if dt not in nav_wide.index:
            continue
        cur = nav_wide.loc[dt]
        future_dates = nav_wide.index[nav_wide.index > dt]
        if len(future_dates) < forward_days:
            continue
        fwd = nav_wide.loc[future_dates[forward_days - 1]]

        # 找有效基金（有NAV且有特征）
        valid_mask = []
        returns = []
        for i, code in enumerate(fund_codes):
            if code not in nav_wide.columns:
                valid_mask.append(False)
                continue
            c = cur.get(code)
            f = fwd.get(code)
            if pd.isna(c) or pd.isna(f) or c <= 0:
                valid_mask.append(False)
                continue
            valid_mask.append(True)
            returns.append(f / c - 1)

        if sum(valid_mask) < min_funds:
            continue

        X_list.append(feature_arr[valid_mask])
        Y_list.append(np.array(returns))
        valid_dates.append(dt)

    log.info("有效截面: %d 个月, 平均 %d 基金/月",
             len(valid_dates), int(np.mean([len(y) for y in Y_list])))

    return X_list, Y_list, feature_names, fund_codes, valid_dates


# ── 目标函数 ─────────────────────────────────────────────────────────────────

def compute_icir(
    X_list: list[np.ndarray],
    Y_list: list[np.ndarray],
    w: np.ndarray,
) -> tuple[float, list[float]]:
    """计算组合因子的截面ICIR。

    Returns:
        (icir, ics) — ICIR值和每月IC列表。
    """
    ics: list[float] = []
    for X, Y in zip(X_list, Y_list):
        combined = X @ w  # (n_funds,)
        # Spearman rank IC
        if len(combined) < 10:
            continue
        ic, _ = stats.spearmanr(combined, Y)
        if not np.isnan(ic):
            ics.append(ic)

    if len(ics) < 3:
        return 0.0, ics

    arr = np.array(ics)
    mean_ic = arr.mean()
    std_ic = arr.std()
    icir = mean_ic / std_ic if std_ic > 1e-10 else 0.0
    return icir, ics


def compute_objective(
    X_list: list[np.ndarray],
    Y_list: list[np.ndarray],
    w: np.ndarray,
    l2_lambda: float = 0.01,
) -> float:
    """目标函数：ICIR - L2正则。"""
    icir, _ = compute_icir(X_list, Y_list, w)
    l2 = l2_lambda * np.sum(w ** 2)
    return icir - l2


def numerical_gradient(
    X_list: list[np.ndarray],
    Y_list: list[np.ndarray],
    w: np.ndarray,
    eps: float = 1e-4,
    l2_lambda: float = 0.01,
    batch_size: int = 64,
) -> np.ndarray:
    """中心差分梯度，按特征批量评估以避免重复遍历窗口。

    ``batch_size`` 限制一次构造的候选权重数，避免特征数较大时把所有
    ``2 * n_features`` 个候选同时放进矩阵；现有调用不传该参数时保持
    原有接口和数值定义。
    """
    w = np.asarray(w, dtype=float)
    if w.ndim != 1:
        raise ValueError("w must be a 1-D array")
    if eps <= 0:
        raise ValueError("eps must be positive")
    if batch_size <= 0:
        raise ValueError("batch_size must be positive")

    grad = np.zeros_like(w, dtype=float)
    for start in range(0, len(w), batch_size):
        stop = min(start + batch_size, len(w))
        indices = np.arange(start, stop)
        candidates = np.repeat(w[None, :], 2 * len(indices), axis=0)
        pair_indices = np.arange(len(indices))
        candidates[2 * pair_indices, indices] += eps
        candidates[2 * pair_indices + 1, indices] -= eps

        icirs, _ = _compute_icir_batch(X_list, Y_list, candidates)
        objectives = icirs - l2_lambda * np.sum(candidates ** 2, axis=1)
        grad[start:stop] = (
            objectives[0::2] - objectives[1::2]
        ) / (2 * eps)

    return grad


# ── 优化器 ───────────────────────────────────────────────────────────────────

class Adam:
    """Adam optimizer (Kingma & Ba, 2014)."""

    def __init__(self, lr: float = 0.001, beta1: float = 0.9, beta2: float = 0.999, eps: float = 1e-8):
        self.lr = lr
        self.beta1 = beta1
        self.beta2 = beta2
        self.eps = eps
        self.m: np.ndarray | None = None
        self.v: np.ndarray | None = None
        self.t = 0

    def step(self, w: np.ndarray, grad: np.ndarray) -> np.ndarray:
        self.t += 1
        if self.m is None:
            self.m = np.zeros_like(w)
            self.v = np.zeros_like(w)

        self.m = self.beta1 * self.m + (1 - self.beta1) * grad
        self.v = self.beta2 * self.v + (1 - self.beta2) * grad ** 2

        m_hat = self.m / (1 - self.beta1 ** self.t)
        v_hat = self.v / (1 - self.beta2 ** self.t)

        return w + self.lr * m_hat / (np.sqrt(v_hat) + self.eps)


class AdamW:
    """AdamW optimizer (Loshchilov & Hutter, 2019) — 解耦权重衰减。"""

    def __init__(self, lr: float = 0.001, beta1: float = 0.9, beta2: float = 0.999,
                 eps: float = 1e-8, weight_decay: float = 0.01):
        self.lr = lr
        self.beta1 = beta1
        self.beta2 = beta2
        self.eps = eps
        self.wd = weight_decay
        self.m: np.ndarray | None = None
        self.v: np.ndarray | None = None
        self.t = 0

    def step(self, w: np.ndarray, grad: np.ndarray) -> np.ndarray:
        self.t += 1
        if self.m is None:
            self.m = np.zeros_like(w)
            self.v = np.zeros_like(w)

        self.m = self.beta1 * self.m + (1 - self.beta1) * grad
        self.v = self.beta2 * self.v + (1 - self.beta2) * grad ** 2

        m_hat = self.m / (1 - self.beta1 ** self.t)
        v_hat = self.v / (1 - self.beta2 ** self.t)

        # 解耦权重衰减：先衰减再更新
        w_new = w * (1 - self.lr * self.wd) + self.lr * m_hat / (np.sqrt(v_hat) + self.eps)
        return w_new


class Momentum:
    """SGD with Momentum (Polyak, 1964)."""

    def __init__(self, lr: float = 0.01, momentum: float = 0.9, weight_decay: float = 0.0):
        self.lr = lr
        self.momentum = momentum
        self.wd = weight_decay
        self.v: np.ndarray | None = None

    def step(self, w: np.ndarray, grad: np.ndarray) -> np.ndarray:
        if self.v is None:
            self.v = np.zeros_like(w)

        self.v = self.momentum * self.v + grad - self.wd * w
        # The objective is maximized.  Adam/AdamW already move along +grad;
        # Momentum must use the same convention instead of minimizing it.
        return w + self.lr * self.v


class SimulatedAnnealing:
    """模拟退火 (Kirkpatrick, 1983) — 全局搜索。"""

    def __init__(
        self,
        temp_init: float = 1.0,
        temp_min: float = 0.001,
        cooling: float = 0.95,
        step_size: float = 0.1,
    ):
        self.temp = temp_init
        self.temp_min = temp_min
        self.cooling = cooling
        self.step_size = step_size
        self.best_w: np.ndarray | None = None
        self.best_score: float = -np.inf

    def step(self, w: np.ndarray, grad: np.ndarray) -> np.ndarray:
        """模拟退火：随机扰动 + 接受准则。"""
        # 随机扰动（高斯）
        perturbation = np.random.randn(*w.shape) * self.step_size * self.temp
        w_new = w + perturbation

        # 计算新分数（用grad方向做引导，但也加随机性）
        # 注意：这里不重新算目标函数，而是用梯度方向做启发
        if np.random.random() < 0.3:
            # 30%概率纯随机探索
            w_new = w + np.random.randn(*w.shape) * self.step_size * self.temp * 2
        else:
            # 70%概率沿梯度方向 + 噪声
            grad_norm = np.linalg.norm(grad)
            if grad_norm > 1e-10:
                grad_dir = grad / grad_norm
                w_new = w + self.step_size * self.temp * (grad_dir + np.random.randn(*w.shape) * 0.5)

        # 降温
        self.temp = max(self.temp * self.cooling, self.temp_min)

        return w_new

    def accept(self, old_score: float, new_score: float) -> bool:
        """Metropolis接受准则。"""
        if new_score > old_score:
            return True
        delta = new_score - old_score
        prob = np.exp(delta / max(self.temp, 1e-10))
        return np.random.random() < prob


# ── 主优化循环 ────────────────────────────────────────────────────────────────

def normalize_weights(w: np.ndarray) -> np.ndarray:
    """L2归一化权重。"""
    norm = np.linalg.norm(w)
    if norm > 1e-10:
        return w / norm
    return w


def _spearman_ic_batch(scores: np.ndarray, returns: np.ndarray) -> np.ndarray:
    """Return one Spearman IC per score column.

    ``scipy.stats.spearmanr`` is convenient for one vector, but calling it for
    every finite-difference candidate makes the optimizer spend most of its
    time in Python dispatch. Ranking all candidates in one call preserves the
    same tie handling while making the expensive part column-wise.
    Invalid or constant columns remain ``nan`` so the caller can apply the
    same minimum-valid-window rule as :func:`compute_icir`.
    """
    scores = np.asarray(scores, dtype=float)
    returns = np.asarray(returns, dtype=float)
    if scores.ndim != 2:
        raise ValueError("scores must be a 2-D array")

    result = np.full(scores.shape[1], np.nan, dtype=float)
    if scores.shape[0] < 5 or not np.all(np.isfinite(returns)):
        return result

    valid = np.all(np.isfinite(scores), axis=0)
    if not np.any(valid):
        return result

    ranked_scores = stats.rankdata(scores[:, valid], axis=0)
    ranked_returns = stats.rankdata(returns)
    centered_returns = ranked_returns - ranked_returns.mean()
    returns_norm = np.linalg.norm(centered_returns)
    if returns_norm <= 0:
        return result

    centered_scores = ranked_scores - ranked_scores.mean(axis=0)
    denominator = np.linalg.norm(centered_scores, axis=0) * returns_norm
    numerators = centered_scores.T @ centered_returns
    correlations = np.full(numerators.shape, np.nan, dtype=float)
    np.divide(numerators, denominator, out=correlations, where=denominator > 0)
    result[valid] = correlations
    return result


def _compute_icir_batch(
    X_list: list[np.ndarray],
    Y_list: list[np.ndarray],
    weights_batch: np.ndarray,
) -> tuple[np.ndarray, list[list[float]]]:
    """Compute ICIR for several weight vectors in one window pass."""
    weights_batch = np.asarray(weights_batch, dtype=float)
    if weights_batch.ndim != 2:
        raise ValueError("weights_batch must be a 2-D array")

    n_candidates = weights_batch.shape[0]
    ic_matrix = np.full((n_candidates, len(X_list)), np.nan, dtype=float)
    for window_idx, (X, Y) in enumerate(zip(X_list, Y_list)):
        if X.shape[0] < 10:
            continue
        scores = X @ weights_batch.T
        ic_matrix[:, window_idx] = _spearman_ic_batch(scores, Y)

    ic_values: list[list[float]] = []
    icirs = np.zeros(n_candidates, dtype=float)
    for candidate_idx in range(n_candidates):
        values = ic_matrix[candidate_idx]
        values = values[np.isfinite(values)]
        values_list = values.tolist()
        ic_values.append(values_list)
        if len(values_list) < 3:
            continue
        mean_ic = float(values.mean())
        std_ic = float(values.std())
        if std_ic > 1e-10:
            icirs[candidate_idx] = mean_ic / std_ic

    return icirs, ic_values


def run_optimization(
    X_list: list[np.ndarray],
    Y_list: list[np.ndarray],
    feature_names: list[str],
    optimizer_name: str = "adamw",
    epochs: int = 100,
    lr: float = 0.01,
    seed: int = 42,
    l2_lambda: float = 0.01,
) -> dict:
    """运行优化，返回最优权重和训练历史。"""
    if not X_list or len(X_list) != len(Y_list):
        raise ValueError("X_list and Y_list must be non-empty and have equal length")
    first_X = np.asarray(X_list[0])
    if first_X.ndim != 2 or first_X.shape[1] == 0:
        raise ValueError("each X array must be a non-empty 2-D feature matrix")
    n_features = first_X.shape[1]
    if len(feature_names) != n_features:
        raise ValueError("feature_names length must match X feature dimension")
    for X, Y in zip(X_list, Y_list):
        if X.ndim != 2 or Y.ndim != 1 or X.shape[0] != Y.shape[0]:
            raise ValueError("each X/Y pair must have shapes (n_funds, n_features)/(n_funds,)")
        if X.shape[1] != n_features:
            raise ValueError("all X arrays must have the same feature dimension")
    if epochs <= 0:
        raise ValueError("epochs must be positive")
    if optimizer_name not in {"adam", "adamw", "momentum", "sa"}:
        raise ValueError(f"unknown optimizer: {optimizer_name}")

    np.random.seed(seed)

    # 初始化权重
    w = np.random.randn(n_features) * 0.01
    w = normalize_weights(w)

    # 选择优化器
    optimizers = {
        "adam": Adam(lr=lr),
        "adamw": AdamW(lr=lr, weight_decay=0.01),
        "momentum": Momentum(lr=lr, momentum=0.9, weight_decay=0.001),
        "sa": SimulatedAnnealing(temp_init=1.0, cooling=0.95, step_size=0.1),
    }
    opt = optimizers[optimizer_name]

    history: list[dict] = []
    best_w = w.copy()
    best_score = -np.inf
    best_icir = 0.0

    t0 = time.time()
    for epoch in range(epochs):
        current_w = w.copy()
        # 计算梯度
        grad = numerical_gradient(X_list, Y_list, w, l2_lambda=l2_lambda)

        # 当前分数
        icir, ics = compute_icir(X_list, Y_list, w)
        # ``compute_objective`` would calculate ICIR a second time here.
        score = icir - l2_lambda * np.sum(w ** 2)

        # Keep the weights that actually produced ``score``.  Previously the
        # post-update vector was stored with the pre-update score.
        if score > best_score:
            best_w = current_w
            best_score = score
            best_icir = icir

        # 更新权重
        if optimizer_name == "sa":
            w_new = normalize_weights(opt.step(w, grad))
            new_icir, _ = compute_icir(X_list, Y_list, w_new)
            new_score = new_icir - l2_lambda * np.sum(w_new ** 2)
            if opt.accept(score, new_score):
                w = w_new
            # 记录全局最优
            if new_score > best_score:
                best_w = w_new.copy()
                best_score = new_score
                best_icir = new_icir
        else:
            w = normalize_weights(opt.step(w, grad))

        history.append({
            "epoch": epoch,
            "score": round(score, 6),
            "icir": round(icir, 6),
            "ic_mean": round(np.mean(ics), 6) if ics else 0,
            "ic_std": round(np.std(ics), 6) if ics else 0,
            "n_months": len(ics),
            "w_norm": round(float(np.linalg.norm(w)), 6),
        })

        if epoch % 10 == 0 or epoch == epochs - 1:
            log.info("  [%s] epoch %3d: ICIR=%+.4f, IC=%.4f±%.4f, score=%+.4f",
                     optimizer_name, epoch, icir, np.mean(ics) if ics else 0,
                     np.std(ics) if ics else 0, score)

    elapsed = time.time() - t0

    # Include the final post-update state in the best-candidate comparison.
    final_icir = compute_icir(X_list, Y_list, w)[0]
    final_score = final_icir - l2_lambda * np.sum(w ** 2)
    if final_score > best_score:
        best_w = w.copy()
        best_score = final_score
        best_icir = final_icir

    # 最优权重的详细IC
    final_icir, final_ics = compute_icir(X_list, Y_list, best_w)

    return {
        "optimizer": optimizer_name,
        "best_w": best_w,
        "best_icir": round(float(best_icir), 6),
        "final_ic_mean": round(float(np.mean(final_ics)), 6),
        "final_ic_std": round(float(np.std(final_ics)), 6),
        "final_positive_pct": round(float(np.mean(np.array(final_ics) > 0)), 4),
        "n_months": len(final_ics),
        "epochs": epochs,
        "elapsed": round(elapsed, 1),
        "lr": lr,
        "seed": seed,
        "history": history,
    }


# ── 特征重要性分析 ────────────────────────────────────────────────────────────

def analyze_top_features(
    w: np.ndarray,
    feature_names: list[str],
    top_n: int = 20,
) -> list[dict]:
    """分析权重最大的特征。"""
    abs_w = np.abs(w)
    top_idx = np.argsort(abs_w)[::-1][:top_n]

    result = []
    for i in top_idx:
        result.append({
            "rank": len(result) + 1,
            "feature": feature_names[i],
            "weight": round(float(w[i]), 6),
            "abs_weight": round(float(abs_w[i]), 6),
            "pct_of_total": round(float(abs_w[i] / abs_w.sum() * 100), 2),
        })
    return result


# ── 保存 ──────────────────────────────────────────────────────────────────────

def save_results(results: list[dict], top_features: list[list[dict]], out_dir: Path, feature_names: list[str] | None = None) -> None:
    """保存优化结果。"""
    out_dir.mkdir(parents=True, exist_ok=True)

    # 保存汇总
    summary = []
    for r, tf in zip(results, top_features):
        summary.append({
            "optimizer": r["optimizer"],
            "best_icir": r["best_icir"],
            "final_ic_mean": r["final_ic_mean"],
            "final_ic_std": r["final_ic_std"],
            "final_positive_pct": r["final_positive_pct"],
            "n_months": r["n_months"],
            "epochs": r["epochs"],
            "elapsed": r["elapsed"],
            "lr": r["lr"],
            "seed": r["seed"],
            "top_features": tf[:10],
        })

    summary_file = out_dir / "optimizer_comparison.json"
    summary_file.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    log.info("汇总 → %s", summary_file)

    # 保存最优权重（选ICIR最高的）
    best = max(results, key=lambda r: r["best_icir"])
    best_file = out_dir / "best_weights.json"
    best_w = best["best_w"]
    weights_dict = {}
    if feature_names:
        weights_dict = {f: round(float(w), 6) for f, w in zip(feature_names, best_w)}
    else:
        weights_dict = {f"w_{i}": round(float(w), 6) for i, w in enumerate(best_w)}
    best_file.write_text(
        json.dumps({
            "optimizer": best["optimizer"],
            "best_icir": best["best_icir"],
            "final_ic_mean": best["final_ic_mean"],
            "weights": weights_dict,
            "top_features": top_features[results.index(best)][:20],
        }, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    log.info("最优权重 → %s", best_file)

    # 保存训练历史
    for r in results:
        hist_file = out_dir / f"history_{r['optimizer']}.json"
        hist_file.write_text(
            json.dumps(r["history"], indent=2),
            encoding="utf-8",
        )


# ── 主函数 ────────────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(description="优化tsfresh因子组合权重")
    parser.add_argument("--epochs", type=int, default=100, help="优化轮数")
    parser.add_argument("--lr", type=float, default=0.01, help="学习率")
    parser.add_argument("--seed", type=int, default=42, help="随机种子")
    parser.add_argument("--forward", type=int, default=20, help="前瞻天数")
    parser.add_argument("--l2", type=float, default=0.01, help="L2正则系数")
    parser.add_argument("--optimizer", type=str, default="all",
                        choices=["all", "adam", "adamw", "momentum", "sa"],
                        help="优化器（all=全部跑）")
    args = parser.parse_args()

    log.info("=" * 60)
    log.info("因子组合优化 (epochs=%d, lr=%.4f, seed=%d)", args.epochs, args.lr, args.seed)
    log.info("=" * 60)

    # 加载数据
    log.info("加载数据...")
    X_list, Y_list, feature_names, fund_codes, dates = load_features_and_returns(
        forward_days=args.forward,
    )

    if not X_list:
        log.error("无有效截面数据")
        sys.exit(1)

    # 选择优化器
    if args.optimizer == "all":
        opt_names = ["adam", "adamw", "momentum", "sa"]
    else:
        opt_names = [args.optimizer]

    # 运行优化
    results: list[dict] = []
    top_features_list: list[list[dict]] = []

    for opt_name in opt_names:
        log.info("\n%s", "=" * 60)
        log.info("优化器: %s", opt_name.upper())
        log.info("%s", "=" * 60)

        result = run_optimization(
            X_list, Y_list, feature_names,
            optimizer_name=opt_name,
            epochs=args.epochs,
            lr=args.lr,
            seed=args.seed,
            l2_lambda=args.l2,
        )
        results.append(result)

        top_feat = analyze_top_features(result["best_w"], feature_names)
        top_features_list.append(top_feat)

        log.info("\n  %s 结果: ICIR=%+.4f, IC=%.4f±%.4f, 正IC比例=%.0f%%",
                 opt_name.upper(), result["best_icir"],
                 result["final_ic_mean"], result["final_ic_std"],
                 result["final_positive_pct"] * 100)
        log.info("  Top 5 特征:")
        for f in top_feat[:5]:
            log.info("    %s: w=%+.4f (%.1f%%)", f["feature"], f["weight"], f["pct_of_total"])

    # 对比
    log.info("\n%s", "=" * 80)
    log.info("优化器对比")
    log.info("%s", "=" * 80)
    log.info("  %-12s %8s %10s %10s %8s %6s",
             "Optimizer", "ICIR", "IC mean", "IC std", "正IC%", "耗时")
    log.info("  %s", "-" * 60)
    for r in sorted(results, key=lambda x: x["best_icir"], reverse=True):
        log.info("  %-12s %+8.4f %10.4f %10.4f %7.0f%% %5.1fs",
                 r["optimizer"].upper(), r["best_icir"],
                 r["final_ic_mean"], r["final_ic_std"],
                 r["final_positive_pct"] * 100, r["elapsed"])

    # 保存
    save_results(results, top_features_list, OUT_DIR, feature_names)
    log.info("\n完成。")


if __name__ == "__main__":
    main()
