"""Baostock 数据源：A股基本面、分红、行业分类。

用法:
    python tools/data_baostock.py dividend 600519       # 个股分红数据
    python tools/data_baostock.py industry              # 全行业分类
    python tools/data_baostock.py trade_dates 2026      # 指定年份交易日
    python tools/data_baostock.py holdings_analysis     # 持仓基金重仓股基本面
"""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.config import DATA_DIR, FUNDS

CACHE_DIR = DATA_DIR / "cache" / "baostock"


def _get_bs():
    """延迟导入 baostock。"""
    import baostock as bs
    return bs


def _login():
    bs = _get_bs()
    lg = bs.login()
    if lg.error_code != "0":
        raise RuntimeError(f"baostock login failed: {lg.error_msg}")
    return bs


def _logout(bs):
    try:
        bs.logout()
    except Exception as e:
        log.debug("baostock logout失败: %s", e)


def _query_to_df(rs) -> pd.DataFrame:
    """将 baostock ResultData 转成 DataFrame。"""
    rows = []
    while (rs.error_code == "0") and rs.next():
        rows.append(rs.get_row_data())
    return pd.DataFrame(rows, columns=rs.fields)


# ── 个股分红 ────────────────────────────────────────────────────────────────


def get_dividend(stock_code: str, year: str = "", year_type: str = "report") -> pd.DataFrame:
    """获取个股分红数据。stock_code 格式: sh.600519 或 600519（自动补前缀）。"""
    bs = _login()
    try:
        code = _normalize_code(stock_code)
        rs = bs.query_dividend_data(code=code, year=year, yearType=year_type)
        df = _query_to_df(rs)
        return df
    finally:
        _logout(bs)


def get_stock_basic(stock_code: str = "", code_name: str = "") -> pd.DataFrame:
    """获取A股证券基本资料。"""
    bs = _login()
    try:
        code = _normalize_code(stock_code) if stock_code else ""
        rs = bs.query_stock_basic(code=code, code_name=code_name)
        return _query_to_df(rs)
    finally:
        _logout(bs)


def get_industry(date_str: str = "") -> pd.DataFrame:
    """获取行业分类。date_str 格式: 2026-06-27。"""
    bs = _login()
    try:
        rs = bs.query_stock_industry(date=date_str)
        return _query_to_df(rs)
    finally:
        _logout(bs)


def get_trade_dates(start_date: str, end_date: str) -> pd.DataFrame:
    """获取交易日历。"""
    bs = _login()
    try:
        rs = bs.query_trade_dates(start_date=start_date, end_date=end_date)
        return _query_to_df(rs)
    finally:
        _logout(bs)


def get_cash_flow(stock_code: str, year: str = "", quarter: str = "") -> pd.DataFrame:
    """获取季频现金流量数据。"""
    bs = _login()
    try:
        code = _normalize_code(stock_code)
        rs = bs.query_cash_flow_data(code=code, year=year, quarter=quarter)
        return _query_to_df(rs)
    finally:
        _logout(bs)


def get_operation_data(stock_code: str, year: str = "", quarter: str = "") -> pd.DataFrame:
    """获取季频营运能力数据。"""
    bs = _login()
    try:
        code = _normalize_code(stock_code)
        rs = bs.query_operation_data(code=code, year=year, quarter=quarter)
        return _query_to_df(rs)
    finally:
        _logout(bs)


def get_index_stocks(index_name: str = "hs300", date_str: str = "") -> pd.DataFrame:
    """获取指数成分股。index_name: hs300, sz50, zz500。"""
    bs = _login()
    try:
        func_map = {
            "hs300": bs.query_hs300_stocks,
            "sz50": bs.query_sz50_stocks,
            "zz500": bs.query_zz500_stocks,
        }
        func = func_map.get(index_name)
        if not func:
            print(f"  [ERROR] 不支持的指数: {index_name}")
            return pd.DataFrame()
        rs = func(date=date_str)
        return _query_to_df(rs)
    finally:
        _logout(bs)


# ── 持仓分析 ────────────────────────────────────────────────────────────────


def holdings_analysis() -> None:
    """分析持仓基金重仓股的基本面数据。"""
    from tools.news_fetch import _get_fund_holdings_codes

    CACHE_DIR.mkdir(parents=True, exist_ok=True)

    stock_codes = _get_fund_holdings_codes()
    if not stock_codes:
        print("[WARN] 无重仓股数据")
        return

    print(f"[holdings] 分析 {len(stock_codes)} 只重仓股基本面...")

    results = []
    for code in stock_codes:
        try:
            # 分红数据
            div_df = get_dividend(code, year="2025")
            div_count = len(div_df) if not div_df.empty else 0
            latest_div = ""
            if not div_df.empty and "dividPreTaxDate" in div_df.columns:
                latest_div = str(div_df.iloc[0].get("dividPreTaxDate", ""))

            # 基本资料
            basic_df = get_stock_basic(code)
            name = ""
            industry = ""
            if not basic_df.empty:
                name = str(basic_df.iloc[0].get("code_name", ""))
                industry = str(basic_df.iloc[0].get("industry", ""))

            results.append({
                "code": code,
                "name": name,
                "industry": industry,
                "dividend_count": div_count,
                "latest_dividend_date": latest_div,
            })
            print(f"  {code} ({name}): 行业={industry}, 分红{div_count}次")
        except Exception as e:
            print(f"  {code}: 失败 {e}")

    # 保存结果
    today = date.today().isoformat()
    out_path = CACHE_DIR / f"holdings_{today}.json"
    import json
    out_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n  [OK] 保存 {len(results)} 条 -> {out_path}")


# ── 辅助 ────────────────────────────────────────────────────────────────────


def _normalize_code(code: str) -> str:
    """将 600519 转成 sh.600519 格式。"""
    code = str(code).strip()
    if "." in code:
        return code
    if code.startswith("6"):
        return f"sh.{code}"
    elif code.startswith(("0", "3")):
        return f"sz.{code}"
    return code


# ── CLI ─────────────────────────────────────────────────────────────────────


def main() -> None:
    if len(sys.argv) < 2:
        print("用法:")
        print("  python tools/data_baostock.py dividend 600519       # 个股分红")
        print("  python tools/data_baostock.py industry              # 行业分类")
        print("  python tools/data_baostock.py trade_dates 2026      # 交易日历")
        print("  python tools/data_baostock.py index_stocks hs300    # 指数成分股")
        print("  python tools/data_baostock.py holdings_analysis     # 重仓股分析")
        sys.exit(1)

    mode = sys.argv[1].lower()

    if mode == "dividend":
        if len(sys.argv) < 3:
            print("需要传入股票代码")
            sys.exit(1)
        df = get_dividend(sys.argv[2], year=sys.argv[3] if len(sys.argv) > 3 else "")
        print(df.to_string() if not df.empty else "无数据")
    elif mode == "industry":
        df = get_industry()
        print(f"行业分类: {len(df)} 条")
        if not df.empty:
            print(df.head(20).to_string())
    elif mode == "trade_dates":
        year = sys.argv[2] if len(sys.argv) > 2 else str(date.today().year)
        df = get_trade_dates(f"{year}-01-01", f"{year}-12-31")
        trade_days = df[df["is_trading_day"] == "1"] if "is_trading_day" in df.columns else df
        print(f"{year} 交易日: {len(trade_days)} 天")
    elif mode == "index_stocks":
        idx = sys.argv[2] if len(sys.argv) > 2 else "hs300"
        df = get_index_stocks(idx)
        print(f"{idx} 成分股: {len(df)} 只")
        if not df.empty:
            print(df.head(20).to_string())
    elif mode == "holdings_analysis":
        holdings_analysis()
    else:
        print(f"未知模式: {mode}")
        sys.exit(1)


if __name__ == "__main__":
    main()
