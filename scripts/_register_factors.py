"""注册高IC因子到factor_registry，保留ID、IC、来源说明。

读取IC测试结果 → 更新因子注册表 → 保存JSON供回测/组合优化使用。
"""
import json
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.config import DATA_DIR
from core.factor_registry import build_registry, FactorDef

OUTPUT = DATA_DIR / "factor" / "registered_factors.json"
IC_THRESHOLD = 0.0  # |IC| 最低阈值（0=全部注册）


def _find_latest_ic() -> Path:
    """自动查找最新的 ic_all_sources_*.json，回退到 ic_full_*.json。"""
    ic_dir = DATA_DIR / "factor" / "ic"
    for pattern in ["ic_all_sources_*.json", "ic_full_*.json"]:
        files = sorted(ic_dir.glob(pattern), reverse=True)
        if files:
            return files[0]
    raise FileNotFoundError(f"无IC结果文件: {ic_dir}")


def _load_ic_results(path: Path) -> dict[str, dict]:
    """加载IC结果，兼容 list[dict] 和 dict[str, dict] 两种格式。"""
    raw = json.loads(path.read_text("utf-8"))
    results = raw.get("results", {})
    if isinstance(results, list):
        return {r["factor"]: r for r in results}
    # dict 格式: {factor_name: {spearman_ic, ...}}
    return results


def main() -> None:
    # 1. 读取IC结果（自动选最新文件）
    IC_FILE = _find_latest_ic()
    print(f"IC源: {IC_FILE.name}")
    ic_results = _load_ic_results(IC_FILE)

    # 2. 构建完整注册表
    registry = build_registry(include_tsfresh=False, tsfresh_min_ic=0.0)

    # 2b. 补充IC结果中存在但注册表缺失的因子（如tsfresh扩展特征）
    for name, ic_info in ic_results.items():
        if name in registry:
            continue
        if "warning" in ic_info:
            continue
        src = ic_info.get("source", "tsfresh")
        if src == "tsfresh" or name.startswith("tsf_"):
            continue
        registry[name] = FactorDef(
            name=name, source=src,
            direction=1 if ic_info.get("direction", "+") == "+" else -1,
            computation=ic_info.get("computation", ""),
            category=src,
        )

    # 3. 更新IC值
    for name, fdef in registry.items():
        ic_info = ic_results.get(name)
        if ic_info and "spearman_ic" in ic_info:
            # 用object.__setattr__绕过frozen限制
            object.__setattr__(fdef, "mean_ic", ic_info["spearman_ic"])
            object.__setattr__(fdef, "icir", ic_info.get("spearman_icir", 0))
            object.__setattr__(fdef, "positive_pct", ic_info.get("spearman_pos_pct", ic_info.get("spearman_pos", 0)))

    # 4. 筛选：有IC数据 + |IC| > 阈值 + 无warning
    registered = {}
    for name, fdef in registry.items():
        ic_info = ic_results.get(name, {})
        if not ic_info:
            continue  # 跳过无IC数据的因子
        if abs(fdef.mean_ic) < IC_THRESHOLD:
            continue
        if "warning" in ic_info:
            continue
        registered[name] = {
            "name": fdef.name,
            "source": fdef.source,
            "direction": fdef.direction,
            "computation": fdef.computation,
            "category": fdef.category,
            "mean_ic": round(fdef.mean_ic, 6),
            "icir": round(fdef.icir, 4),
            "positive_pct": round(fdef.positive_pct, 4),
        }

    # 5. 保存
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    out = {
        "date": str(date.today()),
        "ic_source": str(IC_FILE),
        "threshold": IC_THRESHOLD,
        "count": len(registered),
        "factors": dict(sorted(registered.items(), key=lambda x: abs(x[1]["mean_ic"]), reverse=True)),
    }
    OUTPUT.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")

    # 6. 打印
    print(f"\n{'='*70}")
    print(f"  已注册因子 — {len(registered)} 个 (|IC|>{IC_THRESHOLD})")
    print(f"{'='*70}")
    by_source: dict[str, list] = {}
    for name, info in registered.items():
        by_source.setdefault(info["source"], []).append(info)

    for src in sorted(by_source.keys()):
        factors = by_source.get(src, [])
        if not factors:
            continue
        ics = [abs(f["mean_ic"]) for f in factors]
        print(f"\n  {src} ({len(factors)}个, 平均|IC|={sum(ics)/len(ics):.4f}):")
        for f in factors:
            print(f"    {f['name']:<35s} IC={f['mean_ic']:>+.4f} dir={'+' if f['direction']>0 else '-'} {f['computation']}")

    print(f"\n保存: {OUTPUT}")


if __name__ == "__main__":
    main()
