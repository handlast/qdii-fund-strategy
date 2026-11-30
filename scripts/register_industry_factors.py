"""行业级因子注册：把行业 IC 结果结构化接入注册流程（研究级，不写基金级注册表）。

背景
----
industry 因子 entity_level=industry，IC 在行业池上计算（与基金级 IC 不同池）。
基金级消费方（core/walkforward.py、scripts/factor_walkforward.py）会把
registered_factors.json 的因子当作基金级候选，混入会静默产生 NaN 列，
因此行业 IC 绝不写入 data/factor/registered_factors.json，而是生成独立快照。

行业 IC 源（均取 H20）:
  - data/factor/industry_ic/industry_llm_ic.json       9 因子（4 个在 catalog）
  - results/research/industry_factor_mine2_ic.json     9 因子（f1_nweight/f7_comborev 在 catalog）
  - data/factor/industry_ic/industry_factor_check.json 17 因子（均不在 catalog）

方法学（无未来函数）
  - IC 为逐日横截面 Spearman（>=8 有效行业），5 日采样去重叠；
  - f1_nweight/f7_comborev 用滚动 252 分位（pct_roll 只用截至 t 数据）；
  - 全样本 pct 分位被禁止（分布泄漏），未用于任何数值。

输出
  - data/factor/ic/ic_industry_all_<date>.json        全部行业 IC（结构化，可审计）
  - data/factor/registered_industry_factors.json      6 个 catalog 行业因子 + 结构化 IC
"""
from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.config import DATA_DIR, ROOT
from core.factor_registry import build_registry

IC_HORIZON = "20"
OUT_IC = DATA_DIR / "factor" / "ic" / f"ic_industry_all_{date.today().isoformat()}.json"
OUT_REG = DATA_DIR / "factor" / "registered_industry_factors.json"

IC_SOURCES: list[tuple[str, Path]] = [
    ("industry_llm_ic.json", DATA_DIR / "factor" / "industry_ic" / "industry_llm_ic.json"),
    ("industry_factor_mine2_ic.json", ROOT / "results" / "research" / "industry_factor_mine2_ic.json"),
    ("industry_factor_check.json", DATA_DIR / "factor" / "industry_ic" / "industry_factor_check.json"),
]


def load_source(path: Path) -> dict:
    raw = json.loads(path.read_text("utf-8"))
    if isinstance(raw, dict) and "factors" in raw and isinstance(raw["factors"], dict):
        return raw["factors"]
    return raw


def main() -> None:
    registry = build_registry()
    industry_defs = {name: f for name, f in registry.items() if f.entity_level == "industry"}
    print(f"catalog 行业因子: {len(industry_defs)} -> {sorted(industry_defs)}")

    # 1. 合并行业 IC（H20），key = industry.<name>，来源优先级 llm > mine2 > check
    merged: dict[str, dict] = {}
    for src_name, path in IC_SOURCES:
        if not path.exists():
            print(f"跳过缺失 IC 源: {path}")
            continue
        src = load_source(path)
        for name, horizons in src.items():
            h = horizons.get(IC_HORIZON)
            if not isinstance(h, dict):
                continue
            ic = h.get("ic")
            if ic is None:
                continue
            key = f"industry.{name}"
            entry = {
                "spearman_ic": float(ic),
                "spearman_icir": float(h.get("icir", 0) or 0),
                "spearman_pos_pct": float(h.get("pos_pct", 0) or 0),
                "n_periods": int(h.get("n", h.get("n_days", 0)) or 0),
                "ic_horizon": 20,
                "entity_level": "industry",
                "ic_source": src_name,
            }
            if key in merged:
                print(f"  保留 {key}: {merged[key]['ic_source']} (跳过 {src_name})")
                continue
            merged[key] = entry
    print(f"合并行业 IC: {len(merged)} 个因子")

    # 2. 写行业 IC 结果文件（ic_all_sources 兼容 schema，但文件名带 industry 前缀，
    #    不会与基金级 ic_all_sources_*.json 混淆，_register_factors.py 不会读取）
    OUT_IC.parent.mkdir(parents=True, exist_ok=True)
    ic_file = {
        "test_date": date.today().isoformat(),
        "forward_days": 20,
        "universe": "industry",
        "factors_tested": len(merged),
        "ic_horizon": 20,
        "results": dict(sorted(merged.items())),
    }
    OUT_IC.write_text(json.dumps(ic_file, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"行业 IC 文件: {OUT_IC}")

    # 3. 注册快照：仅 catalog 内的 6 个行业因子（有正式定义），
    #    IC 只回填结构化数值，不改 lifecycle/validation（保持 candidate/untested）；
    #    OOS 验证状态（oos_validation_status/oos_*/ic_caveat）从旧快照持久化，
    #    避免重跑把已完成的 OOS 验证记录清空。
    prev_factors: dict[str, dict] = {}
    if OUT_REG.exists():
        try:
            prev_factors = json.loads(OUT_REG.read_text(encoding="utf-8")).get("factors", {})
        except Exception:
            prev_factors = {}
    registered: dict[str, dict] = {}
    for name, fdef in sorted(industry_defs.items()):
        ic_info = merged.get(name)
        if not ic_info:
            print(f"  无结构化 IC，跳过注册: {name}")
            continue
        prev = prev_factors.get(name, {})
        oos_status = prev.get("oos_validation_status") or fdef.oos_validation_status
        oos_notes = {k: v for k, v in prev.items()
                     if k.startswith("oos_") and k != "oos_validation_status"
                     or k == "ic_caveat"}
        registered[name] = {
            "name": fdef.name,
            "source": fdef.source,
            "direction": fdef.direction,
            "computation": fdef.computation,
            "category": fdef.category,
            "entity_level": fdef.entity_level,
            "kind": fdef.kind,
            "lifecycle": fdef.lifecycle,
            "validation_status": fdef.validation_status,
            "oos_validation_status": oos_status,
            **oos_notes,
            "selection_eligible": fdef.selection_eligible,
            "ic_horizon": 20,
            "ic_source": ic_info["ic_source"],
            "mean_ic": round(ic_info["spearman_ic"], 6),
            "icir": round(ic_info["spearman_icir"], 4),
            "positive_pct": round(ic_info["spearman_pos_pct"], 4),
        }

    OUT_REG.write_text(
        json.dumps(
            {
                "date": date.today().isoformat(),
                "ic_sources": [str(p) for _, p in IC_SOURCES],
                "ic_horizon": 20,
                "universe": "industry",
                "threshold": 0.0,
                "count": len(registered),
                "factors": dict(sorted(registered.items(), key=lambda x: abs(x[1]["mean_ic"]), reverse=True)),
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    # 4. 打印
    print("\n" + "=" * 78)
    print(f"  已注册行业因子 — {len(registered)} 个 (H{IC_HORIZON})")
    print("=" * 78)
    for name, info in registered.items():
        print(f"  {name:<28s} IC={info['mean_ic']:>+.4f} ICIR={info['icir']:>+.3f} "
              f"pos={info['positive_pct']:.0%} src={info['ic_source']}")
    print(f"\n保存: {OUT_REG}")


if __name__ == "__main__":
    main()
