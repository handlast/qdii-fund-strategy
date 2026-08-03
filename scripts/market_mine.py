"""行情因子挖掘：从K线数据提取市场级因子。

计算：
1. 指数动量（5d/20d收益率）
2. 指数波动率（20日标准差）
3. 成交量变化（当日/7日均量）
4. 最大回撤（20日）
5. 市场宽度（涨跌家数、涨停数）

数据源：data/market/stock/*.json, data/market/index/*.json
输出：data/factor/daily/market/*.json

用法:
    python scripts/market_mine.py
"""

from __future__ import annotations

import json
import logging
import math
import sys
import argparse
from datetime import date, datetime, timedelta
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.config import DATA_DIR
from core.schemas import MarketFactor

sys.stdout.reconfigure(encoding="utf-8")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
log = logging.getLogger(__name__)

# ── 路径 ──────────────────────────────────────────────────────────────────

MARKET_STOCK_DIR = DATA_DIR / "market" / "stock"
MARKET_INDEX_DIR = DATA_DIR / "market" / "index"
MARKET_FACTOR_DIR = DATA_DIR / "factor" / "daily" / "market"


def load_index_klines(symbol: str = "sh000300") -> dict[str, dict[str, float]]:
    """加载指数K线，返回 {date: {close, volume}}。"""
    f = MARKET_INDEX_DIR / f"{symbol}.json"
    if not f.exists():
        return {}
    data = json.loads(f.read_text("utf-8"))
    result: dict[str, dict[str, float]] = {}
    for k in data.get("klines", []):
        result[k["date"]] = {"close": k["close"], "volume": k["volume"]}
    return result


def load_stock_daily() -> dict[str, list[dict[str, object]]]:
    """加载所有股票K线，返回 {date: [kline_items]}。"""
    by_date: dict[str, list[dict[str, object]]] = {}
    for f in MARKET_STOCK_DIR.glob("*.json"):
        data = json.loads(f.read_text("utf-8"))
        code = str(data.get("code") or f.stem)
        for k in data.get("klines", []):
            dt = k["date"]
            item = dict(k)
            item["_code"] = code
            by_date.setdefault(dt, []).append(item)
    return by_date


def _returns(prices: list[float]) -> list[float]:
    """计算收益率序列。"""
    return [(prices[i] - prices[i - 1]) / prices[i - 1]
            for i in range(1, len(prices)) if prices[i - 1] != 0]


def _std(vals: list[float]) -> float:
    """标准差。"""
    if len(vals) < 2:
        return 0.0
    mean = sum(vals) / len(vals)
    var = sum((v - mean) ** 2 for v in vals) / (len(vals) - 1)
    return math.sqrt(var)


def _max_drawdown(prices: list[float]) -> float:
    """最大回撤。"""
    if len(prices) < 2:
        return 0.0
    peak = prices[0]
    max_dd = 0.0
    for p in prices:
        if p > peak:
            peak = p
        dd = (peak - p) / peak if peak > 0 else 0.0
        if dd > max_dd:
            max_dd = dd
    return round(max_dd, 6)


def build_market_factors() -> dict[str, MarketFactor]:
    """构建市场行情因子。"""
    index_data = load_index_klines("sh000300")
    stock_data = load_stock_daily()

    all_dates = sorted(set(index_data.keys()) | set(stock_data.keys()))
    if not all_dates:
        return {}

    # 预计算每只股票的20日均线和14日RSI
    stock_ma20: dict[str, dict[str, float]] = {}  # {code: {date: ma20}}
    stock_rsi: dict[str, dict[str, float]] = {}    # {code: {date: rsi}}
    for f in (DATA_DIR / "market" / "stock").glob("*.json"):
        data = json.loads(f.read_text("utf-8"))
        code = data["code"]
        klines = data.get("klines", [])
        closes = [k["close"] for k in klines]
        dates_list = [k["date"] for k in klines]

        # 20日均线
        ma20: dict[str, float] = {}
        for j in range(19, len(closes)):
            ma20[dates_list[j]] = sum(closes[j - 19:j + 1]) / 20
        stock_ma20[code] = ma20

        # 14日RSI
        rsi14: dict[str, float] = {}
        if len(closes) >= 15:
            gains: list[float] = []
            losses: list[float] = []
            for j in range(1, len(closes)):
                diff = closes[j] - closes[j - 1]
                gains.append(max(diff, 0))
                losses.append(max(-diff, 0))

            # 初始14日均值
            avg_gain = sum(gains[:14]) / 14
            avg_loss = sum(losses[:14]) / 14
            if avg_loss > 0:
                rsi14[dates_list[14]] = round(100 - 100 / (1 + avg_gain / avg_loss), 2)
            else:
                rsi14[dates_list[14]] = 100.0

            # Wilder平滑
            for j in range(14, len(gains)):
                avg_gain = (avg_gain * 13 + gains[j]) / 14
                avg_loss = (avg_loss * 13 + losses[j]) / 14
                if avg_loss > 0:
                    rsi14[dates_list[j + 1]] = round(100 - 100 / (1 + avg_gain / avg_loss), 2)
                else:
                    rsi14[dates_list[j + 1]] = 100.0
        stock_rsi[code] = rsi14

    result: dict[str, MarketFactor] = {}

    for i, dt in enumerate(all_dates):
        # ── 指数级因子 ──
        idx_window_5 = all_dates[max(0, i - 4):i + 1]
        idx_window_20 = all_dates[max(0, i - 19):i + 1]
        idx_window_7 = all_dates[max(0, i - 6):i + 1]

        idx_prices_5 = [index_data[d]["close"] for d in idx_window_5 if d in index_data]
        idx_mom_5 = round((idx_prices_5[-1] / idx_prices_5[0] - 1), 6) if len(idx_prices_5) >= 2 else 0.0

        idx_prices_20 = [index_data[d]["close"] for d in idx_window_20 if d in index_data]
        idx_mom_20 = round((idx_prices_20[-1] / idx_prices_20[0] - 1), 6) if len(idx_prices_20) >= 2 else 0.0

        idx_rets_20 = _returns(idx_prices_20)
        idx_vol_20 = round(_std(idx_rets_20) * math.sqrt(252), 6) if idx_rets_20 else 0.0

        vol_today = index_data.get(dt, {}).get("volume", 0)
        vol_7d = [index_data.get(d, {}).get("volume", 0) for d in idx_window_7]
        vol_7d_avg = sum(vol_7d) / len(vol_7d) if vol_7d else 0
        vol_chg = round(vol_today / vol_7d_avg, 4) if vol_7d_avg > 0 else 0.0

        idx_dd_20 = _max_drawdown(idx_prices_20)

        # ── 市场宽度（个股聚合） ──
        day_stocks = stock_data.get(dt, [])
        if day_stocks:
            total = len(day_stocks)
            up = sum(1 for s in day_stocks if s.get("pct_chg", 0) > 0)
            limit_up = sum(1 for s in day_stocks if s.get("pct_chg", 0) >= 9.9)
            limit_down = sum(1 for s in day_stocks if s.get("pct_chg", 0) <= -9.9)
            high_turn = sum(1 for s in day_stocks if s.get("turnover", 0) > 5.0)
            avg_chg = round(sum(s.get("pct_chg", 0) for s in day_stocks) / total, 4)
            advance = round(up / total, 4)

            # pct_above_ma20: 收盘价 > 20日均线的股票占比
            above_ma20 = 0
            ma20_valid = 0
            for s in day_stocks:
                code = s.get("_code", "")
                if code in stock_ma20 and dt in stock_ma20[code]:
                    ma20_valid += 1
                    if s["close"] > stock_ma20[code][dt]:
                        above_ma20 += 1
            pct_above = round(above_ma20 / ma20_valid, 4) if ma20_valid > 0 else 0.0

            # volume_price_div: 上涨股均量 / 下跌股均量
            up_vol = [s["volume"] for s in day_stocks if s.get("pct_chg", 0) > 0]
            down_vol = [s["volume"] for s in day_stocks if s.get("pct_chg", 0) < 0]
            avg_up = sum(up_vol) / len(up_vol) if up_vol else 0
            avg_down = sum(down_vol) / len(down_vol) if down_vol else 0
            vp_div = round(avg_up / avg_down, 4) if avg_down > 0 else 0.0

            # market_rsi: 市场级RSI（所有股票14日RSI的均值）
            rsi_vals = []
            for s in day_stocks:
                code = s.get("_code", "")
                if code in stock_rsi and dt in stock_rsi[code]:
                    rsi_vals.append(stock_rsi[code][dt])
            rsi_avg = round(sum(rsi_vals) / len(rsi_vals), 2) if rsi_vals else 50.0
        else:
            advance = 0.0
            avg_chg = 0.0
            limit_up = 0
            limit_down = 0
            high_turn = 0
            pct_above = 0.0
            vp_div = 0.0
            rsi_avg = 50.0

        result[dt] = MarketFactor(
            date=dt,
            momentum_5d=idx_mom_5,
            momentum_20d=idx_mom_20,
            volatility_20d=idx_vol_20,
            volume_chg=vol_chg,
            max_drawdown_20d=idx_dd_20,
            advance_ratio=advance,
            pct_chg_mean=avg_chg,
            limit_up_count=limit_up,
            limit_down_count=limit_down,
            high_turnover_count=high_turn,
            pct_above_ma20=pct_above,
            volume_price_div=vp_div,
            market_rsi=rsi_avg,
        )

    return result


def parse_date_arg(value: str) -> date:
    text = value.strip()
    if len(text) == 8 and text.isdigit():
        return date.fromisoformat(f"{text[:4]}-{text[4:6]}-{text[6:8]}")
    return date.fromisoformat(text)


def resolve_save_range(
    dates: list[str],
    days: int | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
) -> tuple[date, date]:
    if not dates:
        raise ValueError("没有可保存的行情因子日期")
    last_date = date.fromisoformat(dates[-1])
    end = parse_date_arg(end_date) if end_date else last_date
    start = parse_date_arg(start_date) if start_date else date.fromisoformat(dates[0])
    if days is not None and start_date is None:
        start = end - timedelta(days=max(0, days))
    if start > end:
        raise ValueError(f"start date after end date: {start} > {end}")
    return start, end


def save_factors(factors: dict[str, MarketFactor], start: date, end: date) -> int:
    """保存有真实输入日期的行情因子，不用空白日历补零冒充历史。"""
    MARKET_FACTOR_DIR.mkdir(parents=True, exist_ok=True)

    written = 0
    for ds in sorted(factors):
        d = date.fromisoformat(ds)
        if d < start or d > end:
            continue
        f = factors[ds]
        out = MARKET_FACTOR_DIR / f"{ds}.json"
        out.write_text(json.dumps(f, ensure_ascii=False, indent=2), encoding="utf-8")
        written += 1
    return written


def write_metadata(factors: dict[str, MarketFactor], start: date, end: date, written: int) -> None:
    dates = sorted(factors)
    meta = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "source": {
            "index_dir": str(MARKET_INDEX_DIR),
            "stock_dir": str(MARKET_STOCK_DIR),
        },
        "input_start_date": dates[0] if dates else "",
        "input_end_date": dates[-1] if dates else "",
        "output_start_date": start.isoformat(),
        "output_end_date": end.isoformat(),
        "output_file_count": written,
        "calendar_fill": False,
        "note": "仅为有指数或个股K线输入的日期生成市场因子；非交易日不补零。",
    }
    (MARKET_FACTOR_DIR / "_metadata.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def prune_stale_factor_files(factors: dict[str, MarketFactor], start: date, end: date) -> int:
    """删除本次范围内已无输入K线支撑的旧market因子文件。"""
    valid_dates = set(factors)
    removed = 0
    for path in MARKET_FACTOR_DIR.glob("*.json"):
        if path.name.startswith("_"):
            continue
        try:
            file_date = date.fromisoformat(path.stem)
        except ValueError:
            continue
        if start <= file_date <= end and path.stem not in valid_dates:
            path.unlink()
            removed += 1
    return removed


def print_stats(factors: dict[str, MarketFactor]) -> None:
    """打印统计。"""
    has_data = {k: v for k, v in factors.items() if v["momentum_20d"] != 0}
    if not has_data:
        log.info("无数据")
        return

    dates = sorted(has_data.keys())
    log.info("\n%s", "=" * 50)
    log.info("日期范围: %s ~ %s", dates[0], dates[-1])
    log.info("有数据天: %d", len(has_data))

    mom5 = [v["momentum_5d"] for v in has_data.values()]
    mom20 = [v["momentum_20d"] for v in has_data.values()]
    vol = [v["volatility_20d"] for v in has_data.values()]
    adv = [v["advance_ratio"] for v in has_data.values() if v["advance_ratio"] > 0]

    log.info("\n--- 指数因子 ---")
    log.info("5日动量 均值: %.4f", sum(mom5) / len(mom5))
    log.info("20日动量 均值: %.4f", sum(mom20) / len(mom20))
    log.info("20日波动率 均值: %.4f", sum(vol) / len(vol))

    if adv:
        log.info("\n--- 市场宽度 ---")
        log.info("上涨占比 均值: %.2f%%", sum(adv) / len(adv) * 100)

    log.info("\n--- 可用因子 ---")
    for k in MarketFactor.__annotations__:
        if k != "date":
            log.info("  %s", k)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="行情因子挖掘")
    parser.add_argument("--days", type=int, default=None, help="只保存最近N天；不传则保存全部可计算日期")
    parser.add_argument("--start-date", default=None, help="保存开始日期 YYYY-MM-DD 或 YYYYMMDD")
    parser.add_argument("--end-date", default=None, help="保存结束日期 YYYY-MM-DD 或 YYYYMMDD，默认最后一个输入日期")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    log.info("行情因子挖掘")
    log.info("=" * 50)

    factors = build_market_factors()
    if not factors:
        log.error("无数据")
        sys.exit(1)

    log.info("计算完成: %d天", len(factors))

    dates = sorted(factors.keys())
    start, end = resolve_save_range(dates, args.days, args.start_date, args.end_date)
    written = save_factors(factors, start, end)
    removed = prune_stale_factor_files(factors, start, end)
    write_metadata(factors, start, end, written)
    log.info("保存范围: %s ~ %s，写入 %d 个交易/有数据日", start, end, written)
    if removed:
        log.info("清理旧版无输入market因子文件: %d 个", removed)
    if written == 0:
        log.warning("保存范围内没有可计算行情因子，请检查 market_fetch 是否已补齐该日期段")
    log.info("保存 → %s", MARKET_FACTOR_DIR)

    print_stats(factors)


if __name__ == "__main__":
    main()
