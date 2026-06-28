"""SQLite 持仓账本：交易记录存储、查询、CSV 迁移。"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pandas as pd

from core.config import DATA_DIR

DB_PATH = DATA_DIR / "positions.db"
POSITIONS_DIR = DATA_DIR / "positions"

TRADES_DDL = """
CREATE TABLE IF NOT EXISTS trades (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    fund_code   TEXT    NOT NULL,
    trade_date  TEXT    NOT NULL,
    action      TEXT    NOT NULL,
    amount      REAL    NOT NULL,
    nav         REAL    NOT NULL,
    shares      REAL    NOT NULL,
    fee         REAL    DEFAULT 0,
    fee_rate    REAL    DEFAULT 0,
    note        TEXT    DEFAULT '',
    created_at  TEXT    DEFAULT (datetime('now')),
    UNIQUE(fund_code, trade_date, action, amount)
)
"""

INDEX_DDL = """
CREATE INDEX IF NOT EXISTS idx_trades_fund_date ON trades(fund_code, trade_date)
"""

SNAPSHOTS_DDL = """
CREATE TABLE IF NOT EXISTS daily_snapshots (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    fund_code       TEXT    NOT NULL,
    snapshot_date   TEXT    NOT NULL,
    nav             REAL    NOT NULL,
    total_shares    REAL    DEFAULT 0,
    total_cost      REAL    DEFAULT 0,
    market_value    REAL    DEFAULT 0,
    daily_pnl       REAL    DEFAULT 0,
    daily_return_pct REAL   DEFAULT 0,
    cumulative_pnl  REAL    DEFAULT 0,
    cumulative_return_pct REAL DEFAULT 0,
    strategy        TEXT    DEFAULT '',
    execution_score REAL    DEFAULT 50,
    t_action        TEXT    DEFAULT '持有',
    UNIQUE(fund_code, snapshot_date)
)
"""

SNAPSHOTS_INDEX_DDL = """
CREATE INDEX IF NOT EXISTS idx_snapshots_fund_date ON daily_snapshots(fund_code, snapshot_date)
"""

FACTORS_DDL = """
CREATE TABLE IF NOT EXISTS daily_factors (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    fund_code       TEXT    NOT NULL,
    snapshot_date   TEXT    NOT NULL,
    score_regime    TEXT    DEFAULT 'normal',
    fund_nav_score          REAL DEFAULT 50,
    price_position_score    REAL DEFAULT 50,
    trend_score             REAL DEFAULT 50,
    kline_score             REAL DEFAULT 50,
    flow_score              REAL DEFAULT 50,
    risk_appetite_score     REAL DEFAULT 50,
    vix_risk_score          REAL DEFAULT 50,
    credit_spread_score     REAL DEFAULT 50,
    valuation_rate_score    REAL DEFAULT 50,
    real_rate_score         REAL DEFAULT 50,
    currency_score          REAL DEFAULT 50,
    growth_relative_score   REAL DEFAULT 50,
    market_width_score      REAL DEFAULT 50,
    fund_premium_score      REAL DEFAULT 50,
    ssf_sentiment_score     REAL DEFAULT 50,
    qdii_purity_score       REAL DEFAULT 50,
    resonance_score         REAL DEFAULT 0,
    xly_overlap_count       INTEGER DEFAULT 0,
    ssf_overlap_count       INTEGER DEFAULT 0,
    usdcny          REAL,
    vix_close       REAL,
    hy_credit_spread REAL,
    sp500_close     REAL,
    dxy_close       REAL,
    us10y_real_yield REAL,
    UNIQUE(fund_code, snapshot_date)
)
"""

FACTORS_INDEX_DDL = """
CREATE INDEX IF NOT EXISTS idx_factors_fund_date ON daily_factors(fund_code, snapshot_date)
"""

NEWS_ITEMS_DDL = """
CREATE TABLE IF NOT EXISTS news_items (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    news_date       TEXT    NOT NULL,
    source          TEXT    NOT NULL,
    tag             TEXT    DEFAULT '',
    title           TEXT    NOT NULL,
    url             TEXT    DEFAULT '',
    sentiment       INTEGER DEFAULT 0,
    bullish_count   INTEGER DEFAULT 0,
    bearish_count   INTEGER DEFAULT 0,
    sectors         TEXT    DEFAULT '',
    stock_codes     TEXT    DEFAULT '',
    importance      INTEGER DEFAULT 0,
    rating          TEXT    DEFAULT '',
    broker          TEXT    DEFAULT '',
    sentiment_score REAL    DEFAULT 0,
    eps             REAL    DEFAULT 0,
    pe              REAL    DEFAULT 0,
    created_at      TEXT    DEFAULT (datetime('now')),
    UNIQUE(news_date, source, title)
)
"""

NEWS_INDEX_DDL = """
CREATE INDEX IF NOT EXISTS idx_news_date ON news_items(news_date)
CREATE INDEX IF NOT EXISTS idx_news_source ON news_items(source)
CREATE INDEX IF NOT EXISTS idx_news_sentiment ON news_items(sentiment)
"""

REPORT_SIGNALS_DDL = """
CREATE TABLE IF NOT EXISTS report_signals (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    stock_code      TEXT    NOT NULL,
    run_date        TEXT    NOT NULL,
    pool            TEXT    DEFAULT '',
    report_count    INTEGER DEFAULT 0,
    cover_brokers   INTEGER DEFAULT 0,
    recent_30d      INTEGER DEFAULT 0,
    avg_signal      REAL    DEFAULT 0,
    avg_rating      REAL    DEFAULT 0,
    consensus       REAL    DEFAULT 0,
    eps_latest      REAL    DEFAULT 0,
    eps_revision    REAL    DEFAULT 0,
    pe_latest       REAL    DEFAULT 0,
    top_rating      TEXT    DEFAULT '',
    top_broker      TEXT    DEFAULT '',
    created_at      TEXT    DEFAULT (datetime('now')),
    UNIQUE(stock_code, run_date)
)
"""

REPORT_SIGNALS_INDEX_DDL = """
CREATE INDEX IF NOT EXISTS idx_rs_code ON report_signals(stock_code)
CREATE INDEX IF NOT EXISTS idx_rs_date ON report_signals(run_date)
"""

FUND_RATINGS_DDL = """
CREATE TABLE IF NOT EXISTS fund_ratings (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    fund_code       TEXT    NOT NULL,
    run_date        TEXT    NOT NULL,
    fund_name       TEXT    DEFAULT '',
    manager         TEXT    DEFAULT '',
    company         TEXT    DEFAULT '',
    rating_zs       INTEGER DEFAULT 0,
    rating_sh       INTEGER DEFAULT 0,
    rating_ja       INTEGER DEFAULT 0,
    rating_ms       REAL    DEFAULT 0,
    star5_count     INTEGER DEFAULT 0,
    avg_rating      REAL    DEFAULT 0,
    created_at      TEXT    DEFAULT (datetime('now')),
    UNIQUE(fund_code, run_date)
)
"""

FUND_RISK_DDL = """
CREATE TABLE IF NOT EXISTS fund_risk_metrics (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    fund_code       TEXT    NOT NULL,
    run_date        TEXT    NOT NULL,
    sharpe_1y       REAL    DEFAULT 0,
    sharpe_3y       REAL    DEFAULT 0,
    max_drawdown_1y REAL    DEFAULT 0,
    max_drawdown_3y REAL    DEFAULT 0,
    volatility_1y   REAL    DEFAULT 0,
    volatility_3y   REAL    DEFAULT 0,
    risk_reward_peer_1y INTEGER DEFAULT 50,
    risk_reward_peer_3y INTEGER DEFAULT 50,
    rank_1m         INTEGER DEFAULT 0,
    rank_1y         INTEGER DEFAULT 0,
    return_1m       REAL    DEFAULT 0,
    return_3m       REAL    DEFAULT 0,
    return_6m       REAL    DEFAULT 0,
    return_1y       REAL    DEFAULT 0,
    return_ytd      REAL    DEFAULT 0,
    created_at      TEXT    DEFAULT (datetime('now')),
    UNIQUE(fund_code, run_date)
)
"""

FUND_MANAGERS_DDL = """
CREATE TABLE IF NOT EXISTS fund_managers (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    manager_name    TEXT    NOT NULL,
    run_date        TEXT    NOT NULL,
    company         TEXT    DEFAULT '',
    fund_codes      TEXT    DEFAULT '',
    fund_names      TEXT    DEFAULT '',
    tenure_days     INTEGER DEFAULT 0,
    total_aum       REAL    DEFAULT 0,
    best_return     REAL    DEFAULT 0,
    created_at      TEXT    DEFAULT (datetime('now')),
    UNIQUE(manager_name, run_date)
)
"""


def get_connection() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH))
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db() -> None:
    with get_connection() as conn:
        conn.execute(TRADES_DDL)
        conn.execute(INDEX_DDL)
        conn.execute(SNAPSHOTS_DDL)
        conn.execute(SNAPSHOTS_INDEX_DDL)
        conn.execute(FACTORS_DDL)
        conn.execute(FACTORS_INDEX_DDL)
        conn.execute(NEWS_ITEMS_DDL)
        for ddl in NEWS_INDEX_DDL.strip().split("\n"):
            ddl = ddl.strip()
            if ddl:
                conn.execute(ddl)
        conn.execute(REPORT_SIGNALS_DDL)
        for ddl in REPORT_SIGNALS_INDEX_DDL.strip().split("\n"):
            ddl = ddl.strip()
            if ddl:
                conn.execute(ddl)
        conn.execute(FUND_RATINGS_DDL)
        conn.execute(FUND_RISK_DDL)
        conn.execute(FUND_MANAGERS_DDL)
        # 迁移：新增列（已存在则忽略）
        for alter in (
            "ALTER TABLE daily_factors ADD COLUMN ssf_sentiment_score REAL DEFAULT 50",
            "ALTER TABLE daily_factors ADD COLUMN qdii_purity_score REAL DEFAULT 50",
            "ALTER TABLE daily_factors ADD COLUMN resonance_score REAL DEFAULT 0",
            "ALTER TABLE daily_factors ADD COLUMN xly_overlap_count INTEGER DEFAULT 0",
            "ALTER TABLE daily_factors ADD COLUMN ssf_overlap_count INTEGER DEFAULT 0",
            "ALTER TABLE news_items ADD COLUMN sentiment_score REAL DEFAULT 0",
            "ALTER TABLE news_items ADD COLUMN eps REAL DEFAULT 0",
            "ALTER TABLE news_items ADD COLUMN pe REAL DEFAULT 0",
        ):
            try:
                conn.execute(alter)
            except sqlite3.OperationalError:
                pass


def insert_trade(
    fund_code: str,
    trade_date: str,
    action: str,
    amount: float,
    nav: float,
    shares: float,
    fee: float = 0.0,
    fee_rate: float = 0.0,
    note: str = "",
) -> bool:
    """插入交易记录。返回 True 表示成功，False 表示重复跳过。"""
    with get_connection() as conn:
        try:
            conn.execute(
                "INSERT INTO trades (fund_code, trade_date, action, amount, nav, shares, fee, fee_rate, note) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (fund_code, str(trade_date), action,
                 round(float(amount), 2), round(float(nav), 6), round(float(shares), 4),
                 round(float(fee), 4), round(float(fee_rate), 6), str(note)),
            )
            return True
        except sqlite3.IntegrityError:
            return False


def load_trades(fund_code: str) -> pd.DataFrame:
    """读取指定基金全部交易记录，替代原 load_ledger()。"""
    if not DB_PATH.exists():
        return pd.DataFrame(columns=["date", "action", "amount", "nav", "shares", "fee", "fee_rate", "note"])
    with get_connection() as conn:
        df = pd.read_sql_query(
            "SELECT trade_date AS date, action, amount, nav, shares, fee, fee_rate, note "
            "FROM trades WHERE fund_code = ? ORDER BY trade_date",
            conn,
            params=(fund_code,),
        )
    if df.empty:
        return df
    df["date"] = pd.to_datetime(df["date"])
    for col in ("amount", "nav", "shares", "fee", "fee_rate"):
        df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0.0)
    return df


def load_all_trades() -> pd.DataFrame:
    """读取全部基金交易记录。"""
    if not DB_PATH.exists():
        return pd.DataFrame()
    with get_connection() as conn:
        df = pd.read_sql_query(
            "SELECT fund_code, trade_date AS date, action, amount, nav, shares, fee, fee_rate, note "
            "FROM trades ORDER BY fund_code, trade_date",
            conn,
        )
    if df.empty:
        return df
    df["date"] = pd.to_datetime(df["date"])
    for col in ("amount", "nav", "shares", "fee", "fee_rate"):
        df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0.0)
    return df


def export_ledger_to_csv(fund_code: str) -> Path:
    """导出指定基金账本到 CSV（兼容旧格式）。"""
    df = load_trades(fund_code)
    path = POSITIONS_DIR / f"{fund_code}_ledger.csv"
    df.to_csv(path, index=False, encoding="utf-8-sig")
    return path


def migrate_csv_to_db() -> int:
    """一次性迁移 data/positions/*_ledger.csv 到 SQLite。返回迁移条数。"""
    if not POSITIONS_DIR.exists():
        return 0
    total = 0
    for csv_path in POSITIONS_DIR.glob("*_ledger.csv"):
        fund_code = csv_path.stem.replace("_ledger", "")
        df = pd.read_csv(csv_path)
        if df.empty:
            continue
        for _, row in df.iterrows():
            trade_date = str(row.get("date", ""))[:10]
            action = str(row.get("action", ""))
            amount = float(row.get("amount", 0))
            nav = float(row.get("nav", 0))
            shares = float(row.get("shares", 0))
            fee = float(row.get("fee", 0))
            fee_rate = float(row.get("fee_rate", 0))
            note = str(row.get("note", ""))
            if insert_trade(fund_code, trade_date, action, amount, nav, shares, fee, fee_rate, note):
                total += 1
    return total


# ── 每日快照 ──────────────────────────────────────────────────────────────────

def record_daily_snapshot(
    fund_code: str,
    snapshot_date: str,
    nav: float,
    total_shares: float,
    total_cost: float,
    market_value: float,
    daily_pnl: float = 0.0,
    daily_return_pct: float = 0.0,
    cumulative_pnl: float = 0.0,
    cumulative_return_pct: float = 0.0,
    strategy: str = "",
    execution_score: float = 50.0,
    t_action: str = "持有",
) -> bool:
    """记录每日持仓快照。同日同基金更新而非插入。"""
    with get_connection() as conn:
        conn.execute(
            "INSERT INTO daily_snapshots "
            "(fund_code, snapshot_date, nav, total_shares, total_cost, market_value, "
            "daily_pnl, daily_return_pct, cumulative_pnl, cumulative_return_pct, "
            "strategy, execution_score, t_action) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(fund_code, snapshot_date) DO UPDATE SET "
            "nav=excluded.nav, total_shares=excluded.total_shares, total_cost=excluded.total_cost, "
            "market_value=excluded.market_value, daily_pnl=excluded.daily_pnl, "
            "daily_return_pct=excluded.daily_return_pct, cumulative_pnl=excluded.cumulative_pnl, "
            "cumulative_return_pct=excluded.cumulative_return_pct, strategy=excluded.strategy, "
            "execution_score=excluded.execution_score, t_action=excluded.t_action",
            (fund_code, str(snapshot_date), round(float(nav), 6),
             round(float(total_shares), 4), round(float(total_cost), 2),
             round(float(market_value), 2), round(float(daily_pnl), 2),
             round(float(daily_return_pct), 6), round(float(cumulative_pnl), 2),
             round(float(cumulative_return_pct), 6), str(strategy),
             round(float(execution_score), 1), str(t_action)),
        )
    return True


def load_daily_snapshots(fund_code: str, days: int = 30) -> pd.DataFrame:
    """读取指定基金最近 N 天快照。"""
    if not DB_PATH.exists():
        return pd.DataFrame()
    with get_connection() as conn:
        df = pd.read_sql_query(
            "SELECT * FROM daily_snapshots WHERE fund_code = ? "
            "ORDER BY snapshot_date DESC LIMIT ?",
            conn,
            params=(fund_code, days),
        )
    if df.empty:
        return df
    df["snapshot_date"] = pd.to_datetime(df["snapshot_date"])
    return df.sort_values("snapshot_date").reset_index(drop=True)


def load_all_snapshots(days: int = 30) -> pd.DataFrame:
    """读取全部基金最近 N 天快照。"""
    if not DB_PATH.exists():
        return pd.DataFrame()
    with get_connection() as conn:
        df = pd.read_sql_query(
            "SELECT * FROM daily_snapshots ORDER BY snapshot_date DESC LIMIT ?",
            conn,
            params=(days * 10,),  # 多取一些，后面按基金分
        )
    if df.empty:
        return df
    df["snapshot_date"] = pd.to_datetime(df["snapshot_date"])
    return df.sort_values(["fund_code", "snapshot_date"]).reset_index(drop=True)


def get_latest_snapshot(fund_code: str) -> dict | None:
    """获取指定基金最新一条快照。"""
    if not DB_PATH.exists():
        return None
    with get_connection() as conn:
        cursor = conn.execute(
            "SELECT * FROM daily_snapshots WHERE fund_code = ? ORDER BY snapshot_date DESC LIMIT 1",
            (fund_code,),
        )
        row = cursor.fetchone()
        if row is None:
            return None
        cols = [d[0] for d in cursor.description]
    return dict(zip(cols, row))


# ── 每日因子 ──────────────────────────────────────────────────────────────────

def record_daily_factors(
    fund_code: str,
    snapshot_date: str,
    score_regime: str = "normal",
    fund_nav_score: float = 50.0,
    price_position_score: float = 50.0,
    trend_score: float = 50.0,
    kline_score: float = 50.0,
    flow_score: float = 50.0,
    risk_appetite_score: float = 50.0,
    vix_risk_score: float = 50.0,
    credit_spread_score: float = 50.0,
    valuation_rate_score: float = 50.0,
    real_rate_score: float = 50.0,
    currency_score: float = 50.0,
    growth_relative_score: float = 50.0,
    market_width_score: float = 50.0,
    fund_premium_score: float = 50.0,
    ssf_sentiment_score: float = 50.0,
    qdii_purity_score: float = 50.0,
    resonance_score: float = 0.0,
    xly_overlap_count: int = 0,
    ssf_overlap_count: int = 0,
    usdcny: float | None = None,
    vix_close: float | None = None,
    hy_credit_spread: float | None = None,
    sp500_close: float | None = None,
    dxy_close: float | None = None,
    us10y_real_yield: float | None = None,
) -> bool:
    """记录每日因子评分和关键市场指标。同日同基金更新。"""
    _f = lambda v: round(float(v), 2) if v is not None and pd.notna(v) else None
    _i = lambda v: int(v) if v is not None and pd.notna(v) else 0
    with get_connection() as conn:
        conn.execute(
            "INSERT INTO daily_factors "
            "(fund_code, snapshot_date, score_regime, "
            "fund_nav_score, price_position_score, trend_score, kline_score, "
            "flow_score, risk_appetite_score, vix_risk_score, credit_spread_score, "
            "valuation_rate_score, real_rate_score, currency_score, growth_relative_score, "
            "market_width_score, fund_premium_score, ssf_sentiment_score, qdii_purity_score, "
            "resonance_score, xly_overlap_count, ssf_overlap_count, "
            "usdcny, vix_close, hy_credit_spread, sp500_close, dxy_close, us10y_real_yield) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(fund_code, snapshot_date) DO UPDATE SET "
            "score_regime=excluded.score_regime, "
            "fund_nav_score=excluded.fund_nav_score, price_position_score=excluded.price_position_score, "
            "trend_score=excluded.trend_score, kline_score=excluded.kline_score, "
            "flow_score=excluded.flow_score, risk_appetite_score=excluded.risk_appetite_score, "
            "vix_risk_score=excluded.vix_risk_score, credit_spread_score=excluded.credit_spread_score, "
            "valuation_rate_score=excluded.valuation_rate_score, real_rate_score=excluded.real_rate_score, "
            "currency_score=excluded.currency_score, growth_relative_score=excluded.growth_relative_score, "
            "market_width_score=excluded.market_width_score, fund_premium_score=excluded.fund_premium_score, "
            "ssf_sentiment_score=excluded.ssf_sentiment_score, "
            "qdii_purity_score=excluded.qdii_purity_score, "
            "resonance_score=excluded.resonance_score, "
            "xly_overlap_count=excluded.xly_overlap_count, "
            "ssf_overlap_count=excluded.ssf_overlap_count, "
            "usdcny=excluded.usdcny, vix_close=excluded.vix_close, "
            "hy_credit_spread=excluded.hy_credit_spread, sp500_close=excluded.sp500_close, "
            "dxy_close=excluded.dxy_close, us10y_real_yield=excluded.us10y_real_yield",
            (
                fund_code, str(snapshot_date), str(score_regime),
                _f(fund_nav_score), _f(price_position_score), _f(trend_score), _f(kline_score),
                _f(flow_score), _f(risk_appetite_score), _f(vix_risk_score), _f(credit_spread_score),
                _f(valuation_rate_score), _f(real_rate_score), _f(currency_score), _f(growth_relative_score),
                _f(market_width_score), _f(fund_premium_score), _f(ssf_sentiment_score), _f(qdii_purity_score),
                _f(resonance_score), _i(xly_overlap_count), _i(ssf_overlap_count),
                _f(usdcny), _f(vix_close), _f(hy_credit_spread),
                _f(sp500_close), _f(dxy_close), _f(us10y_real_yield),
            ),
        )
    return True


def load_daily_factors(fund_code: str, days: int = 30) -> pd.DataFrame:
    """读取指定基金最近 N 天因子数据。"""
    if not DB_PATH.exists():
        return pd.DataFrame()
    with get_connection() as conn:
        df = pd.read_sql_query(
            "SELECT * FROM daily_factors WHERE fund_code = ? "
            "ORDER BY snapshot_date DESC LIMIT ?",
            conn,
            params=(fund_code, days),
        )
    if df.empty:
        return df
    df["snapshot_date"] = pd.to_datetime(df["snapshot_date"])
    return df.sort_values("snapshot_date").reset_index(drop=True)


# ── 新闻/研报 ────────────────────────────────────────────────────────────────

def insert_news_item(
    news_date: str,
    source: str,
    title: str,
    tag: str = "",
    url: str = "",
    sentiment: int = 0,
    bullish_count: int = 0,
    bearish_count: int = 0,
    sectors: str = "",
    stock_codes: str = "",
    importance: int = 0,
    rating: str = "",
    broker: str = "",
    sentiment_score: float = 0.0,
    eps: float = 0.0,
    pe: float = 0.0,
) -> bool:
    """插入新闻条目。重复则跳过。"""
    with get_connection() as conn:
        try:
            conn.execute(
                "INSERT INTO news_items "
                "(news_date, source, tag, title, url, sentiment, bullish_count, bearish_count, "
                "sectors, stock_codes, importance, rating, broker, sentiment_score, eps, pe) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (str(news_date), str(source), str(tag), str(title[:200]), str(url),
                 int(sentiment), int(bullish_count), int(bearish_count),
                 str(sectors), str(stock_codes), int(importance), str(rating), str(broker),
                 float(sentiment_score), float(eps), float(pe)),
            )
            return True
        except sqlite3.IntegrityError:
            return False


def insert_news_batch(items: list[dict]) -> int:
    """批量插入新闻条目。同日数据先删后插，保证不重复。"""
    if not items:
        return 0
    news_date = items[0].get("news_date", "")
    if not news_date:
        return 0
    # 删除当天旧数据
    with get_connection() as conn:
        conn.execute("DELETE FROM news_items WHERE news_date = ?", (str(news_date),))
    # 全量插入
    count = 0
    for it in items:
        # stock_codes: 合并列表和单个 stock_code
        codes = list(it.get("stock_codes", []))
        sc = it.get("stock_code", "")
        if sc and sc not in codes:
            codes.append(sc)
        if insert_news_item(
            news_date=it.get("news_date", ""),
            source=it.get("source", ""),
            title=it.get("title", ""),
            tag=it.get("tag", ""),
            url=it.get("url", ""),
            sentiment=it.get("sentiment", 0),
            bullish_count=it.get("bullish_count", 0),
            bearish_count=it.get("bearish_count", 0),
            sectors=",".join(it.get("sectors", [])),
            stock_codes=",".join(codes),
            importance=it.get("importance", 0),
            rating=it.get("rating", ""),
            broker=it.get("broker", ""),
            sentiment_score=it.get("sentiment_score", 0.0),
            eps=it.get("eps", 0.0),
            pe=it.get("pe", 0.0),
        ):
            count += 1
    return count


def load_news_by_date(news_date: str) -> pd.DataFrame:
    """读取指定日期全部新闻。"""
    if not DB_PATH.exists():
        return pd.DataFrame()
    with get_connection() as conn:
        return pd.read_sql_query(
            "SELECT * FROM news_items WHERE news_date = ? ORDER BY id",
            conn,
            params=(news_date,),
        )


def load_news_latest(days: int = 7) -> pd.DataFrame:
    """读取最近 N 天新闻。"""
    if not DB_PATH.exists():
        return pd.DataFrame()
    with get_connection() as conn:
        return pd.read_sql_query(
            "SELECT * FROM news_items ORDER BY news_date DESC, id DESC LIMIT ?",
            conn,
            params=(days * 500,),
        )


def load_news_aggregate(news_date: str) -> dict:
    """聚合指定日期的新闻信号。"""
    if not DB_PATH.exists():
        return {}
    with get_connection() as conn:
        row = conn.execute(
            "SELECT COUNT(*) as cnt, "
            "SUM(sentiment) as total_sentiment, "
            "SUM(bullish_count) as bullish, "
            "SUM(bearish_count) as bearish "
            "FROM news_items WHERE news_date = ?",
            (news_date,),
        ).fetchone()
        if not row or row[0] == 0:
            return {}
        # 板块统计
        sector_rows = conn.execute(
            "SELECT sectors, SUM(sentiment) as s FROM news_items "
            "WHERE news_date = ? AND sectors != '' GROUP BY sectors ORDER BY s DESC",
            (news_date,),
        ).fetchall()
        sector_scores: dict[str, int] = {}
        for sr in sector_rows:
            for sector in sr[0].split(","):
                sector = sector.strip()
                if sector:
                    sector_scores[sector] = sector_scores.get(sector, 0) + int(sr[1])
        # 热股统计
        stock_rows = conn.execute(
            "SELECT stock_codes, COUNT(*) as c FROM news_items "
            "WHERE news_date = ? AND stock_codes != '' GROUP BY stock_codes ORDER BY c DESC LIMIT 10",
            (news_date,),
        ).fetchall()
        stock_counts: dict[str, int] = {}
        for sr in stock_rows:
            for code in sr[0].split(","):
                code = code.strip()
                if code:
                    stock_counts[code] = stock_counts.get(code, 0) + int(sr[1])
        # 研报评级统计
        report_rows = conn.execute(
            "SELECT rating, COUNT(*) as c FROM news_items "
            "WHERE news_date = ? AND source = '个股研报' AND rating != '' GROUP BY rating",
            (news_date,),
        ).fetchall()
        report_ratings: dict[str, int] = {r[0]: r[1] for r in report_rows}
        report_count = sum(report_ratings.values())
        # 研报覆盖个股
        report_stock_rows = conn.execute(
            "SELECT stock_codes, COUNT(*) as c FROM news_items "
            "WHERE news_date = ? AND source = '个股研报' AND stock_codes != '' "
            "GROUP BY stock_codes ORDER BY c DESC LIMIT 10",
            (news_date,),
        ).fetchall()
        report_stocks: dict[str, int] = {r[0]: r[1] for r in report_stock_rows}
        # 研报情绪加分
        bull_reports = sum(v for k, v in report_ratings.items() if any(r in k for r in ("买入", "增持", "推荐")))
        bear_reports = sum(v for k, v in report_ratings.items() if any(r in k for r in ("减持", "卖出", "回避")))

        return {
            "date": news_date,
            "item_count": row[0],
            "total_sentiment": int(row[1] or 0),
            "bullish_total": int(row[2] or 0) + bull_reports,
            "bearish_total": int(row[3] or 0) + bear_reports,
            "top_sectors": dict(sorted(sector_scores.items(), key=lambda x: -x[1])[:5]),
            "top_stocks": dict(sorted(stock_counts.items(), key=lambda x: -x[1])[:10]),
            "report_ratings": report_ratings,
            "report_count": report_count,
            "report_stocks": report_stocks,
        }


# ── 研报信号快照 ──────────────────────────────────────────────────────────────

def insert_report_signal(
    stock_code: str,
    run_date: str,
    pool: str = "",
    report_count: int = 0,
    cover_brokers: int = 0,
    recent_30d: int = 0,
    avg_signal: float = 0.0,
    avg_rating: float = 0.0,
    consensus: float = 0.0,
    eps_latest: float = 0.0,
    eps_revision: float = 0.0,
    pe_latest: float = 0.0,
    top_rating: str = "",
    top_broker: str = "",
) -> bool:
    """插入研报信号快照。同日同股更新。"""
    with get_connection() as conn:
        conn.execute(
            "INSERT INTO report_signals "
            "(stock_code, run_date, pool, report_count, cover_brokers, recent_30d, "
            "avg_signal, avg_rating, consensus, eps_latest, eps_revision, pe_latest, "
            "top_rating, top_broker) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(stock_code, run_date) DO UPDATE SET "
            "pool=excluded.pool, report_count=excluded.report_count, "
            "cover_brokers=excluded.cover_brokers, recent_30d=excluded.recent_30d, "
            "avg_signal=excluded.avg_signal, avg_rating=excluded.avg_rating, "
            "consensus=excluded.consensus, eps_latest=excluded.eps_latest, "
            "eps_revision=excluded.eps_revision, pe_latest=excluded.pe_latest, "
            "top_rating=excluded.top_rating, top_broker=excluded.top_broker",
            (str(stock_code), str(run_date), str(pool),
             int(report_count), int(cover_brokers), int(recent_30d),
             round(float(avg_signal), 4), round(float(avg_rating), 4),
             round(float(consensus), 4), round(float(eps_latest), 2),
             round(float(eps_revision), 2), round(float(pe_latest), 2),
             str(top_rating), str(top_broker)),
        )
    return True


def insert_report_signals_batch(signals: list[dict], run_date: str, pool: str = "") -> int:
    """批量插入研报信号。"""
    count = 0
    for s in signals:
        insert_report_signal(
            stock_code=s["code"],
            run_date=run_date,
            pool=pool,
            report_count=s.get("report_count", 0),
            cover_brokers=s.get("cover_brokers", 0),
            recent_30d=s.get("recent_30d", 0),
            avg_signal=s.get("avg_signal", 0),
            avg_rating=s.get("avg_rating", 0),
            consensus=s.get("consensus", 0),
            eps_latest=s.get("eps_latest", 0),
            eps_revision=s.get("eps_revision_pct", 0),
            pe_latest=s.get("pe_latest", 0),
            top_rating=s.get("top_rating", ""),
            top_broker=s.get("top_broker", ""),
        )
        count += 1
    return count


def load_signal_changes(stock_code: str, limit: int = 5) -> list[dict]:
    """读取单只股票最近N次信号快照（按日期倒序）。"""
    if not DB_PATH.exists():
        return []
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM report_signals WHERE stock_code = ? "
            "ORDER BY run_date DESC LIMIT ?",
            (stock_code, limit),
        ).fetchall()
        cols = [d[0] for d in conn.execute(
            "SELECT * FROM report_signals LIMIT 1"
        ).description] if rows else []
    return [dict(zip(cols, r)) for r in rows]


def load_signal_diff(pool: str, run_date: str) -> list[dict]:
    """对比本次run与上次run的信号变化。返回有变化的股票。"""
    if not DB_PATH.exists():
        return []
    with get_connection() as conn:
        # 找上次run日期
        prev = conn.execute(
            "SELECT DISTINCT run_date FROM report_signals "
            "WHERE pool = ? AND run_date < ? ORDER BY run_date DESC LIMIT 1",
            (pool, run_date),
        ).fetchone()
        if not prev:
            return []
        prev_date = prev[0]
        # 对比
        rows = conn.execute(
            "SELECT curr.stock_code, "
            "curr.avg_signal as curr_signal, prev.avg_signal as prev_signal, "
            "curr.consensus as curr_consensus, prev.consensus as prev_consensus, "
            "curr.eps_latest as curr_eps, prev.eps_latest as prev_eps, "
            "curr.eps_revision as curr_rev, prev.eps_revision as prev_rev, "
            "curr.top_rating as curr_rating, prev.top_rating as prev_rating "
            "FROM report_signals curr "
            "JOIN report_signals prev ON curr.stock_code = prev.stock_code "
            "WHERE curr.run_date = ? AND prev.run_date = ? AND curr.pool = ? "
            "ORDER BY (curr.avg_signal - prev.avg_signal) DESC",
            (run_date, prev_date, pool),
        ).fetchall()
    cols = ["stock_code", "curr_signal", "prev_signal",
            "curr_consensus", "prev_consensus",
            "curr_eps", "prev_eps", "curr_rev", "prev_rev",
            "curr_rating", "prev_rating"]
    results = []
    for r in rows:
        d = dict(zip(cols, r))
        d["signal_delta"] = round(d["curr_signal"] - d["prev_signal"], 4)
        d["consensus_delta"] = round(d["curr_consensus"] - d["prev_consensus"], 4)
        d["eps_delta"] = round(d["curr_eps"] - d["prev_eps"], 2) if d["curr_eps"] and d["prev_eps"] else 0
        results.append(d)
    return sorted(results, key=lambda x: x["signal_delta"], reverse=True)


# ── 基金评级 ────────────────────────────────────────────────────────────────

def insert_fund_rating(
    fund_code: str,
    run_date: str,
    fund_name: str = "",
    manager: str = "",
    company: str = "",
    rating_zs: int = 0,
    rating_sh: int = 0,
    rating_ja: int = 0,
    rating_ms: float = 0.0,
    star5_count: int = 0,
    avg_rating: float = 0.0,
) -> bool:
    with get_connection() as conn:
        conn.execute(
            "INSERT INTO fund_ratings "
            "(fund_code, run_date, fund_name, manager, company, "
            "rating_zs, rating_sh, rating_ja, rating_ms, star5_count, avg_rating) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(fund_code, run_date) DO UPDATE SET "
            "fund_name=excluded.fund_name, manager=excluded.manager, company=excluded.company, "
            "rating_zs=excluded.rating_zs, rating_sh=excluded.rating_sh, "
            "rating_ja=excluded.rating_ja, rating_ms=excluded.rating_ms, "
            "star5_count=excluded.star5_count, avg_rating=excluded.avg_rating",
            (str(fund_code), str(run_date), str(fund_name), str(manager), str(company),
             int(rating_zs), int(rating_sh), int(rating_ja), float(rating_ms),
             int(star5_count), round(float(avg_rating), 2)),
        )
    return True


def insert_fund_ratings_batch(items: list[dict], run_date: str) -> int:
    count = 0
    for it in items:
        insert_fund_rating(
            fund_code=it["fund_code"],
            run_date=run_date,
            fund_name=it.get("fund_name", ""),
            manager=it.get("manager", ""),
            company=it.get("company", ""),
            rating_zs=it.get("rating_zs", 0),
            rating_sh=it.get("rating_sh", 0),
            rating_ja=it.get("rating_ja", 0),
            rating_ms=it.get("rating_ms", 0),
            star5_count=it.get("star5_count", 0),
            avg_rating=it.get("avg_rating", 0),
        )
        count += 1
    return count


def load_fund_ratings(fund_code: str = "", days: int = 30) -> pd.DataFrame:
    if not DB_PATH.exists():
        return pd.DataFrame()
    with get_connection() as conn:
        if fund_code:
            return pd.read_sql_query(
                "SELECT * FROM fund_ratings WHERE fund_code = ? ORDER BY run_date DESC LIMIT ?",
                conn, params=(fund_code, days),
            )
        return pd.read_sql_query(
            "SELECT * FROM fund_ratings ORDER BY run_date DESC LIMIT ?",
            conn, params=(days * 20,),
        )


# ── 基金风险指标 ────────────────────────────────────────────────────────────

def insert_fund_risk_metrics(
    fund_code: str,
    run_date: str,
    sharpe_1y: float = 0.0,
    sharpe_3y: float = 0.0,
    max_drawdown_1y: float = 0.0,
    max_drawdown_3y: float = 0.0,
    volatility_1y: float = 0.0,
    volatility_3y: float = 0.0,
    risk_reward_peer_1y: int = 50,
    risk_reward_peer_3y: int = 50,
    rank_1m: int = 0,
    rank_1y: int = 0,
    return_1m: float = 0.0,
    return_3m: float = 0.0,
    return_6m: float = 0.0,
    return_1y: float = 0.0,
    return_ytd: float = 0.0,
) -> bool:
    with get_connection() as conn:
        conn.execute(
            "INSERT INTO fund_risk_metrics "
            "(fund_code, run_date, sharpe_1y, sharpe_3y, max_drawdown_1y, max_drawdown_3y, "
            "volatility_1y, volatility_3y, risk_reward_peer_1y, risk_reward_peer_3y, "
            "rank_1m, rank_1y, return_1m, return_3m, return_6m, return_1y, return_ytd) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(fund_code, run_date) DO UPDATE SET "
            "sharpe_1y=excluded.sharpe_1y, sharpe_3y=excluded.sharpe_3y, "
            "max_drawdown_1y=excluded.max_drawdown_1y, max_drawdown_3y=excluded.max_drawdown_3y, "
            "volatility_1y=excluded.volatility_1y, volatility_3y=excluded.volatility_3y, "
            "risk_reward_peer_1y=excluded.risk_reward_peer_1y, "
            "risk_reward_peer_3y=excluded.risk_reward_peer_3y, "
            "rank_1m=excluded.rank_1m, rank_1y=excluded.rank_1y, "
            "return_1m=excluded.return_1m, return_3m=excluded.return_3m, "
            "return_6m=excluded.return_6m, return_1y=excluded.return_1y, return_ytd=excluded.return_ytd",
            (str(fund_code), str(run_date),
             round(float(sharpe_1y), 4), round(float(sharpe_3y), 4),
             round(float(max_drawdown_1y), 4), round(float(max_drawdown_3y), 4),
             round(float(volatility_1y), 4), round(float(volatility_3y), 4),
             int(risk_reward_peer_1y), int(risk_reward_peer_3y),
             int(rank_1m), int(rank_1y),
             round(float(return_1m), 4), round(float(return_3m), 4),
             round(float(return_6m), 4), round(float(return_1y), 4),
             round(float(return_ytd), 4)),
        )
    return True


def load_fund_risk_metrics(fund_code: str = "", days: int = 30) -> pd.DataFrame:
    if not DB_PATH.exists():
        return pd.DataFrame()
    with get_connection() as conn:
        if fund_code:
            return pd.read_sql_query(
                "SELECT * FROM fund_risk_metrics WHERE fund_code = ? ORDER BY run_date DESC LIMIT ?",
                conn, params=(fund_code, days),
            )
        return pd.read_sql_query(
            "SELECT * FROM fund_risk_metrics ORDER BY run_date DESC LIMIT ?",
            conn, params=(days * 20,),
        )


# ── 基金经理 ────────────────────────────────────────────────────────────────

def insert_fund_manager(
    manager_name: str,
    run_date: str,
    company: str = "",
    fund_codes: str = "",
    fund_names: str = "",
    tenure_days: int = 0,
    total_aum: float = 0.0,
    best_return: float = 0.0,
) -> bool:
    with get_connection() as conn:
        conn.execute(
            "INSERT INTO fund_managers "
            "(manager_name, run_date, company, fund_codes, fund_names, "
            "tenure_days, total_aum, best_return) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(manager_name, run_date) DO UPDATE SET "
            "company=excluded.company, fund_codes=excluded.fund_codes, "
            "fund_names=excluded.fund_names, tenure_days=excluded.tenure_days, "
            "total_aum=excluded.total_aum, best_return=excluded.best_return",
            (str(manager_name), str(run_date), str(company),
             str(fund_codes), str(fund_names),
             int(tenure_days), round(float(total_aum), 2), round(float(best_return), 2)),
        )
    return True


def insert_fund_managers_batch(items: list[dict], run_date: str) -> int:
    count = 0
    for it in items:
        insert_fund_manager(
            manager_name=it["manager_name"],
            run_date=run_date,
            company=it.get("company", ""),
            fund_codes=it.get("fund_codes", ""),
            fund_names=it.get("fund_names", ""),
            tenure_days=it.get("tenure_days", 0),
            total_aum=it.get("total_aum", 0),
            best_return=it.get("best_return", 0),
        )
        count += 1
    return count


def load_fund_managers(manager_name: str = "", days: int = 30) -> pd.DataFrame:
    if not DB_PATH.exists():
        return pd.DataFrame()
    with get_connection() as conn:
        if manager_name:
            return pd.read_sql_query(
                "SELECT * FROM fund_managers WHERE manager_name = ? ORDER BY run_date DESC LIMIT ?",
                conn, params=(manager_name, days),
            )
        return pd.read_sql_query(
            "SELECT * FROM fund_managers ORDER BY run_date DESC LIMIT ?",
            conn, params=(days * 100,),
        )
