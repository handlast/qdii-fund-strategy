"""行业研报 9B 试点脚本：L0 采集(缓存/网络) + L2 规则基线 + L3 9B 提取。

用法:
  python scripts/industry_report_probe.py --dates 2026-08-07,2026-08-05 --cache-dir <tmp>
  python scripts/industry_report_probe.py --dates 2026-08-07 --fetch   # 网络拉取 q1+q2
"""
import argparse, json, os, re, sys, time, urllib.request, collections
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

REPORT_API = "https://reportapi.eastmoney.com/report/list"
EM_BULL = {"买入", "增持"}
EM_NEUTRAL = {"持有", "中性"}
S_BULL = {"买入", "增持", "看好", "推荐", "超配", "强于大市", "优于大市"}
S_NEUTRAL = {"持有", "中性", "同步大市", "标配"}
POS_WORDS = ["景气", "超预期", "上行", "拐点", "推荐", "看好", "增长", "高增", "放量", "提价", "涨价", "改善", "回升", "加速", "超配", "回暖", "突破", "新高", "需求旺盛", "排产上调", "景气度提升"]
NEG_WORDS = ["下行", "下滑", "承压", "走弱", "低预期", "下修", "降价", "减配", "谨慎", "恶化", "需求疲软", "库存高企", "回落", "收缩", "亏损扩大"]
TOP_BROKERS = {"中信证券", "中金公司", "华泰证券", "国泰君安", "招商证券", "申万宏源", "广发证券", "海通证券", "兴业证券", "中信建投"}

def fetch_day(dt, qtype):
    url = f"{REPORT_API}?industryCode=*&pageSize=100&pageNo=1&qType={qtype}&beginTime={dt}&endTime={dt}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://data.eastmoney.com/report/industry.jshtml"})
    with urllib.request.urlopen(req, timeout=20) as r:
        data = json.loads(r.read().decode("utf-8"))
    pages = (data["hits"] + 99) // 100
    items = list(data["data"])
    for p in range(2, pages + 1):
        u = url.replace("pageNo=1", f"pageNo={p}")
        req = urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://data.eastmoney.com/report/industry.jshtml"})
        with urllib.request.urlopen(req, timeout=20) as r2:
            items += json.loads(r2.read().decode("utf-8"))["data"]
    return {"date": dt, "qtype": qtype, "hits": data["hits"], "items": items}

def l2_annotate(it):
    """L2 规则层：评级映射 + 关键词方向 + 深度/权威标记。"""
    em = it.get("emRatingName") or ""
    s = it.get("sRatingName") or ""
    if em in EM_BULL or s in S_BULL:
        rating_dir = "bull"
    elif em in EM_NEUTRAL or s in S_NEUTRAL:
        rating_dir = "neutral"
    else:
        rating_dir = "none"
    title = it.get("title", "")
    pos = sum(1 for w in POS_WORDS if w in title)
    neg = sum(1 for w in NEG_WORDS if w in title)
    kw_dir = "bull" if pos > neg else ("bear" if neg > pos else "neutral")
    rc = it.get("ratingChange")
    title_k = title
    if "深度报告" in title_k:
        kind = "deep"
    elif "词条" in title_k:
        kind = "encyclopedia"
    elif "周报" in title_k or "周观点" in title_k or "周数据" in title_k:
        kind = "weekly"
    elif "策略" in title_k:
        kind = "strategy"
    elif "点评" in title_k or "快评" in title_k:
        kind = "note"
    elif "跟踪" in title_k or "动态" in title_k:
        kind = "tracking"
    elif "月报" in title_k or "月度" in title_k:
        kind = "monthly"
    else:
        kind = "other"
    return {
        "rating_dir": rating_dir,
        "kw_dir": kw_dir,
        "kw_pos": pos, "kw_neg": neg,
        "is_new_coverage": rc in (2, 4),
        "is_deep": (it.get("attachPages") or 0) >= 15,
        "is_top_broker": (it.get("orgSName") or "") in TOP_BROKERS,
        "heat_30d": it.get("count"),
        "report_kind": kind,
    }

def l2_aggregate(items):
    """按 (date, emIndustryCode) 聚合行业热力。"""
    agg = collections.defaultdict(lambda: {"date": None, "code": None, "name": None, "n": 0,
                                           "orgs": set(), "bull": 0, "neutral": 0, "new_cov": 0,
                                           "deep": 0, "top_broker": 0, "kw_bull": 0, "kw_bear": 0,
                                           "heat_30d": 0})
    for it in items:
        code = it.get("emIndustryCode") or it.get("industryCode") or "unknown"
        a = agg[(it["date"], code)]
        a["date"] = it["date"]; a["code"] = code; a["name"] = it.get("industryName") or code
        a["n"] += 1; a["orgs"].add(it.get("orgSName") or "")
        a["heat_30d"] = max(a["heat_30d"], it.get("count") or 0)
        ann = l2_annotate(it)
        if ann["rating_dir"] == "bull": a["bull"] += 1
        elif ann["rating_dir"] == "neutral": a["neutral"] += 1
        if ann["is_new_coverage"]: a["new_cov"] += 1
        if ann["is_deep"]: a["deep"] += 1
        if ann["is_top_broker"]: a["top_broker"] += 1
        if ann["kw_dir"] == "bull": a["kw_bull"] += 1
        elif ann["kw_dir"] == "bear": a["kw_bear"] += 1
    out = []
    for a in agg.values():
        rated = a["bull"] + a["neutral"]
        out.append({
            "date": a["date"], "industry_code": a["code"], "industry": a["name"],
            "report_count": a["n"], "org_count": len(a["orgs"]),
            "bull_count": a["bull"], "neutral_count": a["neutral"],
            "bull_ratio": round(a["bull"] / rated, 4) if rated else None,
            "new_coverage_count": a["new_cov"],
            "deep_count": a["deep"], "top_broker_count": a["top_broker"],
            "kw_bull_count": a["kw_bull"], "kw_bear_count": a["kw_bear"],
            "heat_30d": a["heat_30d"],
        })
    return sorted(out, key=lambda x: (-x["report_count"], x["industry"]))

PROMPT = """你是行业研报分析助手。根据研报元数据判断该报告的市场方向，只输出 JSON：
{"direction": "看多"或"中性"或"看空", "signals": ["信号词", ...最多3个], "logic": "不超过20字的一句话理由"}
规则（必须遵守）：
- direction 必须基于标题内容整体判断，不要仅凭评级；科普/词条/纯描述性标题倾向"中性"。
- signals 只能从标题内容提取（如：超预期、拐点、景气上行、涨价、政策利好、需求旺盛、库存去化、产能过剩、需求疲弱、价格下行），禁止编造；禁止用"研报数量、热度、份数"。
- ratingChange: 3=维持评级, 4或2=首次评级, 空=无评级（不是上调/下调）。
- emRatingName 只作参考。
研报类型: {kind}
研报: {meta}"""

def l3_9b(item):
    key = os.environ.get("LLM_API_KEY") or os.environ.get("SILICONFLOW_API_KEY")
    if not key:
        return {"error": "no_api_key"}
    meta = json.dumps({k: item.get(k) for k in ("title", "emRatingName", "ratingChange", "industryName", "orgSName", "attachPages")}, ensure_ascii=False)
    kind = l2_annotate(item)["report_kind"]
    prompt = PROMPT.replace("{kind}", kind).replace("{meta}", meta)
    body = json.dumps({"model": "THUDM/GLM-Z1-9B-0414", "messages": [
        {"role": "system", "content": prompt},
        {"role": "user", "content": meta},
    ], "temperature": 0.6, "top_p": 0.95}).encode("utf-8")
    last_err = None
    for attempt in range(3):
        try:
            req = urllib.request.Request("https://api.siliconflow.cn/v1/chat/completions", data=body,
                headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"})
            with urllib.request.urlopen(req, timeout=120) as r:
                resp = json.loads(r.read().decode("utf-8"))
            text = resp["choices"][0]["message"]["content"]
            break
        except Exception as e:
            last_err = e
            time.sleep(2 * (attempt + 1))
    else:
        return {"error": f"api_fail: {last_err}"}
    m = re.search(r"\{", text)
    if not m:
        return {"error": "no_json", "raw": text[:200]}
    try:
        # model may append notes after JSON; raw_decode takes the first complete object
        return json.JSONDecoder().raw_decode(text[m.start():])[0]
    except Exception as e:
        return {"error": f"bad_json: {e}", "raw": text[:200]}

NON_BROKER_ORGS = {"头豹研究院", "头豹", "艾瑞股份", "艾瑞咨询", "联合资信", "零点有数", "益普索", "欧睿"}
RC_SEMANTIC = {3: "维持", 4: "首次", 2: "首次", None: "无评级"}

def l2_postfix(res, item):
    """L2 后处理：确定性重写 + 校验，不覆盖 raw 输出。"""
    rc = item.get("ratingChange")
    out = {"rc_semantic": RC_SEMANTIC.get(rc, f"未知({rc})")}
    org = item.get("orgSName") or ""
    if org in NON_BROKER_ORGS or (not item.get("emRatingName") and org):
        out["confidence"] = "low"
        out["low_reason"] = "non_broker_or_unrated"
    else:
        out["confidence"] = "normal"
    out["report_kind"] = l2_annotate(item)["report_kind"]
    out["rating_dir"] = l2_annotate(item)["rating_dir"]
    out["heat_30d"] = item.get("count")
    return out

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dates", required=True)
    ap.add_argument("--cache-dir", default=None, help="优先读缓存（reportapi 原始响应）")
    ap.add_argument("--fetch", action="store_true", help="网络拉取 q1+q2")
    ap.add_argument("--out", default=os.path.join(os.environ.get("TEMP", "."), "industry_probe"))
    ap.add_argument("--l3-out", default=None, help="L3 输出文件名（默认 l3_9b.jsonl）")
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)
    dates = [d.strip() for d in args.dates.split(",")]
    raw = {}
    for dt in dates:
        for qt in (1, 2):
            key = f"{dt}_q{qt}"
            cached = None
            if args.cache_dir:
                p = os.path.join(args.cache_dir, f"probe_{key}.json")
                if os.path.exists(p):
                    cached = json.load(open(p, encoding="utf-8"))
            if cached:
                raw[key] = cached
            elif args.fetch:
                raw[key] = fetch_day(dt, qt)
            else:
                print(f"skip {key} (no cache, no --fetch)")
    # 合并 q1+q2 记录，q1 为行业层主体
    items = []
    for key, r in raw.items():
        if r["qtype"] == 1:
            for it in r["items"]:
                it["date"] = r["date"]; it["qtype"] = 1
                items.append(it)
    for key, r in raw.items():
        if r["qtype"] == 2:
            for it in r["items"]:
                it["date"] = r["date"]; it["qtype"] = 2
                items.append(it)
    print(f"行业研报: {sum(1 for i in items if i['qtype']==1)} 条, 策略研报: {sum(1 for i in items if i['qtype']==2)} 条")
    # L2 聚合（仅 q1 行业层）
    agg = l2_aggregate([i for i in items if i["qtype"] == 1])
    with open(os.path.join(args.out, "l2_aggregate.jsonl"), "w", encoding="utf-8") as f:
        for row in agg:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(f"L2 行业热力 {len(agg)} 行 -> {os.path.join(args.out, 'l2_aggregate.jsonl')}")
    for row in agg[:8]:
        print(" ", row["date"], row["industry"], "n=%d" % row["report_count"], "org=%d" % row["org_count"],
              "bull_ratio=%s" % row["bull_ratio"], "new=%d" % row["new_coverage_count"], "30d=%s" % row["heat_30d"])
    # L3 9B（可选，4 并发）
    q1_items = [i for i in items if i["qtype"] == 1]
    out_l3 = os.path.join(args.out, args.l3_out or "l3_9b.jsonl")
    with ThreadPoolExecutor(max_workers=4) as ex:
        results = list(ex.map(l3_9b, q1_items))
    with open(out_l3, "w", encoding="utf-8") as f:
        for it, res in zip(q1_items, results):
            f.write(json.dumps({"infoCode": it.get("infoCode"), "title": it.get("title"),
                                "result": res, "l2": l2_postfix(res, it)}, ensure_ascii=False) + "\n")
    print(f"L3 输出 -> {out_l3}")

if __name__ == "__main__":
    main()

