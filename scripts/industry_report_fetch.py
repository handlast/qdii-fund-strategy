"""行业/策略研报采集：qType=1/2 按日拉取，落盘 data/reports/industry_raw_json/。
用法: python scripts/industry_report_fetch.py --start 2023-01-01 --end 2026-08-07 [--workers 8]
断点续跑：已存在且完整的日期跳过。
"""
import argparse, json, os, sys, time, urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, timedelta

REPORT_API = "https://reportapi.eastmoney.com/report/list"
OUT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "reports", "industry_raw_json")
PAGE = 100

def fetch_day(dt, qtype):
    """拉取单日单类别全部报告，返回 (items, hits)。"""
    items = []
    url = f"{REPORT_API}?industryCode=*&pageSize={PAGE}&pageNo=1&qType={qtype}&beginTime={dt}&endTime={dt}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://data.eastmoney.com/report/industry.jshtml"})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.loads(r.read().decode("utf-8"))
    hits = data.get("hits", 0)
    items.extend(data.get("data", []))
    pages = (hits + PAGE - 1) // PAGE
    for p in range(2, pages + 1):
        u = url.replace("pageNo=1", f"pageNo={p}")
        req = urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://data.eastmoney.com/report/industry.jshtml"})
        with urllib.request.urlopen(req, timeout=30) as r:
            items.extend(json.loads(r.read().decode("utf-8")).get("data", []))
    return items, hits

def fetch_day_retry(dt, qtype, attempts=5):
    last_err = None
    for i in range(attempts):
        try:
            return fetch_day(dt, qtype)
        except Exception as e:
            last_err = e
            time.sleep(3 * (i + 1))
    raise last_err

def fetch_day_both(dt):
    """拉取一天 q1+q2，合并落盘。"""
    path = os.path.join(OUT_DIR, f"{dt}.json")
    if os.path.exists(path):
        try:
            old = json.load(open(path, encoding="utf-8"))
            if old.get("q1_hits") is not None and old.get("q2_hits") is not None and len(old.get("items", [])) == old["q1_hits"] + old["q2_hits"]:
                return dt, "skip", 0
        except Exception:
            pass
    q1_items, q1_hits = fetch_day_retry(dt, 1)
    q2_items, q2_hits = fetch_day_retry(dt, 2)
    for it in q1_items:
        it["qtype"] = 1
    for it in q2_items:
        it["qtype"] = 2
    rec = {"date": dt, "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
           "q1_hits": q1_hits, "q2_hits": q2_hits,
           "item_count": len(q1_items) + len(q2_items), "items": q1_items + q2_items}
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(rec, f, ensure_ascii=False)
    os.replace(tmp, path)
    return dt, "ok", len(q1_items) + len(q2_items)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2023-01-01")
    ap.add_argument("--end", default="2026-08-07")
    ap.add_argument("--workers", type=int, default=8)
    args = ap.parse_args()
    os.makedirs(OUT_DIR, exist_ok=True)
    d0 = date.fromisoformat(args.start); d1 = date.fromisoformat(args.end)
    days = []
    d = d0
    while d <= d1:
        days.append(d.isoformat()); d += timedelta(days=1)
    print(f"共 {len(days)} 天 -> {OUT_DIR}")
    ok = skip = fail = 0
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {ex.submit(fetch_day_both, dt): dt for dt in days}
        for fut in as_completed(futs):
            try:
                dt, status, n = fut.result()
                if status == "skip": skip += 1
                else: ok += 1
                if ok % 50 == 0:
                    print(f"  进度 ok={ok} skip={skip} fail={fail} 最近={dt} n={n}")
            except Exception as e:
                fail += 1
                print(f"  FAIL {futs[fut]}: {e}")
    print(f"完成: ok={ok} skip={skip} fail={fail}")

if __name__ == "__main__":
    main()
