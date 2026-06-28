"""Tushare Pro 数据源：宏观数据、资金流、基金持股。

需要先在 https://tushare.pro 注册获取 token，然后:
    tushare set_token YOUR_TOKEN

用法:
    python tools/data_tushare.py macro                    # 宏观数据概览
    python tools/data_tushare.py moneyflow                # 沪深港通资金流
    python tools/data_tushare.py fund_holdings 2025 4     # 基金持股（年+季）
"""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.config import DATA_DIR

CACHE_DIR = DATA_DIR / "cache" / "tushare"


def _get_pro():
    """获取 tushare pro api，失败返回 None。"""
    try:
        import tushare as ts
        pro = ts.pro_api()
        return pro
    except Exception as e:
        print(f"  [ERROR] tushare 未配置 token: {e}")
        print(f"  请先运行: tushare set_token YOUR_TOKEN")
        print(f"  注册地址: https://tushare.pro")
        return None


# ── 宏观数据 ────────────────────────────────────────────────────────────────


def get_cpi() -> pd.DataFrame:
    """获取 CPI 数据。"""
    pro = _get_pro()
    if not pro:
        return pd.DataFrame()
    try:
        return pro.cpi()
    except Exception as e:
        print(f"  [WARN] CPI 拉取失败: {e}")
        return pd.DataFrame()


def get_gdp(year: str = "") -> pd.DataFrame:
    """获取 GDP 数据。year 为空返回全部。"""
    pro = _get_pro()
    if not pro:
        return pd.DataFrame()
    try:
        return pro.gdp(start_year=year, end_year=year) if year else pro.gdp()
    except Exception as e:
        print(f"  [WARN] GDP 拉取失败: {e}")
        return pd.DataFrame()


def get_money_supply() -> pd.DataFrame:
    """获取货币供应量 M0/M1/M2。"""
    pro = _get_pro()
    if not pro:
        return pd.DataFrame()
    try:
        return pro.cn_m()
    except Exception as e:
        print(f"  [WARN] 货币供应量拉取失败: {e}")
        return pd.DataFrame()


def get_shibor(start_date: str = "", end_date: str = "") -> pd.DataFrame:
    """获取 SHIBOR 利率。"""
    pro = _get_pro()
    if not pro:
        return pd.DataFrame()
    try:
        params = {}
        if start_date:
            params["start_date"] = start_date.replace("-", "")
        if end_date:
            params["end_date"] = end_date.replace("-", "")
        return pro.shibor(**params)
    except Exception as e:
        print(f"  [WARN] SHIBOR 拉取失败: {e}")
        return pd.DataFrame()


# ── 资金流 ──────────────────────────────────────────────────────────────────


def get_moneyflow_hsgt(trade_date: str = "") -> pd.DataFrame:
    """获取沪深港通资金流向。trade_date 格式: 20260627。"""
    pro = _get_pro()
    if not pro:
        return pd.DataFrame()
    try:
        params = {}
        if trade_date:
            params["trade_date"] = trade_date.replace("-", "")
        return pro.moneyflow_hsgt(**params)
    except Exception as e:
        print(f"  [WARN] 沪深港通资金流拉取失败: {e}")
        return pd.DataFrame()


# ── 基金持股 ────────────────────────────────────────────────────────────────


def get_fund_holdings(year: str, quarter: str) -> pd.DataFrame:
    """获取基金持股数据。year=2025, quarter=4。"""
    pro = _get_pro()
    if not pro:
        return pd.DataFrame()
    try:
        return pro.fund_portfolio(year=year, quarter=quarter)
    except Exception as e:
        print(f"  [WARN] 基金持股拉取失败: {e}")
        return pd.DataFrame()


# ── 交易日历 ────────────────────────────────────────────────────────────────


def get_trade_cal(exchange: str = "SSE") -> pd.DataFrame:
    """获取交易日历。exchange: SSE=上交所, SZSE=深交所。"""
    pro = _get_pro()
    if not pro:
        return pd.DataFrame()
    try:
        return pro.trade_cal(exchange=exchange)
    except Exception as e:
        print(f"  [WARN] 交易日历拉取失败: {e}")
        return pd.DataFrame()


# ── CLI ─────────────────────────────────────────────────────────────────────


def main() -> None:
    if len(sys.argv) < 2:
        print("用法:")
        print("  python tools/data_tushare.py macro                    # 宏观数据")
        print("  python tools/data_tushare.py moneyflow                # 沪深港通资金流")
        print("  python tools/data_tushare.py fund_holdings 2025 4     # 基金持股")
        print("  python tools/data_tushare.py shibor                   # SHIBOR利率")
        sys.exit(1)

    mode = sys.argv[1].lower()

    if mode == "macro":
        print("=== CPI ===")
        df = get_cpi()
        print(df.head(10).to_string() if not df.empty else "无数据")
        print("\n=== GDP ===")
        df = get_gdp()
        print(df.head(10).to_string() if not df.empty else "无数据")
        print("\n=== 货币供应量 ===")
        df = get_money_supply()
        print(df.head(10).to_string() if not df.empty else "无数据")
    elif mode == "moneyflow":
        df = get_moneyflow_hsgt()
        print(f"沪深港通资金流: {len(df)} 条")
        if not df.empty:
            print(df.head(20).to_string())
    elif mode == "fund_holdings":
        year = sys.argv[2] if len(sys.argv) > 2 else "2025"
        quarter = sys.argv[3] if len(sys.argv) > 3 else "4"
        df = get_fund_holdings(year, quarter)
        print(f"基金持股 ({year}Q{quarter}): {len(df)} 条")
        if not df.empty:
            print(df.head(20).to_string())
    elif mode == "shibor":
        df = get_shibor()
        print(f"SHIBOR: {len(df)} 条")
        if not df.empty:
            print(df.tail(10).to_string())
    else:
        print(f"未知模式: {mode}")
        sys.exit(1)


if __name__ == "__main__":
    main()
