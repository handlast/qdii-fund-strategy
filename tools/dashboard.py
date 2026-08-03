"""零依赖 Web 仪表盘：持仓概览、每日研报、基金/美元操作。

启动: python tools/dashboard.py
访问: http://localhost:8899
"""

from __future__ import annotations

import json
import logging
import subprocess

log = logging.getLogger(__name__)
import sys
import threading
from datetime import date, datetime
from http.server import HTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlparse, parse_qs

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from core.config import FUNDS, FUND_CODE_TO_NAME, DATA_DIR, RESULTS_DIR
from core.db import (
    init_db, load_all_trades, load_daily_snapshots, load_all_snapshots,
    get_latest_snapshot, get_connection, DB_PATH,
    load_fund_ratings, load_fund_risk_metrics, load_fund_managers,
)

PORT = 8899

# ── API 路由 ──────────────────────────────────────────────────────────────────

def api_positions() -> dict:
    """全部基金当前持仓概览。"""
    init_db()
    result = []
    for fund in FUNDS:
        code = str(fund["code"])
        name = str(fund["name"])
        trades = load_all_trades()
        fund_trades = trades[trades["fund_code"] == code] if not trades.empty else trades

        total_shares = 0.0
        total_cost = 0.0
        if not fund_trades.empty:
            buys = fund_trades[fund_trades["action"].str.contains("买")]
            sells = fund_trades[fund_trades["action"].str.contains("卖")]
            total_shares = float(buys["shares"].sum() - sells["shares"].sum())
            total_cost = float((buys["amount"] + buys["fee"]).sum() - (sells["amount"] - sells["fee"]).sum())

        snapshot = get_latest_snapshot(code)
        if snapshot:
            nav = float(snapshot["nav"])
        elif not fund_trades.empty:
            nav = float(fund_trades.iloc[-1]["nav"])
        else:
            nav = 0.0
        market_value = total_shares * nav
        avg_cost = total_cost / total_shares if total_shares > 0 else 0.0
        pnl = market_value - total_cost
        pnl_pct = (market_value / total_cost - 1) if total_cost > 0 else 0.0

        result.append({
            "code": code,
            "name": name,
            "role": str(fund.get("role", "")),
            "nav": round(nav, 4),
            "total_shares": round(total_shares, 4),
            "total_cost": round(total_cost, 2),
            "market_value": round(market_value, 2),
            "avg_cost": round(avg_cost, 6),
            "pnl": round(pnl, 2),
            "pnl_pct": round(pnl_pct, 4),
            "last_trade_date": str(snapshot["snapshot_date"])[:10] if snapshot else "",
            "last_score": float(snapshot["execution_score"]) if snapshot else 50.0,
        })

    total_mv = sum(r["market_value"] for r in result)
    total_cost = sum(r["total_cost"] for r in result)
    total_pnl = total_mv - total_cost
    return {
        "funds": result,
        "summary": {
            "total_market_value": round(total_mv, 2),
            "total_cost": round(total_cost, 2),
            "total_pnl": round(total_pnl, 2),
            "total_pnl_pct": round((total_mv / total_cost - 1) if total_cost > 0 else 0, 4),
        },
    }


def api_snapshots(fund_code: str = "012922", days: int = 30) -> list[dict]:
    """指定基金最近 N 天快照。"""
    init_db()
    df = load_daily_snapshots(fund_code, days)
    if df.empty:
        return []
    return df.to_dict(orient="records")


def api_recommendation(fund_code: str = "012922") -> dict:
    """生成投资建议。"""
    from strategies.position_tracker import generate_recommendation
    init_db()
    return generate_recommendation(fund_code)


def api_trades(fund_code: str | None = None, limit: int = 20) -> list[dict]:
    """最近交易记录。"""
    init_db()
    if fund_code:
        from core.db import load_trades
        df = load_trades(fund_code)
    else:
        df = load_all_trades()
    if df.empty:
        return []
    return df.tail(limit).to_dict(orient="records")


def api_market_summary() -> dict:
    """关键市场指标快照（从缓存读取最新值）。"""
    cache_dir = DATA_DIR / "cache"
    indicators = {}

    # 尝试从结果文件读取最新市场数据
    for csv_path in sorted(RESULTS_DIR.glob("*latest_recommendation.csv"), key=lambda f: f.stat().st_mtime, reverse=True):
        try:
            import pandas as pd
            df = pd.read_csv(csv_path)
            if not df.empty:
                row = df.iloc[-1]
                for col in df.columns:
                    val = row[col]
                    if isinstance(val, (int, float)) and not (val != val):  # not NaN
                        indicators[col] = round(float(val), 4)
                break
        except Exception as e:
            log.debug("指标数据读取失败: %s", e)
            continue

    return {
        "indicators": indicators,
        "data_dir": str(DATA_DIR),
        "results_dir": str(RESULTS_DIR),
        "db_path": str(DB_PATH),
    }


def api_smart_money() -> dict:
    """聪明钱信号面板：XLY动量 + 社保重合 + 溢价排雷。"""
    from tools.macro_monitor import xly_momentum_signal, ssf_overlap_score, premium_defense_level
    import pandas as pd

    # ① XLY 海外聪明钱
    xly = xly_momentum_signal()

    # ② 社保国家队重合（简化：用基金名称关键词做粗略匹配）
    ssf_result: dict[str, object] = {"count": 0, "stocks": [], "detail": "无数据"}
    try:
        from core.data_fetcher import fetch_ssf_stock_list
        ssf_df = fetch_ssf_stock_list()
        if ssf_df is not None and not ssf_df.empty:
            top50 = ssf_df.nlargest(50, "持股市值")
            ssf_names = set(top50["股票简称"].dropna().tolist())
            ssf_result = {
                "count": len(ssf_names),
                "stocks": sorted(ssf_names)[:10],
                "detail": f"社保重仓前50：{len(ssf_names)}只股票",
            }
    except Exception as exc:
        ssf_result["detail"] = f"获取失败: {exc}"

    # ③ 溢价排雷（逐基金）
    premiums: list[dict] = []
    init_db()
    for fund in FUNDS:
        code = str(fund["code"])
        name = str(fund["name"])
        try:
            from core.data_fetcher import fetch_qdii_premium_from_jsl
            pdf = fetch_qdii_premium_from_jsl(code)
            if pdf is not None and not pdf.empty:
                latest = float(pdf["qdii_premium_pct"].iloc[-1])
                level, desc = premium_defense_level(latest)
                premiums.append({"code": code, "name": name, "premium": round(latest, 2), "level": level, "detail": desc})
            else:
                premiums.append({"code": code, "name": name, "premium": None, "level": "safe", "detail": "无溢价数据"})
        except Exception:
            premiums.append({"code": code, "name": name, "premium": None, "level": "safe", "detail": "获取失败"})

    return {
        "xly": xly,
        "ssf": ssf_result,
        "premiums": premiums,
    }


def api_news() -> dict:
    """新闻/研报信号面板：从 SQLite 读取。"""
    from core.db import load_news_aggregate, load_news_latest, DB_PATH
    from datetime import timedelta

    today = date.today().isoformat()
    agg = load_news_aggregate(today)

    # 如果今天没数据，找最近一天有数据的
    if not agg:
        if DB_PATH.exists():
            with get_connection() as conn:
                row = conn.execute(
                    "SELECT DISTINCT news_date FROM news_items ORDER BY news_date DESC LIMIT 1"
                ).fetchone()
                if row:
                    agg = load_news_aggregate(row[0])

    # 最新几条新闻
    recent_df = load_news_latest(days=1)
    recent_items = []
    if not recent_df.empty:
        for _, r in recent_df.head(10).iterrows():
            recent_items.append({
                "source": str(r.get("source", "")),
                "title": str(r.get("title", ""))[:80],
                "sentiment": int(r.get("sentiment", 0)),
                "sectors": str(r.get("sectors", "")),
            })

    # 周报（从 JSON 文件读）
    weekly_dir = DATA_DIR / "news" / "weekly"
    latest_weekly = None
    if weekly_dir.exists():
        weekly_files = sorted(weekly_dir.glob("*.json"), reverse=True)
        if weekly_files:
            latest_weekly = json.loads(weekly_files[0].read_text(encoding="utf-8"))

    return {
        "daily": agg,
        "recent_items": recent_items,
        "weekly": latest_weekly,
    }


def api_run_news() -> dict:
    """运行 news_fetch daily，返回结果摘要。"""
    from tools.news_fetch import run_daily
    try:
        import io, contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            run_daily()
        return {"ok": True, "output": buf.getvalue()}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def api_analytics() -> dict:
    """基金分析数据面板：评级 + 风险指标 + 经理 + 宏观因子。"""
    init_db()
    codes = [str(f["code"]).zfill(6) for f in FUNDS]

    ratings = load_fund_ratings(days=7)
    risk = load_fund_risk_metrics(days=7)
    managers = load_fund_managers(days=7)

    # 按持仓过滤
    if not ratings.empty:
        ratings = ratings[ratings["fund_code"].isin(codes)]
    if not risk.empty:
        risk = risk[risk["fund_code"].isin(codes)]

    def _df_to_records(df):
        if df.empty:
            return []
        for col in df.select_dtypes(include=["float64"]).columns:
            df[col] = df[col].round(2)
        return df.to_dict(orient="records")

    # 中国宏观因子
    macro = {}
    try:
        from tools.macro_factors import fetch_all_macro, pe_cycle_signal
        macro = fetch_all_macro()
        macro["pe_signal"] = pe_cycle_signal(macro.get("pe_pctile_10y", 0.5))
    except Exception as e:
        log.debug("宏观因子获取失败: %s", e)

    return {
        "ratings": _df_to_records(ratings),
        "risk": _df_to_records(risk),
        "managers": _df_to_records(managers),
        "macro": macro,
    }


def api_run_analytics() -> dict:
    """运行 fund_analytics fetch_all，返回结果摘要。"""
    from tools.fund_analytics import fetch_all
    try:
        import io, contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            fetch_all()
        return {"ok": True, "output": buf.getvalue()}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def api_system_status() -> dict:
    """系统状态概览。"""
    init_db()
    db_size = DB_PATH.stat().st_size if DB_PATH.exists() else 0

    # 统计各表记录数
    with get_connection() as conn:
        trade_count = conn.execute("SELECT COUNT(*) FROM trades").fetchone()[0]
        snapshot_count = conn.execute("SELECT COUNT(*) FROM daily_snapshots").fetchone()[0]

    # 最近交易日期
    with get_connection() as conn:
        last_trade = conn.execute("SELECT MAX(trade_date) FROM trades").fetchone()[0]
        last_snapshot = conn.execute("SELECT MAX(snapshot_date) FROM daily_snapshots").fetchone()[0]

    return {
        "db_size_kb": round(db_size / 1024, 1),
        "trade_count": trade_count,
        "snapshot_count": snapshot_count,
        "last_trade_date": last_trade or "",
        "last_snapshot_date": last_snapshot or "",
        "today": date.today().isoformat(),
        "funds_count": len(FUNDS),
    }


def api_run_daily(fund_code: str | None = None) -> dict:
    """运行每日策略（dry-run），返回建议。"""
    import pandas as pd
    from strategies.position_tracker import run_t_strategy, generate_recommendation
    init_db()

    targets = [fund_code] if fund_code else [str(f["code"]) for f in FUNDS]
    results = []
    for code in targets:
        snap = get_latest_snapshot(code)
        if snap:
            nav = float(snap["nav"])
            score = float(snap["execution_score"])
        else:
            trades = load_all_trades()
            ft = trades[trades["fund_code"] == code] if not trades.empty else trades
            nav = float(ft.iloc[-1]["nav"]) if not ft.empty else 1.0
            score = 50.0

        signal = run_t_strategy(
            fund_code=code,
            execution_score=score,
            current_nav=nav,
            dry_run=True,
        )
        rec = generate_recommendation(code)
        results.append({
            "fund_code": code,
            "fund_name": FUND_CODE_TO_NAME.get(code, code),
            "signal": {k: v for k, v in signal.items() if not isinstance(v, (pd.Timestamp, datetime))},
            "recommendation": rec,
        })

    return {"results": results, "date": date.today().isoformat()}


def api_accept_daily(fund_code: str) -> dict:
    """接纳今日操作：执行做T策略（非 dry-run），写入 DB。"""
    import pandas as pd
    from strategies.position_tracker import run_t_strategy
    init_db()

    snap = get_latest_snapshot(fund_code)
    if snap:
        nav = float(snap["nav"])
        score = float(snap["execution_score"])
    else:
        trades = load_all_trades()
        ft = trades[trades["fund_code"] == fund_code] if not trades.empty else trades
        nav = float(ft.iloc[-1]["nav"]) if not ft.empty else 1.0
        score = 50.0

    signal = run_t_strategy(
        fund_code=fund_code,
        execution_score=score,
        current_nav=nav,
        dry_run=False,
    )
    action = signal.get("t_action", "持有")
    return {
        "fund_code": fund_code,
        "action": action,
        "amount": float(signal.get("t_amount", 0)),
        "reason": signal.get("t_reason", ""),
        "accepted": action != "持有",
    }


def api_refresh_nav() -> dict:
    """拉取最新基金净值并更新快照，使收益率实时。"""
    from core.data_fetcher import fetch_fund_nav_from_akshare
    from strategies.snapshot import record_snapshot_from_signal
    init_db()

    updated = []
    for fund in FUNDS:
        code = str(fund["code"])
        try:
            df = fetch_fund_nav_from_akshare(code)
            if df is None or df.empty:
                updated.append({"code": code, "status": "无数据"})
                continue
            latest = df.iloc[-1]
            nav = float(latest["nav"])
            # 更新快照
            with get_connection() as conn:
                conn.execute(
                    "INSERT OR REPLACE INTO daily_snapshots (fund_code, snapshot_date, nav, execution_score) VALUES (?, date('now'), ?, COALESCE((SELECT execution_score FROM daily_snapshots WHERE fund_code=? ORDER BY snapshot_date DESC LIMIT 1), 50))",
                    (code, nav, code),
                )
            updated.append({"code": code, "nav": round(nav, 4), "status": "ok"})
        except Exception as exc:
            updated.append({"code": code, "status": f"失败: {exc}"})

    return {"updated": updated, "time": datetime.now().isoformat()}


# ── HTML 前端 ─────────────────────────────────────────────────────────────────

HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>金融操作台</title>
<style>
  :root { --bg: #0f172a; --card: #1e293b; --border: #334155; --text: #e2e8f0; --muted: #94a3b8; --accent: #38bdf8; --green: #4ade80; --red: #f87171; --yellow: #fbbf24; }
  * { margin: 0; padding: 0; box-sizing: border-box; }
  body { font-family: 'Segoe UI', system-ui, sans-serif; background: var(--bg); color: var(--text); min-height: 100vh; }
  .header { background: var(--card); border-bottom: 1px solid var(--border); padding: 16px 24px; display: flex; justify-content: space-between; align-items: center; }
  .header h1 { font-size: 20px; font-weight: 600; }
  .header .date { color: var(--muted); font-size: 14px; }
  .container { max-width: 1200px; margin: 0 auto; padding: 20px; display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
  .full-width { grid-column: 1 / -1; }
  .card { background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 20px; }
  .card h2 { font-size: 15px; color: var(--muted); margin-bottom: 12px; text-transform: uppercase; letter-spacing: 0.5px; }
  .stat-row { display: flex; gap: 20px; flex-wrap: wrap; }
  .stat { flex: 1; min-width: 120px; }
  .stat .label { font-size: 12px; color: var(--muted); }
  .stat .value { font-size: 24px; font-weight: 700; margin-top: 2px; }
  .stat .value.positive { color: var(--green); }
  .stat .value.negative { color: var(--red); }
  table { width: 100%; border-collapse: collapse; font-size: 13px; }
  th { text-align: left; color: var(--muted); font-weight: 500; padding: 8px 6px; border-bottom: 1px solid var(--border); font-size: 11px; text-transform: uppercase; }
  td { padding: 8px 6px; border-bottom: 1px solid var(--border); }
  tr:hover { background: rgba(56, 189, 248, 0.05); }
  .positive { color: var(--green); }
  .negative { color: var(--red); }
  .btn-group { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 12px; }
  .btn { padding: 8px 16px; border: 1px solid var(--border); border-radius: 8px; background: var(--card); color: var(--text); cursor: pointer; font-size: 13px; transition: all 0.2s; }
  .btn:hover { border-color: var(--accent); color: var(--accent); }
  .btn.primary { background: var(--accent); color: var(--bg); border-color: var(--accent); font-weight: 600; }
  .btn.primary:hover { background: #7dd3fc; }
  .btn:disabled { opacity: 0.5; cursor: not-allowed; }
  .recommendation { background: rgba(56, 189, 248, 0.08); border: 1px solid rgba(56, 189, 248, 0.2); border-radius: 8px; padding: 16px; margin-top: 12px; }
  .recommendation .suggestion { font-size: 16px; font-weight: 600; margin-bottom: 8px; }
  .recommendation .reasons { font-size: 13px; color: var(--muted); }
  .recommendation .reasons li { margin: 4px 0; list-style: none; }
  .recommendation .reasons li::before { content: "• "; color: var(--accent); }
  .spinner { display: inline-block; width: 14px; height: 14px; border: 2px solid var(--border); border-top-color: var(--accent); border-radius: 50%; animation: spin 0.6s linear infinite; margin-right: 6px; vertical-align: middle; }
  @keyframes spin { to { transform: rotate(360deg); } }
  .status-badge { display: inline-block; padding: 2px 8px; border-radius: 4px; font-size: 11px; font-weight: 600; }
  .status-badge.buy { background: rgba(74, 222, 128, 0.15); color: var(--green); }
  .status-badge.sell { background: rgba(248, 113, 113, 0.15); color: var(--red); }
  .status-badge.hold { background: rgba(148, 163, 184, 0.15); color: var(--muted); }
  .empty { color: var(--muted); text-align: center; padding: 30px; font-size: 14px; }
  .tabs { display: flex; gap: 0; margin-bottom: 16px; border-bottom: 1px solid var(--border); }
  .tab { padding: 8px 16px; cursor: pointer; color: var(--muted); font-size: 13px; border-bottom: 2px solid transparent; }
  .tab.active { color: var(--accent); border-bottom-color: var(--accent); }
  .chart-placeholder { height: 200px; display: flex; align-items: center; justify-content: center; color: var(--muted); font-size: 13px; border: 1px dashed var(--border); border-radius: 8px; }
  @media (max-width: 768px) { .container { grid-template-columns: 1fr; } }
</style>
</head>
<body>

<div class="header">
  <h1>金融操作台</h1>
  <div class="date" id="headerDate"></div>
</div>

<div class="container">
  <!-- 持仓总览 -->
  <div class="card full-width">
    <h2>持仓总览</h2>
    <div class="stat-row" id="summaryStats">
      <div class="stat"><div class="label">总市值</div><div class="value" id="totalMV">--</div></div>
      <div class="stat"><div class="label">总成本</div><div class="value" id="totalCost">--</div></div>
      <div class="stat"><div class="label">总盈亏</div><div class="value" id="totalPnl">--</div></div>
      <div class="stat"><div class="label">收益率</div><div class="value" id="totalPnlPct">--</div></div>
    </div>
    <table style="margin-top:16px">
      <thead><tr><th>基金</th><th>代码</th><th>净值</th><th>份额</th><th>成本</th><th>市值</th><th>盈亏</th><th>收益率</th><th>评分</th></tr></thead>
      <tbody id="positionsBody"></tbody>
    </table>
  </div>

  <!-- 每日操作 -->
  <div class="card">
    <h2>每日操作</h2>
    <div class="btn-group">
      <button class="btn primary" onclick="runDaily()">运行每日策略</button>
      <button class="btn" onclick="refreshData()">刷新数据</button>
    </div>
    <div id="dailyResult"></div>
  </div>

  <!-- 投资建议 -->
  <div class="card">
    <h2>投资建议</h2>
    <div class="tabs" id="recTabs"></div>
    <div id="recContent"><div class="empty">点击「运行每日策略」或选择基金查看建议</div></div>
  </div>

  <!-- 最近交易 -->
  <div class="card">
    <h2>最近交易</h2>
    <table>
      <thead><tr><th>日期</th><th>基金</th><th>动作</th><th>金额</th><th>净值</th><th>备注</th></tr></thead>
      <tbody id="tradesBody"></tbody>
    </table>
  </div>

  <!-- 收益走势 -->
  <div class="card">
    <h2>收益走势（近30天）</h2>
    <canvas id="pnlChart" height="200"></canvas>
  </div>

  <!-- 聪明钱信号 -->
  <div class="card full-width">
    <h2>聪明钱信号</h2>
    <div class="stat-row" id="smartMoneyStats">
      <div class="stat"><div class="label">XLY 海外聪明钱</div><div class="value" id="xlySignal" style="font-size:16px">--</div></div>
      <div class="stat"><div class="label">社保国家队</div><div class="value" id="ssfSignal" style="font-size:16px">--</div></div>
    </div>
    <div id="xlyDetail" style="font-size:13px;color:var(--muted);margin-top:8px"></div>
    <div id="ssfDetail" style="font-size:13px;color:var(--muted);margin-top:4px"></div>
    <table style="margin-top:12px">
      <thead><tr><th>基金</th><th>溢价</th><th>防御等级</th><th>说明</th></tr></thead>
      <tbody id="premiumBody"></tbody>
    </table>
  </div>

  <!-- 新闻/研报信号 -->
  <div class="card full-width">
    <h2>新闻/研报信号</h2>
    <div class="stat-row" id="newsStats">
      <div class="stat"><div class="label">今日情绪</div><div class="value" id="newsSentiment">--</div></div>
      <div class="stat"><div class="label">新闻条数</div><div class="value" id="newsCount">--</div></div>
      <div class="stat"><div class="label">多/空信号</div><div class="value" id="newsBullBear">--</div></div>
    </div>
    <div id="newsSectors" style="font-size:13px;color:var(--muted);margin-top:8px"></div>
    <div id="newsStocks" style="font-size:13px;color:var(--muted);margin-top:4px"></div>
    <div id="newsWeekly" style="font-size:13px;margin-top:12px;padding:8px;background:var(--bg);border-radius:6px"></div>
    <div style="margin-top:8px;text-align:right">
      <button onclick="runNewsDaily()" style="padding:4px 12px;font-size:12px;cursor:pointer">拉取今日新闻</button>
    </div>
  </div>

  <!-- 基金分析 -->
  <div class="card full-width">
    <h2>基金分析（评级 / 风险 / 经理）</h2>
    <div class="btn-group" style="margin-bottom:12px">
      <button class="btn primary" onclick="runAnalytics()">拉取分析数据</button>
    </div>
    <div id="analyticsStatus" style="font-size:12px;color:var(--muted);margin-bottom:8px"></div>
    <div id="analyticsMacro"></div>
    <div id="analyticsRatings"></div>
    <div id="analyticsRisk"></div>
    <div id="analyticsManagers"></div>
  </div>

  <!-- 系统状态 -->
  <div class="card full-width">
    <h2>系统状态</h2>
    <div class="stat-row" id="sysStats"></div>
  </div>
</div>

<script>
const API = '';

async function fetchJSON(url) {
  const r = await fetch(API + url);
  if (!r.ok) {
    const body = await r.json().catch(() => ({error: r.statusText}));
    throw new Error(body.error || `HTTP ${r.status}`);
  }
  return r.json();
}

function pnlClass(v) { return v >= 0 ? 'positive' : 'negative'; }
function fmt(v, d=2) { return typeof v === 'number' ? v.toFixed(d) : '--'; }
function fmtPct(v) { return typeof v === 'number' ? (v*100).toFixed(2) + '%' : '--'; }
function fmtMoney(v) { return typeof v === 'number' ? v.toFixed(2) : '--'; }

async function loadPositions() {
  const data = await fetchJSON('/api/positions');
  const s = data.summary;
  document.getElementById('totalMV').textContent = '¥' + fmtMoney(s.total_market_value);
  document.getElementById('totalCost').textContent = '¥' + fmtMoney(s.total_cost);
  const pnlEl = document.getElementById('totalPnl');
  pnlEl.textContent = (s.total_pnl >= 0 ? '+' : '') + '¥' + fmtMoney(s.total_pnl);
  pnlEl.className = 'value ' + pnlClass(s.total_pnl);
  const pctEl = document.getElementById('totalPnlPct');
  pctEl.textContent = fmtPct(s.total_pnl_pct);
  pctEl.className = 'value ' + pnlClass(s.total_pnl_pct);

  const body = document.getElementById('positionsBody');
  body.innerHTML = data.funds.map(f => `<tr>
    <td>${f.name}</td><td>${f.code}</td><td>${fmt(f.nav,4)}</td>
    <td>${fmt(f.total_shares,4)}</td><td>¥${fmtMoney(f.total_cost)}</td>
    <td>¥${fmtMoney(f.market_value)}</td>
    <td class="${pnlClass(f.pnl)}">${f.pnl>=0?'+':''}¥${fmtMoney(f.pnl)}</td>
    <td class="${pnlClass(f.pnl_pct)}">${fmtPct(f.pnl_pct)}</td>
    <td>${fmt(f.last_score,1)}</td>
  </tr>`).join('');
}

async function loadTrades() {
  const data = await fetchJSON('/api/trades?limit=10');
  const body = document.getElementById('tradesBody');
  if (!data.length) { body.innerHTML = '<tr><td colspan="6" class="empty">暂无交易记录</td></tr>'; return; }
  body.innerHTML = data.map(t => `<tr>
    <td>${(t.date||'').slice(0,10)}</td>
    <td>${t.fund_code || ''}</td>
    <td>${t.action||''}</td>
    <td>¥${fmtMoney(t.amount)}</td>
    <td>${fmt(t.nav,4)}</td>
    <td style="color:var(--muted);font-size:11px">${(t.note||'').slice(0,30)}</td>
  </tr>`).join('');
}

async function loadSystem() {
  const data = await fetchJSON('/api/system');
  document.getElementById('sysStats').innerHTML = `
    <div class="stat"><div class="label">数据库</div><div class="value" style="font-size:16px">${data.db_size_kb} KB</div></div>
    <div class="stat"><div class="label">交易记录</div><div class="value" style="font-size:16px">${data.trade_count}</div></div>
    <div class="stat"><div class="label">快照记录</div><div class="value" style="font-size:16px">${data.snapshot_count}</div></div>
    <div class="stat"><div class="label">最后交易</div><div class="value" style="font-size:16px">${data.last_trade_date||'无'}</div></div>
    <div class="stat"><div class="label">最后快照</div><div class="value" style="font-size:16px">${data.last_snapshot_date||'无'}</div></div>
    <div class="stat"><div class="label">监控基金</div><div class="value" style="font-size:16px">${data.funds_count}</div></div>
  `;
  document.getElementById('headerDate').textContent = data.today;
}

async function loadChart() {
  const canvas = document.getElementById('pnlChart');
  const ctx = canvas.getContext('2d');
  const data = await fetchJSON('/api/snapshots?fund_code=012922&days=30');
  if (!data.length) { ctx.fillStyle = '#94a3b8'; ctx.textAlign = 'center'; ctx.fillText('暂无快照数据', canvas.width/2, 100); return; }

  const w = canvas.width = canvas.parentElement.clientWidth - 40;
  const h = canvas.height = 200;
  const values = data.map(d => d.cumulative_return_pct || 0);
  const min = Math.min(...values, 0);
  const max = Math.max(...values, 0.01);
  const range = max - min || 1;
  const pad = 30;

  ctx.clearRect(0, 0, w, h);
  ctx.strokeStyle = '#334155';
  ctx.lineWidth = 1;
  const zeroY = h - pad - ((0 - min) / range) * (h - 2*pad);
  ctx.beginPath(); ctx.moveTo(pad, zeroY); ctx.lineTo(w-pad, zeroY); ctx.stroke();

  ctx.beginPath();
  ctx.strokeStyle = '#38bdf8';
  ctx.lineWidth = 2;
  values.forEach((v, i) => {
    const x = pad + (i / (values.length-1)) * (w - 2*pad);
    const y = h - pad - ((v - min) / range) * (h - 2*pad);
    i === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
  });
  ctx.stroke();

  // fill area
  const lastX = pad + ((values.length-1) / (values.length-1)) * (w - 2*pad);
  ctx.lineTo(lastX, h - pad);
  ctx.lineTo(pad, h - pad);
  ctx.closePath();
  ctx.fillStyle = 'rgba(56,189,248,0.1)';
  ctx.fill();
}

let lastRecResults = null;

function renderRecTabs(results) {
  lastRecResults = results;
  const tabs = document.getElementById('recTabs');
  tabs.innerHTML = results.map((r, i) =>
    `<div class="tab${i===0?' active':''}" onclick="showRec(${i})">${r.fund_code}</div>`
  ).join('');
  showRec(0);
}

function showRec(idx) {
  if (!lastRecResults) return;
  const r = lastRecResults[idx];
  const rec = r.recommendation;
  const sig = r.signal;
  const regime = rec.score_regime || 'normal';
  const regimeLabel = {panic:'恐慌',normal:'震荡',strong_bull:'强牛'}[regime]||regime;
  const amt = rec.suggested_amount || 0;
  const action = sig.t_action || '持有';
  const score = rec.latest_score || 50;
  let actionBox = '';
  if (action === 'T买') {
    const buyAmt = Math.max(sig.t_amount || 10, 10);
    actionBox = `<div style="margin:10px 0;padding:12px;background:rgba(74,222,128,0.1);border:1px solid rgba(74,222,128,0.3);border-radius:8px">
      <div style="font-size:15px;font-weight:700;color:var(--green)">操作：打开支付宝/天天基金 → 搜索 ${r.fund_code} → 买入 ¥${buyAmt}</div>
      <div style="font-size:12px;color:var(--muted);margin-top:4px">评分${fmt(score,0)} < 35 → 低位加仓摊成本</div>
    </div>`;
  } else if (action === 'T卖') {
    const sellAmt = Math.abs(sig.t_amount || 0);
    actionBox = `<div style="margin:10px 0;padding:12px;background:rgba(248,113,113,0.1);border:1px solid rgba(248,113,113,0.3);border-radius:8px">
      <div style="font-size:15px;font-weight:700;color:var(--red)">操作：打开支付宝/天天基金 → 搜索 ${r.fund_code} → 赎回约 ¥${fmt(sellAmt,0)}</div>
      <div style="font-size:12px;color:var(--muted);margin-top:4px">评分${fmt(score,0)} > 65 → 高估减仓30%</div>
    </div>`;
  } else if (action === 'T止盈') {
    const sellAmt = Math.abs(sig.t_amount || 0);
    actionBox = `<div style="margin:10px 0;padding:12px;background:rgba(251,191,36,0.1);border:1px solid rgba(251,191,36,0.3);border-radius:8px">
      <div style="font-size:15px;font-weight:700;color:var(--yellow)">操作：打开支付宝/天天基金 → 搜索 ${r.fund_code} → 赎回约 ¥${fmt(sellAmt,0)}</div>
      <div style="font-size:12px;color:var(--muted);margin-top:4px">浮盈${fmtPct(sig.pnl_pct)}触及止盈线8%，卖一半利润落袋</div>
    </div>`;
  } else if (action === 'T止损') {
    const sellAmt = Math.abs(sig.t_amount || 0);
    actionBox = `<div style="margin:10px 0;padding:12px;background:rgba(248,113,113,0.15);border:1px solid rgba(248,113,113,0.4);border-radius:8px">
      <div style="font-size:15px;font-weight:700;color:var(--red)">操作：打开支付宝/天天基金 → 搜索 ${r.fund_code} → 全部赎回 ¥${fmt(sellAmt,0)}</div>
      <div style="font-size:12px;color:var(--muted);margin-top:4px">浮亏${fmtPct(sig.pnl_pct)}触及止损线-12%，清仓认赔</div>
    </div>`;
  } else {
    actionBox = `<div style="margin:10px 0;padding:10px;background:rgba(148,163,184,0.08);border:1px solid rgba(148,163,184,0.15);border-radius:8px">
      <div style="font-size:14px;color:var(--muted)">评分${fmt(score,0)}在35-65之间 → 今天不动手</div>
    </div>`;
  }
  document.querySelectorAll('#recTabs .tab').forEach((t,i) => t.classList.toggle('active', i===idx));
  document.getElementById('recContent').innerHTML = `
    <div class="recommendation">
      <div class="suggestion">${rec.suggestion}</div>
      <div style="font-size:13px;margin:8px 0;color:var(--muted)">
        评分 ${fmt(score,1)} · 盈亏 ${fmtPct(rec.latest_pnl_pct)} ·
        趋势 ${rec.return_trend||'--'} · 评分${rec.score_trend||'--'} · ${rec.cost_action||'--'}
      </div>
      ${actionBox}
      <ul class="reasons">${(rec.reasons||[]).map(x=>`<li>${x}</li>`).join('')}</ul>
      <div style="margin-top:12px;padding:12px;background:rgba(56,189,248,0.08);border:1px solid rgba(56,189,248,0.2);border-radius:8px">
        <div style="font-size:14px;font-weight:600;color:var(--accent)">定投金额 ¥${amt}（基准¥${rec.base_amount||'--'} × ${regimeLabel}${regime_mult_label(regime)} × 评分${fmt(score,0)}${score_mult_label(score)}）</div>
      </div>
      <div style="margin-top:8px;font-size:12px;color:var(--muted)">
        市值 ¥${fmtMoney(rec.market_value)} / 成本 ¥${fmtMoney(rec.total_cost)} · 置信度 ${fmt(rec.confidence*100,0)}%
      </div>
    </div>`;
}
function regime_mult_label(r) { return {panic:'×2.0',normal:'×1.0',strong_bull:'×0.3'}[r]||'×1.0'; }
function score_mult_label(s) { return s<20?'×2.0':s<35?'×1.5':s<50?'×1.0':s<65?'×0.5':'×0'; }

async function runDaily() {
  const btn = event.target;
  btn.disabled = true;
  btn.innerHTML = '<span class="spinner"></span>运行中...';
  try {
    const data = await fetchJSON('/api/run/daily');
    const div = document.getElementById('dailyResult');
    div.innerHTML = data.results.map(r => {
      const rec = r.recommendation;
      const sig = r.signal;
      const amt = rec.suggested_amount || 0;
      const action = sig.t_action || '持有';
      const score = rec.latest_score || 50;
      // 做T操作指引
      let actionBox = '';
      if (action === 'T买') {
        const buyAmt = Math.max(sig.t_amount || 10, 10);
        actionBox = `<div style="margin:8px 0;padding:12px;background:rgba(74,222,128,0.1);border:1px solid rgba(74,222,128,0.3);border-radius:8px">
          <div style="font-size:15px;font-weight:700;color:var(--green)">操作：打开支付宝/天天基金 → 搜索 ${r.fund_code} → 买入 ¥${buyAmt}</div>
          <div style="font-size:12px;color:var(--muted);margin-top:4px">评分${fmt(score,0)} < 35 → 低位加仓摊成本，当前净值适合买入</div>
        </div>`;
      } else if (action === 'T卖') {
        const sellAmt = Math.abs(sig.t_amount || 0);
        actionBox = `<div style="margin:8px 0;padding:12px;background:rgba(248,113,113,0.1);border:1px solid rgba(248,113,113,0.3);border-radius:8px">
          <div style="font-size:15px;font-weight:700;color:var(--red)">操作：打开支付宝/天天基金 → 搜索 ${r.fund_code} → 赎回约 ¥${fmt(sellAmt,0)}</div>
          <div style="font-size:12px;color:var(--muted);margin-top:4px">评分${fmt(score,0)} > 65 → 高估减仓锁利，卖出持仓的30%</div>
        </div>`;
      } else if (action === 'T止盈') {
        const sellAmt = Math.abs(sig.t_amount || 0);
        actionBox = `<div style="margin:8px 0;padding:12px;background:rgba(251,191,36,0.1);border:1px solid rgba(251,191,36,0.3);border-radius:8px">
          <div style="font-size:15px;font-weight:700;color:var(--yellow)">操作：打开支付宝/天天基金 → 搜索 ${r.fund_code} → 赎回约 ¥${fmt(sellAmt,0)}</div>
          <div style="font-size:12px;color:var(--muted);margin-top:4px">浮盈${fmtPct(sig.pnl_pct)}触及止盈线8%，卖出一半利润落袋</div>
        </div>`;
      } else if (action === 'T止损') {
        const sellAmt = Math.abs(sig.t_amount || 0);
        actionBox = `<div style="margin:8px 0;padding:12px;background:rgba(248,113,113,0.15);border:1px solid rgba(248,113,113,0.4);border-radius:8px">
          <div style="font-size:15px;font-weight:700;color:var(--red)">操作：打开支付宝/天天基金 → 搜索 ${r.fund_code} → 全部赎回 ¥${fmt(sellAmt,0)}</div>
          <div style="font-size:12px;color:var(--muted);margin-top:4px">浮亏${fmtPct(sig.pnl_pct)}触及止损线-12%，清仓认赔</div>
        </div>`;
      } else {
        actionBox = `<div style="margin:8px 0;padding:10px;background:rgba(148,163,184,0.08);border:1px solid rgba(148,163,184,0.15);border-radius:8px">
          <div style="font-size:14px;color:var(--muted)">评分${fmt(score,0)}在35-65之间，信号混杂 → 今天不动手</div>
        </div>`;
      }
      const acceptBtn = action !== '持有' ? `
        <div style="margin-top:8px;display:flex;gap:8px">
          <button class="btn primary" onclick="acceptAction('${r.fund_code}', this)">接纳（写入DB）</button>
          <button class="btn" onclick="this.closest('.recommendation').querySelector('.btn-group-result').textContent='已跳过';this.disabled=true;this.previousElementSibling.disabled=true">跳过</button>
          <span class="btn-group-result" style="line-height:36px;font-size:13px;color:var(--muted)"></span>
        </div>` : '';
      return `
      <div class="recommendation">
        <div class="suggestion">${r.fund_name}（${r.fund_code}）: ${rec.suggestion}</div>
        <div style="font-size:13px;margin:4px 0">评分: ${fmt(score,1)} | 盈亏: ${fmtPct(rec.latest_pnl_pct)} | 定投: ¥${amt}</div>
        ${actionBox}
        ${acceptBtn}
        <ul class="reasons">${(rec.reasons||[]).map(x=>`<li>${x}</li>`).join('')}</ul>
      </div>`;
    }).join('');
    // 投资建议卡片 — tabs
    renderRecTabs(data.results);
  } catch(e) {
    document.getElementById('dailyResult').innerHTML = `<div class="recommendation" style="border-color:var(--red)"><div class="suggestion">运行失败: ${e.message}</div></div>`;
  }
  btn.disabled = false;
  btn.innerHTML = '运行每日策略';
  loadPositions();
  loadTrades();
}

async function refreshData() {
  const btn = event.target;
  btn.disabled = true;
  btn.innerHTML = '<span class="spinner"></span>刷新中...';
  try {
    await fetchJSON('/api/refresh-nav');
  } catch(e) { /* 忽略刷新失败 */ }
  await Promise.all([loadPositions(), loadTrades(), loadSystem(), loadChart(), loadSmartMoney(), loadNews(), loadAnalytics()]);
  btn.disabled = false;
  btn.textContent = '刷新数据';
}

// 启动时先刷新净值再加载数据
fetchJSON('/api/refresh-nav').catch(()=>{}).then(() => {
  loadPositions();
  loadTrades();
  loadSystem();
  loadChart();
  loadSmartMoney();
  loadAnalytics();
});
window.addEventListener('resize', loadChart);

async function loadSmartMoney() {
  try {
    const data = await fetchJSON('/api/smart-money');
    // XLY
    const xly = data.xly;
    const xlyColors = {bullish:'var(--green)', mild_bullish:'var(--green)', panic_outflow:'var(--red)', neutral:'var(--muted)'};
    const xlyLabels = {bullish:'强势涌入', mild_bullish:'温和流入', panic_outflow:'恐慌出逃', neutral:'平稳'};
    document.getElementById('xlySignal').textContent = xlyLabels[xly.signal] || xly.signal;
    document.getElementById('xlySignal').style.color = xlyColors[xly.signal] || 'var(--muted)';
    document.getElementById('xlyDetail').textContent = xly.detail + (xly.volume_surge ? ' (量比' + xly.volume_surge + 'x, 5日' + (xly.price_change_5d*100).toFixed(1) + '%)' : '');
    // SSF
    const ssf = data.ssf;
    document.getElementById('ssfSignal').textContent = ssf.count > 0 ? '重仓前50:' + ssf.count + '只' : '无数据';
    document.getElementById('ssfSignal').style.color = ssf.count > 0 ? 'var(--accent)' : 'var(--muted)';
    document.getElementById('ssfDetail').textContent = ssf.detail + (ssf.stocks.length ? ' — ' + ssf.stocks.slice(0,5).join(', ') : '');
    // Premiums
    const levelIcons = {safe:'✓', caution:'⚠', danger:'⛔', evacuate:'🚨'};
    const levelColors = {safe:'var(--green)', caution:'var(--yellow)', danger:'var(--red)', evacuate:'var(--red)'};
    document.getElementById('premiumBody').innerHTML = data.premiums.map(p => `<tr>
      <td>${p.name}(${p.code})</td>
      <td>${p.premium !== null ? p.premium.toFixed(2) + '%' : '--'}</td>
      <td style="color:${levelColors[p.level]||'var(--muted)'}">${levelIcons[p.level]||''} ${p.level}</td>
      <td style="color:var(--muted);font-size:12px">${p.detail}</td>
    </tr>`).join('');
  } catch(e) {
    document.getElementById('xlyDetail').textContent = '加载失败: ' + e.message;
  }
}

async function loadNews() {
  try {
    const data = await fetchJSON('/api/news');
    const d = data.daily;
    if (d && d.item_count > 0) {
      const sentEl = document.getElementById('newsSentiment');
      sentEl.textContent = (d.total_sentiment >= 0 ? '+' : '') + d.total_sentiment;
      sentEl.className = 'value ' + (d.total_sentiment >= 0 ? 'positive' : 'negative');
      document.getElementById('newsCount').textContent = d.item_count + '条';
      const bb = document.getElementById('newsBullBear');
      bb.innerHTML = '<span style="color:var(--green)">多' + d.bullish_total + '</span> / <span style="color:var(--red)">空' + d.bearish_total + '</span>';
      const sectors = Object.entries(d.top_sectors || {}).filter(([k,v]) => v !== 0);
      document.getElementById('newsSectors').textContent = sectors.length ? '板块: ' + sectors.map(([k,v]) => k + '(' + (v>0?'+':'') + v + ')').join(', ') : '无明确板块信号';
      const stocks = Object.entries(d.top_stocks || {}).slice(0, 5);
      let stockText = stocks.length ? '热股: ' + stocks.map(([k,v]) => k + '(' + v + ')').join(', ') : '';
      // 研报信息
      const rr = d.report_ratings || {};
      const rc = d.report_count || 0;
      if (rc > 0) {
        const rrText = Object.entries(rr).map(([k,v]) => k + v).join(' ');
        stockText += '<br><b>研报' + rc + '份:</b> ' + rrText;
        const rs = Object.entries(d.report_stocks || {}).slice(0, 5);
        if (rs.length) stockText += ' | 覆盖: ' + rs.map(([k,v]) => k + '(' + v + ')').join(', ');
      }
      document.getElementById('newsStocks').innerHTML = stockText;
    } else {
      document.getElementById('newsSentiment').textContent = '无数据';
      document.getElementById('newsCount').textContent = '--';
    }
    // 最新新闻条目
    const items = data.recent_items || [];
    if (items.length) {
      const listHtml = items.map(it => {
        const c = it.sentiment > 0 ? 'var(--green)' : it.sentiment < 0 ? 'var(--red)' : 'var(--muted)';
        return '<div style="font-size:12px;padding:2px 0;color:' + c + '">[' + it.source + '] ' + it.title + '</div>';
      }).join('');
      document.getElementById('newsStocks').innerHTML += '<div style="margin-top:8px;max-height:120px;overflow:auto">' + listHtml + '</div>';
    }
    // 周报
    const w = data.weekly;
    if (w && w.summary) {
      document.getElementById('newsWeekly').innerHTML = '<b>' + w.week_id + '</b>: ' + w.summary.replace(/\n/g, '<br>');
    } else {
      document.getElementById('newsWeekly').textContent = '暂无周报数据';
    }
  } catch(e) {
    document.getElementById('newsSentiment').textContent = '加载失败';
  }
}

async function runNewsDaily() {
  const btn = event.target;
  btn.disabled = true;
  btn.textContent = '拉取中...';
  try {
    const r = await fetch('/api/news/run');
    const data = await r.json();
    btn.textContent = '完成';
    loadNews();
  } catch(e) {
    btn.textContent = '失败: ' + e.message;
  }
  setTimeout(() => { btn.disabled = false; btn.textContent = '拉取今日新闻'; }, 3000);
}

async function loadAnalytics() {
  try {
    const data = await fetchJSON('/api/analytics');
    // 评级
    const rDiv = document.getElementById('analyticsRatings');
    if (data.ratings.length) {
      rDiv.innerHTML = '<h3 style="font-size:13px;color:var(--accent);margin-bottom:8px">评级</h3>' +
        '<table><thead><tr><th>基金</th><th>经理</th><th>招商</th><th>上海</th><th>济安</th><th>晨星</th><th>均值</th><th>5星家数</th></tr></thead><tbody>' +
        data.ratings.map(r => `<tr>
          <td>${r.fund_name||''}(${r.fund_code})</td>
          <td style="font-size:12px">${r.manager||''}</td>
          <td>${r.rating_zs||'-'}</td><td>${r.rating_sh||'-'}</td>
          <td>${r.rating_ja||'-'}</td><td>${r.rating_ms||'-'}</td>
          <td style="color:var(--accent)">${r.avg_rating||'-'}</td>
          <td>${r.star5_count||'-'}</td>
        </tr>`).join('') +
        '</tbody></table>';
    } else {
      rDiv.innerHTML = '<div style="color:var(--muted);font-size:13px">暂无评级数据</div>';
    }
    // 风险
    const kDiv = document.getElementById('analyticsRisk');
    if (data.risk.length) {
      kDiv.innerHTML = '<h3 style="font-size:13px;color:var(--accent);margin:12px 0 8px">风险指标</h3>' +
        '<table><thead><tr><th>基金</th><th>夏普1Y</th><th>回撤1Y</th><th>波动1Y</th><th>收益1M</th><th>收益1Y</th><th>收益YTD</th><th>排名1Y</th></tr></thead><tbody>' +
        data.risk.map(r => `<tr>
          <td>${r.fund_code}</td>
          <td>${r.sharpe_1y||'-'}</td>
          <td class="negative">${r.max_drawdown_1y?r.max_drawdown_1y+'%':'-'}</td>
          <td>${r.volatility_1y?r.volatility_1y+'%':'-'}</td>
          <td class="${(r.return_1m||0)>=0?'positive':'negative'}">${r.return_1m?r.return_1m+'%':'-'}</td>
          <td class="${(r.return_1y||0)>=0?'positive':'negative'}">${r.return_1y?r.return_1y+'%':'-'}</td>
          <td class="${(r.return_ytd||0)>=0?'positive':'negative'}">${r.return_ytd?r.return_ytd+'%':'-'}</td>
          <td>${r.rank_1y?r.rank_1y+'/165':'-'}</td>
        </tr>`).join('') +
        '</tbody></table>';
    } else {
      kDiv.innerHTML = '<div style="color:var(--muted);font-size:13px;margin-top:8px">暂无风险数据</div>';
    }
    // 经理
    const mDiv = document.getElementById('analyticsManagers');
    if (data.managers.length) {
      mDiv.innerHTML = '<h3 style="font-size:13px;color:var(--accent);margin:12px 0 8px">基金经理</h3>' +
        '<table><thead><tr><th>经理</th><th>公司</th><th>从业天数</th><th>规模(亿)</th><th>最佳回报</th></tr></thead><tbody>' +
        data.managers.map(m => `<tr>
          <td>${m.manager_name}</td>
          <td style="font-size:12px">${m.company||''}</td>
          <td>${m.tenure_days||'-'}</td>
          <td>${m.total_aum||'-'}</td>
          <td class="positive">${m.best_return?m.best_return+'%':'-'}</td>
        </tr>`).join('') +
        '</tbody></table>';
    } else {
      mDiv.innerHTML = '<div style="color:var(--muted);font-size:13px;margin-top:8px">暂无经理数据</div>';
    }
    // 宏观因子
    const mDiv = document.getElementById('analyticsMacro');
    const m = data.macro || {};
    const pe = m.china_pe || {};
    const pmi = m.china_pmi || {};
    const cpi = m.china_cpi || {};
    const ppi = m.china_ppi || {};
    const m2 = m.china_m2 || {};
    const shrz = m.china_shrz || {};
    if (pe.middle_pe_ttm || pmi.manufacturing_pmi) {
      const pctile = m.pe_pctile_10y || 0.5;
      const signal = m.pe_signal || '--';
      const creditSignal = m.credit_signal || '--';
      const signalColors = {'低估':'var(--green)','偏低':'var(--green)','中性':'var(--muted)','偏高':'var(--yellow)','高估':'var(--red)'};
      const creditColors = {'宽信用':'var(--green)','偏宽':'var(--green)','中性':'var(--muted)','偏紧':'var(--yellow)','紧信用':'var(--red)'};
      mDiv.innerHTML = '<h3 style="font-size:13px;color:var(--accent);margin-bottom:8px">中国宏观</h3>' +
        '<div class="stat-row">' +
        `<div class="stat"><div class="label">A股PE(TTM)</div><div class="value" style="font-size:16px">${pe.middle_pe_ttm||'--'}</div></div>` +
        `<div class="stat"><div class="label">10年分位</div><div class="value" style="font-size:16px;color:${signalColors[signal]||'var(--muted)'}">${(pctile*100).toFixed(0)}% ${signal}</div></div>` +
        `<div class="stat"><div class="label">制造业PMI</div><div class="value" style="font-size:16px">${pmi.manufacturing_pmi||'--'}</div></div>` +
        `<div class="stat"><div class="label">CPI同比</div><div class="value" style="font-size:16px">${cpi.cpi_yoy?cpi.cpi_yoy+'%':'--'}</div></div>` +
        '</div>' +
        '<div class="stat-row">' +
        `<div class="stat"><div class="label">PPI同比</div><div class="value" style="font-size:16px">${ppi.ppi_yoy!=null?ppi.ppi_yoy+'%':'--'}</div></div>` +
        `<div class="stat"><div class="label">M2同比</div><div class="value" style="font-size:16px">${m2.m2_yoy?m2.m2_yoy+'%':'--'}</div></div>` +
        `<div class="stat"><div class="label">社融增量</div><div class="value" style="font-size:16px">${shrz.shrz_total?(shrz.shrz_total/10000).toFixed(1)+'万亿':'--'}</div></div>` +
        `<div class="stat"><div class="label">信用周期</div><div class="value" style="font-size:16px;color:${creditColors[creditSignal]||'var(--muted)'}">${creditSignal}</div></div>` +
        '</div>';
    }

    document.getElementById('analyticsStatus').textContent =
      `评级${data.ratings.length}条 · 风险${data.risk.length}条 · 经理${data.managers.length}条`;
  } catch(e) {
    document.getElementById('analyticsStatus').textContent = '加载失败: ' + e.message;
  }
}

async function runAnalytics() {
  const btn = event.target;
  btn.disabled = true;
  btn.innerHTML = '<span class="spinner"></span>拉取中...';
  try {
    const r = await fetchJSON('/api/analytics/run');
    if (r.ok) {
      document.getElementById('analyticsStatus').textContent = '拉取完成';
      loadAnalytics();
    } else {
      document.getElementById('analyticsStatus').textContent = '失败: ' + r.error;
    }
  } catch(e) {
    document.getElementById('analyticsStatus').textContent = '失败: ' + e.message;
  }
  btn.disabled = false;
  btn.textContent = '拉取分析数据';
}

async function acceptAction(fundCode, btn) {
  btn.disabled = true;
  btn.innerHTML = '<span class="spinner"></span>写入中...';
  try {
    const data = await fetchJSON('/api/accept?fund_code=' + fundCode);
    const span = btn.parentElement.querySelector('.btn-group-result');
    if (data.accepted) {
      span.style.color = 'var(--green)';
      span.textContent = '已接纳：' + data.action + ' ¥' + Math.abs(data.amount).toFixed(0);
    } else {
      span.style.color = 'var(--muted)';
      span.textContent = '已接纳：' + data.action;
    }
    btn.textContent = '已接纳';
    btn.nextElementSibling.disabled = true;
    loadPositions();
    loadTrades();
  } catch(e) {
    btn.innerHTML = '接纳失败';
    btn.style.borderColor = 'var(--red)';
    btn.disabled = false;
  }
}
</script>
</body>
</html>"""


# ── HTTP 服务器 ───────────────────────────────────────────────────────────────

class DashboardHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        params = parse_qs(parsed.query)

        try:
            if path == "/" or path == "/index.html":
                self._respond_html(HTML)
            elif path == "/api/positions":
                self._respond_json(api_positions())
            elif path == "/api/snapshots":
                code = params.get("fund_code", ["012922"])[0]
                days = int(params.get("days", ["30"])[0])
                self._respond_json(api_snapshots(code, days))
            elif path == "/api/recommendation":
                code = params.get("fund_code", ["012922"])[0]
                self._respond_json(api_recommendation(code))
            elif path == "/api/trades":
                code = params.get("fund_code", [None])[0]
                limit = int(params.get("limit", ["20"])[0])
                self._respond_json(api_trades(code, limit))
            elif path == "/api/market":
                self._respond_json(api_market_summary())
            elif path == "/api/smart-money":
                self._respond_json(api_smart_money())
            elif path == "/api/news":
                self._respond_json(api_news())
            elif path == "/api/news/run":
                self._respond_json(api_run_news())
            elif path == "/api/analytics":
                self._respond_json(api_analytics())
            elif path == "/api/analytics/run":
                self._respond_json(api_run_analytics())
            elif path == "/api/system":
                self._respond_json(api_system_status())
            elif path == "/api/run/daily":
                code = params.get("fund_code", [None])[0]
                self._respond_json(api_run_daily(code))
            elif path == "/api/accept":
                code = params.get("fund_code", [None])[0]
                if not code:
                    self._respond_json({"error": "missing fund_code"}, 400)
                else:
                    self._respond_json(api_accept_daily(code))
            elif path == "/api/refresh-nav":
                self._respond_json(api_refresh_nav())
            else:
                self._respond_json({"error": "not found"}, 404)
        except Exception as e:
            self._respond_json({"error": f"{type(e).__name__}: {e}"}, 500)

    def _respond_json(self, data: dict | list, status: int = 200):
        body = json.dumps(data, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", len(body))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _respond_html(self, html: str):
        body = html.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", len(body))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        pass  # 静默日志


def main():
    init_db()
    from core.db import migrate_csv_to_db
    migrate_csv_to_db()

    server = HTTPServer(("127.0.0.1", PORT), DashboardHandler)
    print(f"金融操作台已启动: http://localhost:{PORT}")
    print("按 Ctrl+C 停止")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")
        server.server_close()


if __name__ == "__main__":
    main()
