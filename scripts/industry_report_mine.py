"""行业研报 L2 规则层：读 industry_raw_json 全量 -> 行业热力因子（日/周/月）。
用法: python scripts/industry_report_mine.py [--out data/factor/daily/industry_heat]
"""
import argparse, collections, json, math, os, statistics
from datetime import date, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW_DIR = os.path.join(ROOT, "data", "reports", "industry_raw_json")
EM_BULL = {"买入", "增持"}
EM_NEUTRAL = {"持有", "中性"}
S_BULL = {"买入", "增持", "看好", "推荐", "超配", "强于大市", "优于大市"}
S_NEUTRAL = {"持有", "中性", "同步大市", "标配"}
POS_WORDS = ["景气", "超预期", "上行", "拐点", "推荐", "看好", "增长", "高增", "放量", "提价", "涨价", "改善", "回升", "加速", "超配", "回暖", "突破", "新高", "需求旺盛", "排产上调"]
NEG_WORDS = ["下行", "下滑", "承压", "走弱", "低预期", "下修", "降价", "减配", "谨慎", "恶化", "需求疲软", "库存高企", "回落", "收缩"]
TOP_BROKERS = {"中信证券", "中金公司", "华泰证券", "国泰君安", "招商证券", "申万宏源", "广发证券", "海通证券", "兴业证券", "中信建投"}

def report_kind(title):
    if "深度报告" in title: return "deep"
    if "词条" in title: return "encyclopedia"
    if "周报" in title or "周观点" in title or "周数据" in title: return "weekly"
    if "策略" in title: return "strategy"
    if "点评" in title or "快评" in title: return "note"
    if "跟踪" in title or "动态" in title: return "tracking"
    if "月报" in title or "月度" in title: return "monthly"
    return "other"

def annotate(it):
    em = it.get("emRatingName") or ""
    s = it.get("sRatingName") or ""
    if em in EM_BULL or s in S_BULL: rating_dir = "bull"
    elif em in EM_NEUTRAL or s in S_NEUTRAL: rating_dir = "neutral"
    else: rating_dir = "none"
    title = it.get("title", "")
    pos = sum(1 for w in POS_WORDS if w in title)
    neg = sum(1 for w in NEG_WORDS if w in title)
    kw_dir = "bull" if pos > neg else ("bear" if neg > pos else "neutral")
    rc = it.get("ratingChange")
    return {
        "rating_dir": rating_dir, "kw_dir": kw_dir,
        "is_new_coverage": rc in (2, 4),
        "is_deep": (it.get("attachPages") or 0) >= 15,
        "is_top_broker": (it.get("orgSName") or "") in TOP_BROKERS,
        "report_kind": report_kind(title),
    }

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(ROOT, "data", "factor", "daily", "industry_heat"))
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)
    import glob
    files = sorted(glob.glob(os.path.join(RAW_DIR, "*.json")))
    day_items = {}   # date -> list[(code, name, ann)]
    for f in files:
        d = json.load(open(f, encoding="utf-8"))
        dt = d["date"]
        rows = []
        for it in d.get("items", []):
            if it.get("qtype") != 1:
                continue
            code = it.get("emIndustryCode") or it.get("industryCode") or "unknown"
            rows.append((code, it.get("industryName") or code, annotate(it), it.get("count") or 0, it.get("orgSName") or ""))
        if rows:
            day_items[dt] = rows
    dates = sorted(day_items)
    print(f"行业研报覆盖 {len(dates)} 天")

    # 基础日密度
    base = {}   # (dt, code) -> dict
    market_daily = {}  # dt -> 全市场行业研报数
    for dt, rows in day_items.items():
        agg = collections.defaultdict(lambda: {"n": 0, "orgs": set(), "bull": 0, "neutral": 0,
                                               "new_cov": 0, "deep": 0, "top_broker": 0,
                                               "kw_bull": 0, "kw_bear": 0, "heat_30d": 0, "name": ""})
        for code, name, ann, c30, org in rows:
            a = agg[code]
            a["n"] += 1; a["orgs"].add(org)
            a["name"] = name
            a["heat_30d"] = max(a["heat_30d"], c30)
            if ann["rating_dir"] == "bull": a["bull"] += 1
            elif ann["rating_dir"] == "neutral": a["neutral"] += 1
            if ann["is_new_coverage"]: a["new_cov"] += 1
            if ann["is_deep"]: a["deep"] += 1
            if ann["is_top_broker"]: a["top_broker"] += 1
            if ann["kw_dir"] == "bull": a["kw_bull"] += 1
            elif ann["kw_dir"] == "bear": a["kw_bear"] += 1
        market_daily[dt] = sum(a["n"] for a in agg.values())
        for code, a in agg.items():
            rated = a["bull"] + a["neutral"]
            base[(dt, code)] = {
                "date": dt, "industry_code": code, "industry": a["name"],
                "report_count": a["n"], "org_count": len(a["orgs"]),
                "bull_count": a["bull"], "neutral_count": a["neutral"],
                "bull_ratio": round(a["bull"] / rated, 4) if rated else None,
                "new_coverage_count": a["new_cov"],
                "deep_count": a["deep"], "top_broker_count": a["top_broker"],
                "kw_bull_count": a["kw_bull"], "kw_bear_count": a["kw_bear"],
                "heat_30d": a["heat_30d"],
            }

    # 7 日滚动 / 60 日 z / 横截面 rank
    date_idx = {d: i for i, d in enumerate(dates)}
    by_code = collections.defaultdict(list)
    for (dt, code), row in base.items():
        by_code[code].append(row)
    for code, rows in by_code.items():
        rows.sort(key=lambda r: r["date"])
    result = collections.defaultdict(dict)
    # 第一遍：heat_7d
    for (dt, code), row in base.items():
        i = date_idx[dt]
        window = dates[max(0, i - 6):i + 1]
        s7 = sum(base.get((d, code), {}).get("report_count", 0) for d in window)
        m7 = sum(market_daily.get(d, 0) for d in window)
        row["heat_7d"] = round(s7 / m7, 6) if m7 else 0.0
        result[dt][code] = row
    # 第二遍：heat_7d 的 60 日 z-score（同量纲；60 日报告数 <5 的稀疏行业置 None）
    for (dt, code), row in base.items():
        i = date_idx[dt]
        hist = [result.get(d, {}).get(code, {}).get("heat_7d", 0.0) for d in dates[max(0, i - 59):i + 1]]
        cnt60 = sum(base.get((d, code), {}).get("report_count", 0) for d in dates[max(0, i - 59):i + 1])
        mu = statistics.mean(hist); sd = statistics.pstdev(hist)
        if sd > 0 and cnt60 >= 5:
            row["heat_7d_z"] = round((row["heat_7d"] - mu) / sd, 4)
        else:
            row["heat_7d_z"] = None
    # 横截面 rank
    for dt in dates:
        rows = sorted(result[dt].values(), key=lambda r: -r["heat_7d"])
        n = len(rows)
        for rank, r in enumerate(rows, 1):
            r["heat_rank_pct"] = round(rank / n, 4) if n else None

    # 输出每日文件
    total_rows = 0
    for dt in dates:
        rows = sorted(result[dt].values(), key=lambda r: (-r["report_count"], r["industry"]))
        rec = {"date": dt, "industry_count": len(rows), "sectors": rows}
        with open(os.path.join(args.out, f"{dt}.json"), "w", encoding="utf-8") as f:
            json.dump(rec, f, ensure_ascii=False)
        total_rows += len(rows)
    print(f"输出 {len(dates)} 天 / {total_rows} 行 -> {args.out}")

    # 周/月聚合（对日频重采样，滚动因子取周期末值）
    def resample(period_dates, dir_name, key_func):
        out_dir = os.path.join(os.path.dirname(os.path.dirname(args.out)), dir_name, "industry_heat")
        os.makedirs(out_dir, exist_ok=True)
        groups = collections.OrderedDict()
        for dt in period_dates:
            key = key_func(dt)
            groups.setdefault(key, []).append(dt)
        n_files = 0
        for key, dts in groups.items():
            dts = [d for d in dts if d in result]
            if not dts:
                continue
            agg = collections.defaultdict(lambda: {"n": 0, "orgs": set(), "bull": 0, "neutral": 0,
                                                   "new_cov": 0, "deep": 0, "top_broker": 0,
                                                   "kw_bull": 0, "kw_bear": 0, "heat_30d": 0,
                                                   "heat_7d": 0.0, "rank": 1.0, "industry": ""})
            for dt in dts:
                for r in result[dt].values():
                    a = agg[r["industry_code"]]
                    a["n"] += r["report_count"]
                    a["bull"] += r["bull_count"]; a["neutral"] += r["neutral_count"]
                    a["new_cov"] += r["new_coverage_count"]; a["deep"] += r["deep_count"]
                    a["top_broker"] += r["top_broker_count"]
                    a["kw_bull"] += r["kw_bull_count"]; a["kw_bear"] += r["kw_bear_count"]
                    a["heat_30d"] = max(a["heat_30d"], r["heat_30d"])
                    a["heat_7d"] = r["heat_7d"]
                    a["rank"] = r["heat_rank_pct"] if r["heat_rank_pct"] is not None else a["rank"]
                    a["industry"] = r["industry"]
            rows = []
            for code, a in agg.items():
                rated = a["bull"] + a["neutral"]
                rows.append({
                    "period": key, "industry_code": code, "industry": a["industry"],
                    "report_count": a["n"], "bull_count": a["bull"], "neutral_count": a["neutral"],
                    "bull_ratio": round(a["bull"] / rated, 4) if rated else None,
                    "new_coverage_count": a["new_cov"], "deep_count": a["deep"],
                    "top_broker_count": a["top_broker"],
                    "kw_bull_count": a["kw_bull"], "kw_bear_count": a["kw_bear"],
                    "heat_30d": a["heat_30d"], "heat_7d": round(a["heat_7d"], 6),
                    "heat_rank_pct": a["rank"],
                })
            rows.sort(key=lambda r: -r["report_count"])
            with open(os.path.join(out_dir, f"{key}.json"), "w", encoding="utf-8") as f:
                json.dump({"period": key, "industry_count": len(rows), "sectors": rows}, f, ensure_ascii=False)
            n_files += 1
        print(f"输出 {dir_name} {n_files} 个 -> {out_dir}")

    resample(dates, "weekly", lambda d: date.fromisoformat(d).strftime("%G-W%V"))
    resample(dates, "monthly", lambda d: d[:7])
    # 抽查最近一天
    last = dates[-1]
    print(f"最近一天 {last}:")
    for r in sorted(result[last].values(), key=lambda x: -x["report_count"])[:8]:
        print(f"  {r['industry']:<8} n={r['report_count']:<3} org={r['org_count']:<2} br={r['bull_ratio']} h7={r['heat_7d']} z={r['heat_7d_z']} rank={r['heat_rank_pct']}")

if __name__ == "__main__":
    main()
