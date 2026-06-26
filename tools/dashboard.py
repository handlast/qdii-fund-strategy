"""零依赖 Web 仪表盘：持仓概览、每日研报、基金/美元操作。

启动: python tools/dashboard.py
访问: http://localhost:8899
"""

from __future__ import annotations

import json
import subprocess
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
        except Exception:
            continue

    return {
        "indicators": indicators,
        "data_dir": str(DATA_DIR),
        "results_dir": str(RESULTS_DIR),
        "db_path": str(DB_PATH),
    }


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
  const regime = rec.score_regime || 'normal';
  const regimeLabel = {panic:'恐慌',normal:'震荡',strong_bull:'强牛'}[regime]||regime;
  const amt = rec.suggested_amount || 0;
  document.querySelectorAll('#recTabs .tab').forEach((t,i) => t.classList.toggle('active', i===idx));
  document.getElementById('recContent').innerHTML = `
    <div class="recommendation">
      <div class="suggestion">${rec.suggestion}</div>
      <div style="font-size:13px;margin:8px 0;color:var(--muted)">
        评分 ${fmt(rec.latest_score,1)} · 盈亏 ${fmtPct(rec.latest_pnl_pct)} ·
        趋势 ${rec.return_trend||'--'} · 评分${rec.score_trend||'--'} · ${rec.cost_action||'--'}
      </div>
      <ul class="reasons">${(rec.reasons||[]).map(x=>`<li>${x}</li>`).join('')}</ul>
      <div style="margin-top:12px;padding:12px;background:rgba(74,222,128,0.08);border:1px solid rgba(74,222,128,0.2);border-radius:8px">
        <div style="font-size:14px;font-weight:600;color:var(--green)">建议今日定投 ¥${amt}</div>
        <div style="font-size:12px;color:var(--muted);margin-top:4px">
          基准 ¥${rec.base_amount||'--'} × 市场${regimeLabel}(${regime_mult_label(regime)}) × 评分${fmt(rec.latest_score,0)}(${score_mult_label(rec.latest_score)})
        </div>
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
    // 每日操作卡片
    const div = document.getElementById('dailyResult');
    div.innerHTML = data.results.map(r => {
      const rec = r.recommendation;
      const amt = rec.suggested_amount || 0;
      return `
      <div class="recommendation">
        <div class="suggestion">${r.fund_name}（${r.fund_code}）: ${rec.suggestion}</div>
        <div style="font-size:13px;margin:4px 0">评分: ${fmt(rec.latest_score,1)} | 盈亏: ${fmtPct(rec.latest_pnl_pct)} | 建议动作: ${r.signal.t_action||'持有'}</div>
        <div style="font-size:14px;font-weight:600;color:var(--green);margin:6px 0">建议今日定投 ¥${amt}</div>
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

function refreshData() {
  loadPositions();
  loadTrades();
  loadSystem();
  loadChart();
}

loadPositions();
loadTrades();
loadSystem();
loadChart();
window.addEventListener('resize', loadChart);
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
            elif path == "/api/system":
                self._respond_json(api_system_status())
            elif path == "/api/run/daily":
                code = params.get("fund_code", [None])[0]
                self._respond_json(api_run_daily(code))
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
