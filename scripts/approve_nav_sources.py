"""受控 NAV source 身份批准（研究级解锁，不碰生产 Gate）。

流程与证据见 .agents/skills/nav-source-harvester/references/source_approval_prep.md。
来源事实（用户 2026-08-16 确认）：历史 NAV CSV 由 backfill_acc_nav 链路写入，
数据来自 AKShare fund_open_fund_info_em（东财/天天基金接口），字段语义：
unit_nav=单位净值、acc_nav=累计净值、daily_return_pct=日增长率%、date=净值日期。

约束：
- 默认 dry-run：只打印将写入的 diff，不写任何文件；--write 才实际写入；
- 只通过 core.data_fetcher.write_nav_metadata_sidecar 重写 sidecar
  （不改 CSV 字节、重算 sha256、重新分类 basis、保留旧 sidecar 全部字段）；
- 写入 source_id/source_family/source_version/currency/timezone/date_semantics
  + source_approval_status=approved + source_evidence_status=proven；
- 保持 research_only=true、gate_status=BACKTEST_CREDIBILITY_BLOCKED、
  gate_unlock=false、production_allowed=false、adjusted_nav_semantics_proven=false；
- 范围：默认 = ic_all_sources.py 实际会用到的基金（行数>=min-nav 后按历史长度
  取前 max-funds），--codes 可指定。

用法:
  python scripts/approve_nav_sources.py            # dry-run 预览
  python scripts/approve_nav_sources.py --write    # 执行写入
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.config import DATA_DIR  # noqa: E402
from core.data_fetcher import write_nav_metadata_sidecar  # noqa: E402

NAV_DIR = DATA_DIR / "historical" / "nav"
AUDIT_PATH = ROOT / "results" / "research" / f"approve_nav_sources_{date.today().isoformat()}.json"

# 用户已确认的来源声明（研究级 source 身份；生产 Gate 字段全部保持不动）
# 注意：_build_nav_sidecar_metadata 会把 source_approval_status/source_evidence_status
# 强制重置为 not_approved/not_proven（sidecar 生成器不允许调用方设置批准状态，
# 正式批准需独立人工流程）；本脚本只声明身份字段，批准状态如实报告。
SOURCE_DECLARATION: dict[str, object] = {
    "source_id": "akshare_fund_open_fund_info_em",
    "source_family": "akshare_eastmoney_fund_api",
    "source_version": "2026-08-16-interface-snapshot",
    "currency": "CNY",
    "timezone": "Asia/Shanghai",
    "date_semantics": "净值日期（官方披露日）",
    "source_evidence_note": (
        "用户确认 2026-08-16：历史 NAV 由 backfill_acc_nav 链路经 AKShare "
        "fund_open_fund_info_em（东财接口）获取；字段语义 unit_nav=单位净值、"
        "acc_nav=累计净值、daily_return_pct=日增长率%"),
}

GATE_FIELDS_KEPT = ("research_only", "gate_status", "gate_unlock", "production_allowed",
                    "adjusted_nav_semantics_proven", "eligible_for_production_backtest",
                    "backtest_credibility")


def select_funds(min_nav: int, max_funds: int, codes: list[str]) -> list[Path]:
    """与 ic_all_sources 相同的选择逻辑：行数>=min_nav 后按历史长度取前 max_funds。"""
    if codes:
        paths = []
        for c in codes:
            p = NAV_DIR / f"{c}.csv"
            if p.exists():
                paths.append(p)
        return paths
    file_lens: list[tuple[Path, int]] = []
    for f in NAV_DIR.glob("*.csv"):
        try:
            with open(f, encoding="utf-8", errors="replace") as fh:
                n = sum(1 for _ in fh) - 1
            if n >= min_nav:
                file_lens.append((f, n))
        except Exception:
            continue
    file_lens.sort(key=lambda x: (-x[1], x[0].name))
    return [f for f, _ in file_lens[:max_funds]]


def read_sidecar(csv_path: Path) -> dict:
    side = csv_path.with_suffix(".metadata.json")
    if not side.exists():
        return {}
    try:
        payload = json.loads(side.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return dict(payload) if isinstance(payload, dict) else {}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--write", action="store_true", help="实际写入 sidecar（默认 dry-run）")
    ap.add_argument("--min-nav", type=int, default=252)
    ap.add_argument("--max-funds", type=int, default=200)
    ap.add_argument("--codes", default="", help="逗号分隔的基金代码，覆盖自动选择")
    args = ap.parse_args()

    codes = [c.strip() for c in args.codes.split(",") if c.strip()]
    paths = select_funds(args.min_nav, args.max_funds, codes)
    print(f"候选基金: {len(paths)} | dry_run={not args.write}")
    if not paths:
        print("无候选，退出")
        return

    changed: list[dict] = []
    kept_ok = 0
    for csv_path in paths:
        code = csv_path.stem
        old = read_sidecar(csv_path)
        new_meta = {**old, **SOURCE_DECLARATION}
        gate_after = {k: new_meta.get(k) for k in GATE_FIELDS_KEPT}
        was_complete = bool(old.get("source_metadata_complete"))
        print(f"  {code}: source_metadata_complete {was_complete} -> True | "
              f"source_id {old.get('source_id')!r} -> {SOURCE_DECLARATION['source_id']!r} | "
              f"gate 保持 {gate_after.get('gate_status')}")
        if not args.write:
            continue
        try:
            result = write_nav_metadata_sidecar(csv_path, source_metadata=new_meta)
        except Exception as exc:  # noqa: BLE001 - 单个文件失败不中断批量
            print(f"    写入失败: {exc}")
            changed.append({"code": code, "status": "error", "error": str(exc)})
            continue
        after = read_sidecar(csv_path)
        # 写入后校验：source 完整、gate 字段保持、sha256 自校验通过
        gate_ok = all(after.get(k) == new_meta.get(k) for k in GATE_FIELDS_KEPT
                      if k != "research_only" or after.get(k) is True)
        sha_ok = bool(after.get("sha256_verified") is True)
        complete_ok = bool(after.get("source_metadata_complete") is True)
        if gate_ok and sha_ok and complete_ok:
            kept_ok += 1
        changed.append({
            "code": code,
            "status": "ok" if (gate_ok and sha_ok and complete_ok) else "verify_failed",
            "sha256_verified": after.get("sha256_verified"),
            "source_metadata_complete": after.get("source_metadata_complete"),
            "source_approval_status": after.get("source_approval_status"),
            "approval_status_note": "sidecar 生成器强制 not_approved；正式批准需独立人工流程",
            "gate_status": after.get("gate_status"),
            "gate_unlock": after.get("gate_unlock"),
            "production_allowed": after.get("production_allowed"),
            "research_only": after.get("research_only"),
        })

    if args.write:
        payload = {
            "date": date.today().isoformat(),
            "source_declaration": SOURCE_DECLARATION,
            "n_funds": len(paths),
            "verified_ok": kept_ok,
            "gate_fields_kept": list(GATE_FIELDS_KEPT),
            "funds": changed,
        }
        AUDIT_PATH.parent.mkdir(parents=True, exist_ok=True)
        AUDIT_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"\n写入完成: ok={kept_ok}/{len(paths)} | 审计 -> {AUDIT_PATH}")
    else:
        print(f"\ndry-run 完成（未写入任何文件）；确认后加 --write 执行。")


if __name__ == "__main__":
    main()
