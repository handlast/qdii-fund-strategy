"""行业指数行情采集：同花顺行业指数（881xxx）日线，2023-01-01 起。

背景：东财板块 K 线主机 push2his.eastmoney.com 当前网络不可达（实测直连/代理均断），
同花顺 d.10jqka.com.cn 实测可达，故 v1 用同花顺行业指数做行情侧。
研报行业名 → THS 行业映射：归一化（去 Ⅱ/Ⅲ 后缀）优先，未命中走 ALIAS 人工映射表。

用法:
  python scripts/industry_market_fetch.py                 # 全量（幂等，已有文件跳过）
  python scripts/industry_market_fetch.py --dry-run       # 只打印映射与计划
  python scripts/industry_market_fetch.py --workers 6

输出:
  data/reports/ths_industry_list.json      THS 行业清单快照
  data/reports/industry_ths_map.json       研报行业名 -> THS 映射（含未匹配）
  data/raw/market/industry_ths/{code}.csv  日线（date,open,high,low,close,volume,amount）
"""
import argparse
import json
import os
import re
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW_DIR = os.path.join(ROOT, "data", "reports", "industry_raw_json")
OUT_DIR = os.path.join(ROOT, "data", "raw", "market", "industry_ths")
THS_LIST_PATH = os.path.join(ROOT, "data", "reports", "ths_industry_list.json")
THS_MAP_PATH = os.path.join(ROOT, "data", "reports", "industry_ths_map.json")
THS_LIST_URL = "http://q.10jqka.com.cn/thshy/"
THS_KLINE_URL = "https://d.10jqka.com.cn/v4/line/bk_{code}/01/{year}.js"
START_YEAR = 2023

# 人工映射：研报行业名（申万风格）→ THS 行业代码（归一化未命中时使用）
ALIAS = {
    "房地产开发": "881153", "饮料乳品": "881133", "农业综合Ⅱ": "881101",
    "一般零售": "881158", "数字媒体": "881164", "酒店餐饮": "881160",
    "煤炭开采": "881105", "乘用车": "881125", "炼化及贸易": "881180",
    "水泥": "881115", "航天装备Ⅱ": "881166", "医疗美容": "881182",
    "普钢": "881112", "基础建设": "881116", "航空机场": "881151",
    "装修建材": "881115", "专业服务": "881179", "房地产服务": "881153",
    "航运港口": "881148", "非白酒": "881133", "铁路公路": "881149",
    "装修装饰Ⅱ": "881116", "橡胶": "881266", "玻璃玻纤": "881167",
    "汽车服务": "881128", "饰品": "881158", "食品加工": "881134",
    "化妆品": "881182", "航海装备Ⅱ": "881166", "休闲食品": "881134",
    "旅游及景区": "881160", "其他家电Ⅱ": "881173", "油气开采Ⅱ": "881107",
    "旅游零售Ⅱ": "881158", "个护用品": "881182", "体育Ⅱ": "881179",
    "种植业": "881101", "塑料": "881265", "航空装备Ⅱ": "881166",
    "动物保健Ⅱ": "881103", "电子元件": "881270", "商业百货": "881158",
    "有色金属": "881168", "广告营销": "881164", "商用车": "881125",
    "摩托车及其他": "881128", "家用轻工": "881139", "化纤行业": "881264",
    "工程建设": "881116", "电源设备": "881282", "房屋建设Ⅱ": "881116",
    "旅游酒店": "881160", "公用事业": "881145", "珠宝首饰": "881158",
    "水泥建材": "881115", "专业工程": "881116", "专业连锁Ⅱ": "881158",
    "油服工程": "881107", "饲料": "881103",
}


def norm(s):
    return re.sub(r"[ⅡIII]+$", "", s).replace(" ", "").replace("行业", "")


def fetch_ths_list(refresh=False):
    if not refresh and os.path.exists(THS_LIST_PATH):
        rec = json.load(open(THS_LIST_PATH, encoding="utf-8"))
        return rec.get("industries") or rec
    req = urllib.request.Request(THS_LIST_URL, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as r:
        body = r.read().decode("gbk", "ignore")
    ths = {}
    for href, code, name in re.findall(r'href="([^"]*code/(\d{6})[^"]*)"[^>]*>([^<]+)<', body):
        ths.setdefault(code, name.strip())
    rec = {"fetched_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "count": len(ths), "industries": ths}
    os.makedirs(os.path.dirname(THS_LIST_PATH), exist_ok=True)
    with open(THS_LIST_PATH, "w", encoding="utf-8") as f:
        json.dump(rec, f, ensure_ascii=False, indent=1)
    return ths


def report_industry_names():
    names = {}
    for fn in sorted(os.listdir(RAW_DIR)):
        if not fn.endswith(".json"):
            continue
        try:
            d = json.load(open(os.path.join(RAW_DIR, fn), encoding="utf-8"))
        except Exception:
            continue
        for it in d.get("items", []):
            if it.get("qtype") == 1 and it.get("industryName"):
                names.setdefault(it["industryName"], 0)
                names[it["industryName"]] += 1
    return names


def build_map():
    ths = fetch_ths_list()
    by_norm = {}
    for code, name in ths.items():
        by_norm.setdefault(norm(name), []).append((code, name))
    rep = report_industry_names()
    mapping, unmapped = {}, {}
    for nm in rep:
        hits = by_norm.get(norm(nm), [])
        if len(hits) == 1:
            code, tname = hits[0]
            mapping[nm] = {"ths_code": code, "ths_name": tname, "method": "norm"}
        elif nm in ALIAS:
            code = ALIAS[nm]
            mapping[nm] = {"ths_code": code, "ths_name": ths.get(code, ""), "method": "alias"}
        else:
            unmapped[nm] = hits[:3]
    return mapping, unmapped


def fetch_year(code, year):
    url = THS_KLINE_URL.format(code=code, year=year)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Referer": "http://q.10jqka.com.cn/thshy/"})
    with urllib.request.urlopen(req, timeout=20) as r:
        body = r.read().decode("utf-8", "ignore")
    m = re.search(r"\((.*)\)\s*$", body, re.S)
    if not m:
        return []
    d = json.loads(m.group(1))
    data = d.get("data") or ""
    bars = []
    for bar in data.split(";"):
        p = bar.split(",")
        if len(p) >= 7 and re.match(r"^\d{8}$", p[0]):
            bars.append({"date": f"{p[0][:4]}-{p[0][4:6]}-{p[0][6:]}",
                         "open": p[1], "high": p[2], "low": p[3], "close": p[4],
                         "volume": p[5], "amount": p[6]})
    return bars


def fetch_board(code, end_date):
    years = [y for y in range(START_YEAR, end_date.year + 1)]
    bars = []
    for y in years:
        for attempt in range(3):
            try:
                bars.extend(fetch_year(code, y))
                break
            except Exception:
                time.sleep(2 * (attempt + 1))
        else:
            print(f"  FAIL {code} 年 {y}")
    seen, rows = set(), []
    for b in sorted(bars, key=lambda x: x["date"]):
        if b["date"] not in seen:
            seen.add(b["date"])
            rows.append(b)
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--end", default=None, help="默认今天")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--refresh-list", action="store_true", help="强制刷新 THS 行业清单")
    args = ap.parse_args()
    end = args.end or date.today().isoformat()
    end_date = date.fromisoformat(end)
    mapping, unmapped = build_map()
    os.makedirs(OUT_DIR, exist_ok=True)
    with open(THS_MAP_PATH, "w", encoding="utf-8") as f:
        json.dump({"end": end, "mapping": mapping, "unmapped": unmapped}, f, ensure_ascii=False, indent=1)
    print(f"研报行业名 {len(mapping) + len(unmapped)} 个 -> THS 匹配 {len(mapping)} 个, 未匹配 {len(unmapped)} 个")
    for nm, hits in sorted(unmapped.items()):
        print(f"  UNMAPPED {nm}")
    codes = sorted({v["ths_code"] for v in mapping.values()})
    print(f"待拉 THS 行业 {len(codes)} 个, 2023-01-01..{end}")
    if args.dry_run:
        return 0
    ok = skip = fail = 0
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {ex.submit(fetch_board, c, end_date): c for c in codes}
        for fut in as_completed(futs):
            code = futs[fut]
            path = os.path.join(OUT_DIR, f"{code}.csv")
            try:
                rows = fut.result()
                if not rows:
                    fail += 1
                    print(f"  FAIL {code} 空数据")
                    continue
                # 已有文件且含全部年份日期 → 跳过
                if os.path.exists(path):
                    old_dates = set()
                    with open(path, encoding="utf-8") as f:
                        for line in f:
                            if line[:10].startswith("20"):
                                old_dates.add(line[:10])
                    new_dates = {r["date"] for r in rows}
                    if new_dates <= old_dates:
                        skip += 1
                        continue
                tmp = path + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    f.write("date,open,high,low,close,volume,amount\n")
                    for r in rows:
                        f.write(f"{r['date']},{r['open']},{r['high']},{r['low']},{r['close']},{r['volume']},{r['amount']}\n")
                os.replace(tmp, path)
                ok += 1
            except Exception as e:
                fail += 1
                print(f"  FAIL {code}: {e}")
            if (ok + skip + fail) % 15 == 0:
                print(f"  进度 ok={ok} skip={skip} fail={fail}")
    print(f"完成: ok={ok} skip={skip} fail={fail} -> {OUT_DIR}")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
