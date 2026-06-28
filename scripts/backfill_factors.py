"""回填 daily_factors 缺失字段。

可回填:
  - fund_premium_score: QDII ETF/LOF 从集思录拉溢价，非ETF保持50
  - ssf_overlap_count: 社保重仓 vs 基金持仓重合数（需SSF接口可用）
  - xly_overlap_count: XLY持仓 vs 基金持仓重合数（间接，A股基金天然为0）
  - resonance_score: 基于overlap计算

不可回填（需要你定义逻辑）:
  - resonance_score 的打分公式（目前只是布尔转数值）

用法:
    python scripts/backfill_factors.py
"""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

import pandas as pd
from core.config import DATA_DIR
from core.db import get_connection, DB_PATH


def fetch_qdii_premiums() -> dict[str, float]:
    """从集思录拉QDII ETF/LOF溢价率。返回 {代码: 溢价%}。"""
    import akshare as ak
    try:
        df = ak.qdii_e_comm_jsl()
        premiums = {}
        for _, row in df.iterrows():
            code = str(row.iloc[0]).strip()
            premium_str = str(row.iloc[3]).replace("%", "").strip()
            try:
                premiums[code] = float(premium_str)
            except (ValueError, TypeError):
                pass
        return premiums
    except Exception as e:
        print(f"  [WARN] 集思录溢价拉取失败: {e}")
        return {}


def fetch_fund_holdings_map() -> dict[str, list[str]]:
    """获取每只基金的重仓股代码。返回 {基金代码: [股票代码...]}。"""
    import akshare as ak
    result = {}
    from core.config import FUNDS
    for fund in FUNDS:
        code = str(fund["code"])
        try:
            df = ak.fund_portfolio_hold_em(symbol=code, date=str(date.today().year))
            if df is None or df.empty:
                result[code] = []
                continue
            col = df.columns[1]
            codes = []
            for raw in df[col].dropna().tolist():
                c = str(raw).strip()
                if len(c) == 6 and c[0] in "036":
                    codes.append(c)
            result[code] = codes
        except Exception:
            result[code] = []
    return result


def fetch_ssf_top50() -> set[str]:
    """获取社保重仓前50的股票代码（直接调API绕过akshare bug）。"""
    import requests
    try:
        url = "http://data.eastmoney.com/dataapi/zlsj/list"
        params = {
            "date": "2026-03-31", "type": "3", "zjc": "0",
            "sortField": "HOULD_NUM", "sortDirec": "1",
            "pageNum": "1", "pageSize": "500", "p": "1", "pageNo": "1",
        }
        r = requests.get(url, params=params, timeout=15)
        data = r.json()
        items = data.get("data", [])
        if not items:
            return set()
        # 按持股市值排序取前50
        items.sort(key=lambda x: x.get("HOLD_VALUE", 0), reverse=True)
        return {str(it["SECURITY_CODE"]).zfill(6) for it in items[:50]}
    except Exception as e:
        print(f"  [WARN] 社保数据获取失败: {e}")
    return set()


# XLY 硬编码持仓（美股可选消费龙头）
XLY_HOLDINGS = {
    "AMZN", "TSLA", "HD", "MCD", "NKE", "LOW", "SBUX", "TJX",
    "BKNG", "CMG", "ORLY", "MAR", "GM", "F", "ROST", "DHI",
    "LEN", "YUM", "EBAY", "APTV",
}


def backfill() -> None:
    if not DB_PATH.exists():
        print("数据库不存在")
        return

    # 1. 拉溢价数据
    print("[1/3] 拉QDII溢价数据...")
    premiums = fetch_qdii_premiums()
    print(f"  获取 {len(premiums)} 只ETF/LOF溢价")

    # 2. 拉持仓数据
    print("[2/3] 拉基金持仓...")
    holdings_map = fetch_fund_holdings_map()
    for code, stocks in holdings_map.items():
        print(f"  {code}: {len(stocks)} 只重仓股")

    # 3. 社保重仓
    print("[3/3] 拉社保重仓...")
    ssf_codes = fetch_ssf_top50()
    print(f"  社保重仓前50: {len(ssf_codes)} 只")

    # 计算各基金的 overlap
    ssf_overlap = {}
    for fund_code, stocks in holdings_map.items():
        overlap = [s for s in stocks if s in ssf_codes]
        ssf_overlap[fund_code] = len(overlap)

    # 回填 DB
    print("\n回填 daily_factors...")
    conn = get_connection()

    # 获取每只基金最新日期的因子行
    funds = conn.execute(
        "SELECT DISTINCT fund_code FROM daily_factors"
    ).fetchall()

    updated = 0
    for (fund_code,) in funds:
        # 最新一行
        row = conn.execute(
            "SELECT id, snapshot_date, fund_premium_score, resonance_score, "
            "xly_overlap_count, ssf_overlap_count "
            "FROM daily_factors WHERE fund_code = ? ORDER BY snapshot_date DESC LIMIT 1",
            (fund_code,),
        ).fetchone()
        if not row:
            continue

        row_id, snap_date, old_premium, old_resonance, old_xly, old_ssf = row

        # fund_premium_score: 如果是50且有溢价数据则更新
        new_premium = old_premium
        if old_premium == 50.0 and fund_code in premiums:
            # 溢价转分数: invert=True, 范围-3~8映射到0~100
            p = premiums[fund_code]
            new_premium = max(0, min(100, (8 - p) / 11 * 100))

        # ssf_overlap_count
        new_ssf = ssf_overlap.get(fund_code, 0)

        # xly_overlap_count: A股基金 vs 美股XLY，天然为0
        new_xly = 0

        # resonance_score: 基于overlap
        # ponytail: 简单公式，有重叠就给分，后续可调
        new_resonance = min(100, (new_ssf + new_xly) * 10) if (new_ssf + new_xly) > 0 else 0

        if (new_premium != old_premium or new_ssf != old_ssf or
                new_xly != old_xly or new_resonance != old_resonance):
            conn.execute(
                "UPDATE daily_factors SET "
                "fund_premium_score = ?, resonance_score = ?, "
                "xly_overlap_count = ?, ssf_overlap_count = ? "
                "WHERE id = ?",
                (round(new_premium, 2), round(new_resonance, 2),
                 new_xly, new_ssf, row_id),
            )
            updated += 1
            print(f"  {fund_code} ({snap_date}): "
                  f"premium {old_premium:.1f}->{new_premium:.1f}, "
                  f"ssf_overlap {old_ssf}->{new_ssf}, "
                  f"resonance {old_resonance:.1f}->{new_resonance:.1f}")

    conn.commit()
    conn.close()
    print(f"\n完成: 更新 {updated} 行")


if __name__ == "__main__":
    backfill()
