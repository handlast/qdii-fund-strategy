from __future__ import annotations

import csv
import math
import sys
from pathlib import Path

import pandas as pd


try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


BASE_DIR = Path(__file__).resolve().parent.parent
LIB_DIR = BASE_DIR / "_libs"
if LIB_DIR.exists():
    sys.path.insert(0, str(LIB_DIR))
sys.path.insert(0, str(BASE_DIR))

RESULTS_DIR = BASE_DIR / "results"
FUNDS = [
    ("012922", "易方达全球精选混合"),
    ("021842", "国富全球科技互联混合"),
]


def parse_float(value: object) -> float:
    text = str(value).replace("%", "").replace(",", "").strip()
    try:
        return float(text)
    except (TypeError, ValueError):
        return math.nan


def zcode(value: object) -> str:
    return str(value).strip().split(".")[0].zfill(6)


def write_csv(path: Path, rows: list[dict[str, object]]) -> None:
    if not rows:
        return
    keys: list[str] = []
    for row in rows:
        for key in row:
            if key not in keys:
                keys.append(key)
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=keys)
        writer.writeheader()
        writer.writerows(rows)


def find_code_column(df: pd.DataFrame) -> str | None:
    for col in ("代码", "基金代码", "fund_code", "code"):
        if col in df.columns:
            return col
    return None


def find_first_column(df: pd.DataFrame, candidates: tuple[str, ...]) -> str | None:
    for col in candidates:
        if col in df.columns:
            return col
    return None


def probe_purchase(ak) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    meta_rows = []
    match_rows = []
    try:
        raw = ak.fund_purchase_em()
        meta_rows.append(
            {
                "interface": "fund_purchase_em",
                "status": "ok",
                "rows": 0 if raw is None else len(raw),
                "columns": "" if raw is None else "|".join(map(str, raw.columns)),
                "error": "",
            }
        )
    except Exception as exc:
        meta_rows.append(
            {
                "interface": "fund_purchase_em",
                "status": "error",
                "rows": 0,
                "columns": "",
                "error": repr(exc),
            }
        )
        return meta_rows, match_rows

    if raw is None or raw.empty:
        return meta_rows, match_rows
    code_col = find_code_column(raw)
    if code_col is None:
        meta_rows.append(
            {
                "interface": "fund_purchase_em",
                "status": "missing_code_column",
                "rows": len(raw),
                "columns": "|".join(map(str, raw.columns)),
                "error": "missing code column",
            }
        )
        return meta_rows, match_rows

    for fund_code, fund_name in FUNDS:
        matched = raw[raw[code_col].map(zcode).eq(fund_code)]
        if matched.empty:
            match_rows.append(
                {
                    "interface": "fund_purchase_em",
                    "fund_code": fund_code,
                    "fund_name": fund_name,
                    "matched": False,
                    "error": "not found",
                }
            )
            continue
        row = matched.iloc[0]
        match_rows.append(
            {
                "interface": "fund_purchase_em",
                "fund_code": fund_code,
                "fund_name": fund_name,
                "matched": True,
                "raw_name": row.get("基金简称", ""),
                "purchase_status": row.get("申购状态", ""),
                "redeem_status": row.get("赎回状态", ""),
                "daily_purchase_limit": parse_float(row.get("日累计限定金额", "")),
                "min_purchase_amount": parse_float(row.get("购买起点", "")),
                "fee": row.get("手续费", ""),
                "nav_report_date": row.get("最新净值/万份收益-报告时间", ""),
            }
        )
    return meta_rows, match_rows


def normalize_qdii_match(interface: str, fund_code: str, fund_name: str, row: pd.Series) -> dict[str, object]:
    date_col = "估值日期" if "估值日期" in row.index and pd.notna(row.get("估值日期")) else "净值日期"
    premium_col = "T-1溢价率" if "T-1溢价率" in row.index else "溢价率"
    return {
        "interface": interface,
        "fund_code": fund_code,
        "fund_name": fund_name,
        "matched": True,
        "raw_code": row.get("代码", ""),
        "raw_name": row.get("名称", row.get("基金名称", "")),
        "date": row.get(date_col, ""),
        "premium_col": premium_col,
        "qdii_premium_pct": parse_float(row.get(premium_col, "")),
        "price": row.get("现价", row.get("价格", "")),
        "nav": row.get("净值", row.get("估值", "")),
    }


def probe_qdii_premium(ak) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    meta_rows = []
    match_rows = []
    interfaces = ("qdii_e_index_jsl", "qdii_e_comm_jsl", "qdii_a_index_jsl")
    for interface in interfaces:
        func = getattr(ak, interface, None)
        if func is None:
            meta_rows.append(
                {
                    "interface": interface,
                    "status": "missing_function",
                    "rows": 0,
                    "columns": "",
                    "error": "akshare has no such function",
                }
            )
            continue
        try:
            raw = func()
            meta_rows.append(
                {
                    "interface": interface,
                    "status": "ok",
                    "rows": 0 if raw is None else len(raw),
                    "columns": "" if raw is None else "|".join(map(str, raw.columns)),
                    "error": "",
                }
            )
        except Exception as exc:
            meta_rows.append(
                {
                    "interface": interface,
                    "status": "error",
                    "rows": 0,
                    "columns": "",
                    "error": repr(exc),
                }
            )
            continue

        if raw is None or raw.empty:
            continue
        code_col = find_code_column(raw)
        if code_col is None:
            continue
        for fund_code, fund_name in FUNDS:
            matched = raw[raw[code_col].map(zcode).eq(fund_code)]
            if not matched.empty:
                match_rows.append(normalize_qdii_match(interface, fund_code, fund_name, matched.iloc[0]))

    matched_keys = {(row["fund_code"], row["interface"]) for row in match_rows}
    for interface in interfaces:
        for fund_code, fund_name in FUNDS:
            if (fund_code, interface) not in matched_keys:
                match_rows.append(
                    {
                        "interface": interface,
                        "fund_code": fund_code,
                        "fund_name": fund_name,
                        "matched": False,
                        "error": "not found",
                    }
                )
    return meta_rows, match_rows


def probe_value_estimation(ak) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    meta_rows = []
    match_rows = []
    interface = "fund_value_estimation_em:QDII"
    try:
        raw = ak.fund_value_estimation_em(symbol="QDII")
        meta_rows.append(
            {
                "interface": interface,
                "status": "ok",
                "rows": 0 if raw is None else len(raw),
                "columns": "" if raw is None else "|".join(map(str, raw.columns)),
                "error": "",
            }
        )
    except Exception as exc:
        meta_rows.append(
            {
                "interface": interface,
                "status": "error",
                "rows": 0,
                "columns": "",
                "error": repr(exc),
            }
        )
        return meta_rows, match_rows

    if raw is None or raw.empty:
        return meta_rows, match_rows
    code_col = find_code_column(raw)
    if code_col is None:
        return meta_rows, match_rows
    estimate_nav_col = find_first_column(raw, ("估算净值", "估算值", "最新估值", "净值估算"))
    estimate_pct_col = find_first_column(raw, ("估算涨幅", "估算增长率", "日增长率", "涨幅"))
    nav_col = find_first_column(raw, ("单位净值", "最新净值"))
    date_col = find_first_column(raw, ("估算时间", "估算日期", "净值日期", "日期"))

    for fund_code, fund_name in FUNDS:
        matched = raw[raw[code_col].map(zcode).eq(fund_code)]
        if matched.empty:
            match_rows.append(
                {
                    "interface": interface,
                    "fund_code": fund_code,
                    "fund_name": fund_name,
                    "matched": False,
                    "error": "not found",
                }
            )
            continue
        row = matched.iloc[0]
        match_rows.append(
            {
                "interface": interface,
                "fund_code": fund_code,
                "fund_name": fund_name,
                "matched": True,
                "raw_name": row.get("基金名称", row.get("基金简称", "")),
                "date": row.get(date_col, "") if date_col else "",
                "nav": row.get(nav_col, "") if nav_col else "",
                "estimated_nav": row.get(estimate_nav_col, "") if estimate_nav_col else "",
                "estimated_pct": row.get(estimate_pct_col, "") if estimate_pct_col else "",
                "columns": "|".join(map(str, raw.columns)),
            }
        )
    return meta_rows, match_rows


def main() -> None:
    RESULTS_DIR.mkdir(exist_ok=True)
    try:
        import akshare as ak
    except Exception as exc:
        raise RuntimeError("无法导入 akshare，请确认 _libs/akshare 或环境安装可用") from exc

    all_meta = []
    purchase_meta, purchase_matches = probe_purchase(ak)
    qdii_meta, qdii_matches = probe_qdii_premium(ak)
    estimation_meta, estimation_matches = probe_value_estimation(ak)
    all_meta.extend(purchase_meta)
    all_meta.extend(qdii_meta)
    all_meta.extend(estimation_meta)

    write_csv(RESULTS_DIR / "interface_probe_meta.csv", all_meta)
    write_csv(RESULTS_DIR / "interface_probe_purchase_matches.csv", purchase_matches)
    write_csv(RESULTS_DIR / "interface_probe_qdii_matches.csv", qdii_matches)
    write_csv(RESULTS_DIR / "interface_probe_value_estimation_matches.csv", estimation_matches)

    print("\n接口探针结果：")
    for row in all_meta:
        print(
            f"{row['interface']}: {row['status']} rows={row['rows']}"
            + (f" error={row['error']}" if row.get("error") else "")
        )

    print("\n申购/限购匹配：")
    for row in purchase_matches:
        if row.get("matched"):
            print(
                f"{row['fund_name']}（{row['fund_code']}）："
                f"{row.get('purchase_status')}，限额 {row.get('daily_purchase_limit')}，"
                f"起点 {row.get('min_purchase_amount')}"
            )
        else:
            print(f"{row['fund_name']}（{row['fund_code']}）：未匹配")

    print("\nQDII 溢价匹配：")
    matched = [row for row in qdii_matches if row.get("matched")]
    if not matched:
        print("两只基金在集思录 QDII 三个接口里均未匹配到。")
    for row in matched:
        print(
            f"{row['fund_name']}（{row['fund_code']}）@{row['interface']}："
            f"{row.get('qdii_premium_pct')}% date={row.get('date')}"
        )

    print("\n净值估算匹配：")
    matched_estimation = [row for row in estimation_matches if row.get("matched")]
    if not matched_estimation:
        print("两只基金在东方财富 QDII 净值估算接口里均未匹配到。")
    for row in matched_estimation:
        print(
            f"{row['fund_name']}（{row['fund_code']}）："
            f"估算净值 {row.get('estimated_nav')}，估算涨幅 {row.get('estimated_pct')}，"
            f"date={row.get('date')}"
        )

    print(f"\n明细已保存到：{RESULTS_DIR}")


if __name__ == "__main__":
    main()
