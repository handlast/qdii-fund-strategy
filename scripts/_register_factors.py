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


def _find_latest_ic() -> tuple[Path, list[Path]]:
    """返回 (主IC文件, 补充IC文件列表)。

    主文件 = 最新的 ic_all_sources_*.json（gate 合规的 panel IC，含
    policy/heat/momentum/market/nav/custom），回退到 ic_full_*.json；
    补充文件 = 最新 ic_alphalens_all_*.json（覆盖 static/sector/composite
    等 ic_all_sources 未覆盖的因子）与最新 ic_tsfresh_asof_*.json
    （tsfresh 按月 as-of 快照 IC，无前视）。同名因子以主文件为准。
    """
    ic_dir = DATA_DIR / "factor" / "ic"
    primary: Path | None = None
    for pattern in ["ic_all_sources_*.json", "ic_full_*.json"]:
        files = sorted(ic_dir.glob(pattern), reverse=True)
        if files:
            primary = files[0]
            break
    if primary is None:
        raise FileNotFoundError(f"无IC结果文件: {ic_dir}")
    extras = sorted(ic_dir.glob("ic_alphalens_all_*.json"), reverse=True)[:1]
    tsfresh_dir = DATA_DIR / "factor" / "tsfresh"
    tsfresh_files = sorted(tsfresh_dir.glob("tsfresh_ic_asof_*.json"), reverse=True)
    if tsfresh_files:
        extras.append(tsfresh_files[0])
    return primary, extras


def _normalize_ic_entry(entry: dict) -> dict:
    """归一化IC字段名：spearman_ic 缺失时回退到 scipy_spearman/alphalens_ic。"""
    normalized = dict(entry)
    for target, fallbacks in {
        "spearman_ic": ("scipy_spearman", "alphalens_ic"),
        "spearman_icir": ("scipy_spearman_icir", "alphalens_icir"),
        "spearman_pos_pct": ("scipy_spearman_pos_pct", "alphalens_pos_pct"),
    }.items():
        if target not in normalized:
            for fallback in fallbacks:
                if fallback in normalized:
                    normalized[target] = normalized[fallback]
                    break
    return normalized


def _load_ic_results(path: Path) -> dict[str, dict]:
    """加载IC结果，兼容 list[dict] 和 dict[str, dict] 两种格式。"""
    raw = json.loads(path.read_text("utf-8"))
    results = raw.get("results", {})
    if isinstance(results, list):
        return {r["factor"]: _normalize_ic_entry(r) for r in results}
    # dict 格式: {factor_name: {spearman_ic, ...}}
    return {name: _normalize_ic_entry(info) for name, info in results.items()}


def main() -> None:
    # 1. 读取IC结果（主文件 + 补充文件合并；同名因子以主文件为准）
    IC_FILE, EXTRA_IC_FILES = _find_latest_ic()
    print(f"IC源: {IC_FILE.name}")
    ic_results = _load_ic_results(IC_FILE)
    for extra_path in EXTRA_IC_FILES:
        if extra_path == IC_FILE:
            continue
        extra_results = _load_ic_results(extra_path)
        added = [name for name in extra_results if name not in ic_results]
        for name in added:
            ic_results[name] = extra_results[name]
        if added:
            print(f"补充IC源: {extra_path.name} (+{len(added)} 因子)")
        else:
            print(f"补充IC源: {extra_path.name} (无新增因子)")

    # 2. 构建完整注册表
    registry = build_registry(include_tsfresh=False, tsfresh_min_ic=0.0)

    # 2b. 补充IC结果中存在但注册表缺失的因子（如tsfresh扩展特征）
    for name, ic_info in ic_results.items():
        if name in registry:
            continue
        if "warning" in ic_info:
            continue
        src = ic_info.get("source", "tsfresh")
        # sector.* 为行业级因子，按 register_industry_factors.py 规范
        # 绝不写入基金级注册表。
        if src == "sector" or name.startswith(("sector.", "industry.")):
            continue
        # policy/heat/momentum/market/sector 均为市场级或行业级信号
        # （catalog 显式 entity_level=market/sector；market.* 经自动发现），
        # 按 register_industry_factors.py 规范一律不进基金级注册表。
        if src in {"policy", "heat", "momentum", "market", "sector"}:
            continue
        if name.startswith(("sector.", "industry.", "market.")):
            continue
        direction_raw = ic_info.get("direction")
        if direction_raw is None:
            ic_value = ic_info.get("spearman_ic")
            direction = 1 if (ic_value is None or ic_value >= 0) else -1
        else:
            direction = 1 if direction_raw == "+" else -1
        registry[name] = FactorDef(
            name=name, source=src,
            direction=direction,
            computation=ic_info.get("computation", ""),
            category=src,
            # tsfresh 等补充因子以 as-of 快照进入注册表，尚未通过正式
            # 验收，生命周期一律 candidate；IC/OOS 仅是研究级证据。
            entity_level="fund",
            lifecycle="candidate",
            producer=ic_info.get("producer", "scripts.tsfresh_asof_snapshots.py"),
            oos_validation_status="pending",
        )

    # 3. 更新IC值
    for name, fdef in registry.items():
        ic_info = ic_results.get(name)
        if ic_info and "spearman_ic" in ic_info:
            # 用object.__setattr__绕过frozen限制
            object.__setattr__(fdef, "mean_ic", ic_info["spearman_ic"])
            object.__setattr__(fdef, "icir", ic_info.get("spearman_icir", 0))
            object.__setattr__(fdef, "positive_pct", ic_info.get("spearman_pos_pct", ic_info.get("spearman_pos", 0)))

    # 3b. Walk-Forward OOS IC 合并（第二层验证，IS/OOS 分离）
    oos_dir = DATA_DIR / "factor" / "oos"
    oos_results: dict[str, dict] = {}
    oos_source = ""
    if oos_dir.exists():
        oos_files = sorted(oos_dir.glob("factor_oos_ic_*.json"), reverse=True)
        if oos_files:
            oos_raw = json.loads(oos_files[0].read_text("utf-8"))
            oos_results = oos_raw.get("results", {})
            oos_source = str(oos_files[0])
            print(f"OOS源: {oos_files[0].name} ({len(oos_results)} 因子)")
    oos_months_by_factor: dict[str, int] = {}
    for name, fdef in registry.items():
        oos_info = oos_results.get(name)
        if not oos_info:
            continue
        object.__setattr__(fdef, "wf_oos_ic", float(oos_info.get("wf_oos_ic", 0) or 0))
        object.__setattr__(fdef, "wf_oos_icir", float(oos_info.get("wf_oos_icir", 0) or 0))
        object.__setattr__(fdef, "wf_oos_decay", float(oos_info.get("wf_oos_decay", 0) or 0))
        oos_months = int(
            oos_info.get("n_oos_months") or oos_info.get("months")
            or oos_info.get("oos_n_periods") or 0
        )
        oos_months_by_factor[name] = oos_months
        # 研究级 OOS 证据：>=6 个月记为 candidate（有证据未正式验收），
        # 更少或缺失记为 pending。不会触发 selection_eligible 正式路径。
        status = "candidate" if oos_months >= 6 else "pending"
        object.__setattr__(fdef, "oos_validation_status", status)

    # 4. 筛选：有IC数据 + |IC| > 阈值 + 无warning
    registered = {}
    for name, fdef in registry.items():
        # 诊断字段可以展示和审计，但不能进入因子筛选/去相关集合。
        if fdef.kind == "diagnostic" or fdef.lifecycle == "retired":
            continue
        # 非基金级因子（行业/市场级）不进入基金级注册表（见 register_industry_factors.py 规范）。
        if getattr(fdef, "entity_level", "fund") != "fund":
            continue
        if fdef.source in {"policy", "heat", "momentum", "market", "sector"}:
            continue
        if name.startswith(("sector.", "industry.", "market.")):
            continue
        ic_info = ic_results.get(name, {})
        if not ic_info:
            continue  # 跳过无IC数据的因子
        if abs(fdef.mean_ic) < IC_THRESHOLD:
            continue
        if "warning" in ic_info:
            continue
        default_producers = {
            "nav": "core.factor_utils.compute_nav_factors",
            "custom": "scripts.custom_factors.CUSTOM_FACTORS",
            "static": "core.factor_registry._register_static",
            "composite": "scripts.factor_optimize.py",
            "tsfresh": "scripts.tsfresh_asof_snapshots.py",
        }
        registered[name] = {
            "name": fdef.name,
            "source": fdef.source,
            "direction": fdef.direction,
            "computation": fdef.computation,
            "category": fdef.category,
            "domain": fdef.domain,
            "family": fdef.family,
            "entity_level": fdef.entity_level,
            "kind": fdef.kind,
            "producer": fdef.producer or default_producers.get(fdef.source, ""),
            "lifecycle": fdef.lifecycle,
            "oos_validation_status": fdef.oos_validation_status,
            "oos_months": oos_months_by_factor.get(name, 0),
            "mean_ic": round(fdef.mean_ic, 6),
            "icir": round(fdef.icir, 4),
            "positive_pct": round(fdef.positive_pct, 4),
            "wf_oos_ic": round(fdef.wf_oos_ic, 6),
            "wf_oos_icir": round(fdef.wf_oos_icir, 4),
            "wf_oos_decay": round(fdef.wf_oos_decay, 4),
        }

    # 5. 保存
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    ic_sources = [str(IC_FILE)] + [str(p) for p in EXTRA_IC_FILES if p != IC_FILE]
    out = {
        "date": str(date.today()),
        "ic_source": ic_sources if len(ic_sources) > 1 else ic_sources[0],
        "oos_source": oos_source,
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
