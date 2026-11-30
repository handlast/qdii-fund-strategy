"""行业研报 L3 9B 分类：对 q1 行业研报跑 GLM-Z1-9B-0414，按日增量、断点续跑。

用法:
  python scripts/industry_report_l3.py                      # 今天（缺 L3 的日期）
  python scripts/industry_report_l3.py --end 2026-08-10 --days 3 --workers 4
  python scripts/industry_report_l3.py --all --workers 16   # 2023-01-01 起全量（断点续跑）
  python scripts/industry_report_l3.py --dry-run            # 只看计划，不调用 API

API key 从环境变量读取（SILICONFLOW_API_KEY 或 LLM_API_KEY），不落盘。
输出: data/reports/industry_l3/{date}.jsonl
"""
import argparse
import json
import math
import os
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW_DIR = os.path.join(ROOT, "data", "reports", "industry_raw_json")
OUT_DIR = os.path.join(ROOT, "data", "reports", "industry_l3")
sys.path.insert(0, ROOT)
from scripts.industry_report_probe import l2_postfix, l3_9b  # noqa: E402


def load_existing(dt):
    """已完成的 L3 行：infoCode -> row（error 行视为未完成）。"""
    path = os.path.join(OUT_DIR, f"{dt}.jsonl")
    if not os.path.exists(path):
        return {}
    rows = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            code = row.get("infoCode")
            if code and not (row.get("result") or {}).get("error"):
                rows[code] = row
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--end", default=None, help="默认今天")
    ap.add_argument("--days", type=int, default=1, help="窗口天数，默认 1")
    ap.add_argument("--all", action="store_true", help="扫描 2023-01-01 起全部缺失日期")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--dry-run", action="store_true", help="只打印计划，不调用 API")
    args = ap.parse_args()

    key = os.environ.get("SILICONFLOW_API_KEY") or os.environ.get("LLM_API_KEY")
    if not key:
        print("缺少 API key：请先设置环境变量 SILICONFLOW_API_KEY（或 LLM_API_KEY）")
        return 1

    os.makedirs(OUT_DIR, exist_ok=True)
    end = args.end or date.today().isoformat()
    d1 = date.fromisoformat(end)
    d0 = date.fromisoformat("2023-01-01") if args.all else d1 - timedelta(days=args.days - 1)

    plan = []
    d = d0
    while d <= d1:
        iso = d.isoformat()
        raw_path = os.path.join(RAW_DIR, f"{iso}.json")
        if not os.path.exists(raw_path):
            d += timedelta(days=1)
            continue
        raw = json.load(open(raw_path, encoding="utf-8"))
        items = [it for it in raw.get("items", []) if it.get("qtype") == 1]
        existing = load_existing(iso)
        pending = [it for it in items if existing.get(it.get("infoCode")) is None]
        plan.append({"date": iso, "items": items, "pending": pending, "existing": existing})
        d += timedelta(days=1)

    total_pending = sum(len(p["pending"]) for p in plan)
    print(f"窗口 {d0}..{d1}：{len(plan)} 天有 raw，待跑 {total_pending} 条 q1 行业研报")
    for p in plan:
        print(f"  {p['date']}: 共 {len(p['items'])} 条，已完成 {len(p['existing'])}，待跑 {len(p['pending'])}")
    if total_pending:
        tok = total_pending * 370 / 1000
        mins = math.ceil(total_pending / 70) * 7
        print(f"预估: {total_pending} 条 x ~370 token ≈ {tok:.1f}k input，4 并发约 {mins} 分钟")
    if args.dry_run:
        return 0

    for p in plan:
        dt = p["date"]
        pending = p["pending"]
        if not pending:
            continue
        rows = dict(p["existing"])
        with ThreadPoolExecutor(max_workers=args.workers) as ex:
            futs = {ex.submit(l3_9b, it): it for it in pending}
            done = 0
            for fut in as_completed(futs):
                it = futs[fut]
                res = fut.result()
                rows[it.get("infoCode")] = {
                    "date": dt,
                    "infoCode": it.get("infoCode"),
                    "title": it.get("title"),
                    "result": res,
                    "l2": l2_postfix(res, it),
                }
                done += 1
                if done % 10 == 0 or done == len(pending):
                    print(f"  {dt} 进度 {done}/{len(pending)}")
        out_path = os.path.join(OUT_DIR, f"{dt}.jsonl")
        tmp = out_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            for it in p["items"]:
                row = rows.get(it.get("infoCode"))
                if row:
                    f.write(json.dumps(row, ensure_ascii=False) + "\n")
        os.replace(tmp, out_path)
        ok = sum(1 for r in rows.values() if not (r["result"] or {}).get("error"))
        errs = [r for r in rows.values() if (r["result"] or {}).get("error")]
        dirs = {}
        for r in rows.values():
            dr = (r["result"] or {}).get("direction")
            if dr in ("看多", "中性", "看空"):
                dirs[dr] = dirs.get(dr, 0) + 1
        print(f"  {dt} 完成: ok={ok}/{len(rows)} 方向={dirs}")
        for r in errs[:5]:
            print(f"    ERR {r['infoCode']}: {(r['result'] or {}).get('error')}")
        done_days = sum(1 for q in plan if q["date"] <= dt)
        if done_days % 10 == 0:
            remain = sum(len(q["pending"]) for q in plan if q["date"] > dt)
            est_h = remain / (47 / 10 * args.workers / 4) / 60
            print(f"  进度: {done_days}/{len(plan)} 天, 剩余 {remain} 条, 预计 {est_h:.1f} 小时")
    return 0


if __name__ == "__main__":
    sys.exit(main())
