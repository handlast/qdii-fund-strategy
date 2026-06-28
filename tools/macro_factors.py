"""中国宏观因子：A股PE分位、PMI、CPI。

用法:
    python tools/macro_factors.py             # 拉取并缓存
    python tools/macro_factors.py report      # 打印当前值
"""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.config import DATA_DIR

CACHE_DIR = DATA_DIR / "cache" / "macro_cn"
CACHE_DIR.mkdir(parents=True, exist_ok=True)


def fetch_china_pe() -> dict[str, float]:
    """拉取全A等权PE + 10年分位数。"""
    import akshare as ak
    df = ak.stock_a_ttm_lyr()
    if df is None or df.empty:
        return {}
    latest = df.iloc[-1]
    return {
        "date": str(latest.get("date", "")),
        "middle_pe_ttm": float(latest.get("middlePETTM", 0)),
        "average_pe_ttm": float(latest.get("averagePETTM", 0)),
        "close": float(latest.get("close", 0)),
        "pe_pctile_10y": float(latest.get("quantileInRecent10YearsMiddlePeTtm", 0.5) or 0.5),
    }


def fetch_china_pmi() -> dict[str, float]:
    """拉取最新制造业/非制造业PMI。"""
    import akshare as ak
    df = ak.macro_china_pmi()
    if df is None or df.empty:
        return {}
    # 数据倒序，最新在最前
    cols = list(df.columns)
    latest = df.iloc[0]
    return {
        "date": str(latest.iloc[0]),
        "manufacturing_pmi": float(latest.iloc[1]) if pd.notna(latest.iloc[1]) else 0,
        "non_manufacturing_pmi": float(latest.iloc[3]) if len(cols) > 3 and pd.notna(latest.iloc[3]) else 0,
    }


def fetch_china_cpi() -> dict[str, float]:
    """拉取最新CPI同比。"""
    import akshare as ak
    df = ak.macro_china_cpi()
    if df is None or df.empty:
        return {}
    cols = list(df.columns)
    latest = df.iloc[0]
    # 全国-同比 usually at index 1 or find by column name
    cpi_yoy = 0.0
    for i, c in enumerate(cols):
        if "同比" in str(c) and "全国" in str(c):
            cpi_yoy = float(latest.iloc[i]) if pd.notna(latest.iloc[i]) else 0
            break
    if cpi_yoy == 0 and len(cols) > 1:
        cpi_yoy = float(latest.iloc[1]) if pd.notna(latest.iloc[1]) else 0
    return {
        "date": str(latest.iloc[0]),
        "cpi_yoy": cpi_yoy,
    }


def fetch_china_ppi() -> dict[str, float]:
    """拉取最新PPI当月同比。"""
    import akshare as ak
    df = ak.macro_china_ppi()
    if df is None or df.empty:
        return {}
    cols = list(df.columns)
    latest = df.iloc[0]
    # 列: 月份, 本月, 当月同比, 累计
    ppi_yoy = 0.0
    for i, c in enumerate(cols):
        if "同比" in str(c):
            ppi_yoy = float(latest.iloc[i]) if pd.notna(latest.iloc[i]) else 0
            break
    if ppi_yoy == 0 and len(cols) > 2:
        ppi_yoy = float(latest.iloc[2]) if pd.notna(latest.iloc[2]) else 0
    return {
        "date": str(latest.iloc[0]),
        "ppi_yoy": ppi_yoy,
    }


def fetch_china_m2() -> dict[str, float]:
    """拉取最新M2同比增速。"""
    import akshare as ak
    df = ak.macro_china_money_supply()
    if df is None or df.empty:
        return {}
    cols = list(df.columns)
    latest = df.iloc[0]
    m2_yoy = 0.0
    for i, c in enumerate(cols):
        cs = str(c)
        if "M2" in cs and "同比" in cs:
            m2_yoy = float(latest.iloc[i]) if pd.notna(latest.iloc[i]) else 0
            break
    if m2_yoy == 0 and len(cols) > 2:
        m2_yoy = float(latest.iloc[2]) if pd.notna(latest.iloc[2]) else 0
    return {
        "date": str(latest.iloc[0]),
        "m2_yoy": m2_yoy,
    }


def fetch_china_shrz() -> dict[str, float]:
    """拉取最新社会融资规模增量（亿元）。"""
    import akshare as ak
    df = ak.macro_china_shrzgm()
    if df is None or df.empty:
        return {}
    cols = list(df.columns)
    latest = df.iloc[0]
    shrz_total = 0.0
    for i, c in enumerate(cols):
        if "社会" in str(c) or "融资" in str(c) or "增量" in str(c):
            shrz_total = float(latest.iloc[i]) if pd.notna(latest.iloc[i]) else 0
            break
    if shrz_total == 0 and len(cols) > 1:
        shrz_total = float(latest.iloc[1]) if pd.notna(latest.iloc[1]) else 0
    return {
        "date": str(latest.iloc[0]),
        "shrz_total": shrz_total,
    }


def fetch_all_macro() -> dict[str, object]:
    """拉取全部中国宏观因子，返回汇总字典。"""
    result: dict[str, object] = {"fetch_date": date.today().isoformat()}

    pe = fetch_china_pe()
    if pe:
        result["china_pe"] = pe
        result["pe_pctile_10y"] = pe.get("pe_pctile_10y", 0.5)

    pmi = fetch_china_pmi()
    if pmi:
        result["china_pmi"] = pmi

    cpi = fetch_china_cpi()
    if cpi:
        result["china_cpi"] = cpi

    ppi = fetch_china_ppi()
    if ppi:
        result["china_ppi"] = ppi

    m2 = fetch_china_m2()
    if m2:
        result["china_m2"] = m2

    shrz = fetch_china_shrz()
    if shrz:
        result["china_shrz"] = shrz

    # 信用周期信号
    m2_yoy = m2.get("m2_yoy", 0) if m2 else 0
    shrz_total = shrz.get("shrz_total", 0) if shrz else 0
    result["credit_signal"] = credit_cycle_signal(m2_yoy, shrz_total)

    return result


def pe_cycle_signal(pe_pctile: float) -> str:
    """A股PE分位 → 周期信号。"""
    if pe_pctile < 0.20:
        return "低估"
    elif pe_pctile < 0.40:
        return "偏低"
    elif pe_pctile < 0.60:
        return "中性"
    elif pe_pctile < 0.80:
        return "偏高"
    else:
        return "高估"


def ppi_cycle_signal(ppi_yoy: float) -> str:
    """PPI同比 → 通胀/通缩信号。"""
    if ppi_yoy > 5:
        return "强通胀"
    elif ppi_yoy > 2:
        return "温和通胀"
    elif ppi_yoy > -1:
        return "中性"
    elif ppi_yoy > -3:
        return "通缩压力"
    else:
        return "通缩"


def credit_cycle_signal(m2_yoy: float, shrz_total: float) -> str:
    """M2增速 + 社融 → 信用周期信号。"""
    if m2_yoy > 9 and shrz_total > 20000:
        return "宽信用"
    elif m2_yoy > 8:
        return "偏宽"
    elif m2_yoy < 7 and shrz_total < 10000:
        return "紧信用"
    elif m2_yoy < 8:
        return "偏紧"
    else:
        return "中性"


def main() -> None:
    mode = sys.argv[1].lower() if len(sys.argv) > 1 else "report"

    if mode == "report":
        data = fetch_all_macro()
        pe = data.get("china_pe", {})
        pmi = data.get("china_pmi", {})
        cpi = data.get("china_cpi", {})
        ppi = data.get("china_ppi", {})
        m2 = data.get("china_m2", {})
        shrz = data.get("china_shrz", {})
        pctile = data.get("pe_pctile_10y", 0.5)

        print(f"中国宏观因子 | {data.get('fetch_date', '')}")
        print("=" * 50)
        if pe:
            print(f"A股等权PE(TTM): {pe.get('middle_pe_ttm', 0):.2f}")
            print(f"A股平均PE(TTM): {pe.get('average_pe_ttm', 0):.2f}")
            print(f"10年分位: {pctile:.1%} → {pe_cycle_signal(pctile)}")
            print(f"万得全A: {pe.get('close', 0):.2f}")
        if pmi:
            print(f"制造业PMI: {pmi.get('manufacturing_pmi', 0):.1f}")
            print(f"非制造业PMI: {pmi.get('non_manufacturing_pmi', 0):.1f}")
        if cpi:
            print(f"CPI同比: {cpi.get('cpi_yoy', 0):.2f}%")
        if ppi:
            ppi_yoy = ppi.get("ppi_yoy", 0)
            print(f"PPI同比: {ppi_yoy:.1f}% → {ppi_cycle_signal(ppi_yoy)}")
        if m2:
            m2_yoy = m2.get("m2_yoy", 0)
            print(f"M2同比: {m2_yoy:.1f}%")
        if shrz:
            shrz_total = shrz.get("shrz_total", 0)
            print(f"社融增量: {shrz_total:.0f} 亿元")
        print(f"信用周期: {data.get('credit_signal', '未知')}")
    else:
        print(f"未知模式: {mode}")


if __name__ == "__main__":
    main()
