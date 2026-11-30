"""行业研报每日增量：自动定位上次采集日 -> 拉取缺失日期 -> L2 全量重算。
可选 --l3 追加 9B 分类（需 SILICONFLOW_API_KEY/LLM_API_KEY 环境变量）。
用法: python scripts/industry_report_daily.py [--end YYYY-MM-DD] [--workers 2] [--l3]
"""
import argparse, glob, json, os, subprocess, sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW_DIR = os.path.join(ROOT, "data", "reports", "industry_raw_json")
sys.path.insert(0, ROOT)
from scripts.industry_report_fetch import fetch_day_both  # noqa: E402

def last_fetched_date():
    files = glob.glob(os.path.join(RAW_DIR, "*.json"))
    if not files:
        return None
    return max(os.path.basename(f)[:10] for f in files)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--end", default=None, help="默认今天")
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--l3", action="store_true", help="拉取+L2 后追加 L3 9B 分类")
    args = ap.parse_args()
    last = last_fetched_date()
    end = args.end or date.today().isoformat()
    if last is None:
        print("无历史数据，请先跑 industry_report_fetch.py --start 2023-01-01")
        return 1
    existing = {os.path.basename(f)[:10] for f in glob.glob(os.path.join(RAW_DIR, "*.json"))}
    days = []
    d = date.fromisoformat("2023-01-01")
    d1 = date.fromisoformat(end)
    while d <= d1:
        iso = d.isoformat()
        if iso not in existing:
            days.append(iso)
        d += timedelta(days=1)
    print(f"上次采集: {last}  本次增量: 补齐 {len(days)} 个缺失日期 (至 {end})")
    ok = skip = fail = 0
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {ex.submit(fetch_day_both, dt): dt for dt in days}
        for fut in as_completed(futs):
            try:
                dt, status, n = fut.result()
                if status == "skip":
                    skip += 1
                else:
                    ok += 1
            except Exception as e:
                fail += 1
                print(f"  FAIL {futs[fut]}: {e}")
    print(f"增量拉取: ok={ok} skip={skip} fail={fail}")
    if fail:
        print("存在失败日期，重跑本脚本可续补")
    # L2 全量重算（10 秒级，幂等）
    r = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "industry_report_mine.py")],
                       capture_output=True, text=True)
    print(r.stdout.strip().splitlines()[-2] if r.stdout.strip() else "mine 无输出")
    if r.returncode != 0:
        print(r.stderr[-800:])
        return 1
    if args.l3:
        print("L3 9B 分类 ...")
        r3 = subprocess.run(
            [sys.executable, os.path.join(ROOT, "scripts", "industry_report_l3.py"),
             "--end", end, "--days", str(max(1, len(days))), "--workers", "4"],
            capture_output=True, text=True)
        tail = r3.stdout.strip().splitlines()
        print("\n".join(tail[-6:]) if tail else "l3 无输出")
        if r3.returncode != 0:
            print(r3.stderr[-800:])
            return 1
    return 0

if __name__ == "__main__":
    main()
