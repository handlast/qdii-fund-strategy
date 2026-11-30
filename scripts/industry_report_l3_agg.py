"""L3 9B 分类 -> 行业日频语义因子聚合。

把 per-report 的 direction/signals/logic 按行业聚合为日频因子，
join raw 的 infoCode -> 行业 映射。幂等，可按日增量重跑。

用法:
  python scripts/industry_report_l3_agg.py            # 全部已有 L3 日期
  python scripts/industry_report_l3_agg.py --end 2026-08-10
输出: data/factor/daily/industry_llm/{date}.json
"""
import argparse
import json
import os
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "data" / "reports" / "industry_raw_json"
L3_DIR = ROOT / "data" / "reports" / "industry_l3"
OUT_DIR = ROOT / "data" / "factor" / "daily" / "industry_llm"


def info_to_industry():
    """infoCode -> (industry_name, em_industry_code)。"""
    m = {}
    for f in RAW_DIR.glob("*.json"):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        for it in d.get("items", []):
            code = it.get("infoCode")
            if code:
                m[code] = (it.get("industryName") or "", it.get("emIndustryCode") or it.get("industryCode") or "")
    return m


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--end", default=None)
    args = ap.parse_args()
    end = args.end or date.today().isoformat()
    info_map = info_to_industry()
    files = sorted(f for f in L3_DIR.glob("*.jsonl") if f.stem <= end)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    total = 0
    for f in files:
        dt = f.stem
        rows = []
        for line in f.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rows.append(json.loads(line))
        if not rows:
            continue
        agg = {}
        for r in rows:
            res = r.get("result") or {}
            if res.get("error"):
                continue
            name, code = info_map.get(r.get("infoCode"), ("", ""))
            if not name:
                continue
            a = agg.setdefault((code, name), {"bull": 0, "neutral": 0, "bear": 0, "n": 0,
                                              "low_conf": 0, "signals": {}})
            a["n"] += 1
            dr = res.get("direction")
            if dr == "看多":
                a["bull"] += 1
            elif dr == "看空":
                a["bear"] += 1
            else:
                a["neutral"] += 1
            if (r.get("l2") or {}).get("confidence") == "low":
                a["low_conf"] += 1
            for s in res.get("signals") or []:
                if isinstance(s, str) and s:
                    a["signals"][s] = a["signals"].get(s, 0) + 1
        sectors = []
        for (code, name), a in sorted(agg.items(), key=lambda kv: -kv[1]["n"]):
            rated = a["bull"] + a["neutral"] + a["bear"]
            sectors.append({
                "date": dt,
                "industry_code": code,
                "industry": name,
                "n_llm": a["n"],
                "bull_count": a["bull"],
                "neutral_count": a["neutral"],
                "bear_count": a["bear"],
                "bull_ratio_llm": round(a["bull"] / rated, 4) if rated else None,
                "net_signal": round((a["bull"] - a["bear"]) / rated, 4) if rated else None,
                "low_conf_count": a["low_conf"],
                "top_signals": sorted(a["signals"].items(), key=lambda kv: -kv[1])[:5],
            })
        total += len(sectors)
        out = OUT_DIR / f"{dt}.json"
        tmp = out.with_suffix(".json.tmp")
        tmp.write_text(json.dumps({"date": dt, "industry_count": len(sectors), "sectors": sectors},
                                  ensure_ascii=False), encoding="utf-8")
        tmp.replace(out)
    print(f"聚合 {len(files)} 天 -> {OUT_DIR}，行业行合计 {total}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
