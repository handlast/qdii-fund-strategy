"""研报因子挖掘：从raw数据提取多维度因子。

过滤无评级报告后，计算：
1. 每日热力因子（报告数、多空比、共识度）
2. 行业密度因子（行业热度、行业共识）
3. 个股评级动量（评级升级/降级）
4. EPS修正率（上调/下调）
5. 券商一致性（多家同时看多/看空）
6. 估值偏离度（PE vs 行业均值）

用法:
    python scripts/report_mine.py
"""

from __future__ import annotations

import json
import logging
import math
import sys
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path
from statistics import median

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.config import DATA_DIR
from core.schemas import DailyReportHeat, ReportRawItem, SectorReportDensity

sys.stdout.reconfigure(encoding="utf-8")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
log = logging.getLogger(__name__)

# ── 路径 ──────────────────────────────────────────────────────────────────

RAW_DIR = DATA_DIR / "reports" / "raw_json"
HEAT_DIR = DATA_DIR / "factor" / "daily" / "report_heat"
SECTOR_DIR = DATA_DIR / "factor" / "daily" / "sector_density"
MOMENTUM_DIR = DATA_DIR / "factor" / "daily" / "report_momentum"

REPORT_ATTENTION_LOOKBACK = 60
REPORT_ATTENTION_MULTIPLE = 2.0
REPORT_ATTENTION_MIN_COUNT = 5
REPORT_ATTENTION_SURPRISE_CAP = 10.0

# ── 评级映射 ──────────────────────────────────────────────────────────────

RATING_BULL = frozenset({"买入", "强烈推荐", "增持", "推荐"})
RATING_BEAR = frozenset({"减持", "卖出", "回避"})
RATING_SCORE: dict[str, int] = {
    "买入": 3, "强烈推荐": 3, "推荐": 2, "增持": 2,
    "中性": 1, "观望": 1,
    "减持": -1, "回避": -1, "卖出": -2,
}


def load_all_raw() -> list[ReportRawItem]:
    """加载有效行业研报，过滤回灌、重复和无行业记录。"""
    all_items: list[ReportRawItem] = []
    seen: set[tuple[object, ...]] = set()
    skipped = 0
    skipped_bad_date = 0
    skipped_file_mismatch = 0
    skipped_no_industry = 0
    skipped_duplicate = 0
    for f in sorted(RAW_DIR.glob("*.json")):
        try:
            file_date = date.fromisoformat(f.stem)
        except ValueError:
            skipped_bad_date += 1
            continue
        try:
            data = json.loads(f.read_text("utf-8"))
        except (json.JSONDecodeError, OSError) as e:
            log.warning("  skip %s: %s", f.name, e)
            skipped += 1
            continue
        for item in data.get("items", []):
            item_date = str(item.get("date", ""))[:10]
            try:
                date.fromisoformat(item_date)
            except ValueError:
                skipped_bad_date += 1
                continue
            if item_date != file_date.isoformat():
                # save_raw按报告发布日期分文件；不一致通常是API历史回灌。
                skipped_file_mismatch += 1
                continue

            rating = str(item.get("rating", "")).strip()
            if not rating or rating in ("", "nan", "None"):
                skipped += 1
                continue
            industry = str(item.get("industry", "")).strip()
            if not industry or industry in ("nan", "None"):
                skipped_no_industry += 1
                continue

            item["date"] = item_date
            item["rating"] = rating
            item["industry"] = industry
            key = (
                item.get("date"),
                item.get("stock_code"),
                item.get("title"),
                item.get("broker"),
                item.get("pdf_url"),
            )
            if key in seen:
                skipped_duplicate += 1
                continue
            seen.add(key)
            all_items.append(item)
    log.info(
        "加载: %d条有效行业研报, 跳过无评级%d、无效日期%d、日期回灌%d、无行业%d、重复%d",
        len(all_items), skipped, skipped_bad_date, skipped_file_mismatch,
        skipped_no_industry, skipped_duplicate,
    )
    return all_items


def build_daily_heat(items: list[ReportRawItem]) -> dict[str, DailyReportHeat]:
    """每日热力因子。"""
    by_date: dict[str, list[ReportRawItem]] = defaultdict(list)
    for it in items:
        by_date[it["date"]].append(it)

    result: dict[str, DailyReportHeat] = {}
    for dt, day_items in sorted(by_date.items()):
        bull = sum(1 for it in day_items if it["rating"] in RATING_BULL)
        bear = sum(1 for it in day_items if it["rating"] in RATING_BEAR)
        rated = bull + bear
        eps_vals = [it["eps"] for it in day_items if it["eps"] > 0]
        pe_vals = [it["pe"] for it in day_items if it["pe"] > 0]
        stocks = {it["stock_code"] for it in day_items}
        brokers = {it["broker"] for it in day_items}

        sector_counts: dict[str, int] = defaultdict(int)
        for it in day_items:
            ind = it.get("industry", "")
            if ind and ind not in ("", "nan", "None"):
                sector_counts[ind] += 1
        top_sectors = dict(sorted(sector_counts.items(), key=lambda x: -x[1])[:5])

        consensus = (bull / rated * math.log(len(day_items) + 1)) if rated > 0 else 0.0

        result[dt] = DailyReportHeat(
            date=dt,
            report_count=len(day_items),
            bull_count=bull,
            bear_count=bear,
            bull_ratio=round(bull / rated, 4) if rated > 0 else 0.0,
            eps_mean=round(sum(eps_vals) / len(eps_vals), 4) if eps_vals else 0.0,
            pe_mean=round(sum(pe_vals) / len(pe_vals), 2) if pe_vals else 0.0,
            unique_stocks=len(stocks),
            unique_brokers=len(brokers),
            top_sectors=top_sectors,
            consensus_score=round(consensus, 4),
        )
    return result


def build_sector_density(items: list[ReportRawItem]) -> dict[str, list[SectorReportDensity]]:
    """行业密度因子（含7日滚动衍生因子）。"""
    by_pair: dict[tuple[str, str], list[ReportRawItem]] = defaultdict(list)
    for it in items:
        ind = it.get("industry", "")
        if ind and ind not in ("", "nan", "None"):
            by_pair[(it["date"], ind)].append(it)

    # 每只股票的EPS历史（用于eps_upgrade_rate）
    stock_eps_history: dict[str, list[tuple[str, float]]] = defaultdict(list)
    for it in items:
        if it["eps"] > 0:
            stock_eps_history[it["stock_code"]].append((it["date"], it["eps"]))

    # 每只股票首次出现日期（用于new_coverage_count）
    stock_first_date: dict[str, str] = {}
    for it in items:
        code = it["stock_code"]
        if code not in stock_first_date or it["date"] < stock_first_date[code]:
            stock_first_date[code] = it["date"]

    # 基础密度
    base: dict[tuple[str, str], dict[str, object]] = {}
    for (dt, sector), day_items in sorted(by_pair.items()):
        bull = sum(1 for it in day_items if it["rating"] in RATING_BULL)
        bear = sum(1 for it in day_items if it["rating"] in RATING_BEAR)
        rated = bull + bear
        eps_vals = [it["eps"] for it in day_items if it["eps"] > 0]
        pe_vals = [it["pe"] for it in day_items if it["pe"] > 0]
        stocks = {it["stock_code"] for it in day_items}

        # broker_concentration: Top3券商研报占比
        broker_counts: dict[str, int] = defaultdict(int)
        for it in day_items:
            broker_counts[it["broker"]] += 1
        sorted_brokers = sorted(broker_counts.values(), reverse=True)
        top3_count = sum(sorted_brokers[:3])
        broker_conc = round(top3_count / len(day_items), 4) if day_items else 0.0

        # eps_upgrade_rate: EPS上调股票数 / 覆盖股票数
        eps_upgrades = 0
        stocks_with_eps = 0
        for code in stocks:
            hist = stock_eps_history.get(code, [])
            today_eps_list = [it["eps"] for it in day_items if it["stock_code"] == code and it["eps"] > 0]
            if not today_eps_list:
                continue
            today_eps = max(today_eps_list)
            # 找该股票今天之前的最近一次EPS
            prev_eps = [e for d, e in hist if d < dt]
            if prev_eps:
                stocks_with_eps += 1
                if today_eps > prev_eps[-1]:
                    eps_upgrades += 1
        eps_upgrade_rate = round(eps_upgrades / stocks_with_eps, 4) if stocks_with_eps > 0 else 0.0

        # new_coverage_count: 今天首次出现的股票数
        new_cov = sum(1 for code in stocks if stock_first_date.get(code) == dt)

        base[(dt, sector)] = {
            "report_count": len(day_items),
            "bull_count": bull, "bear_count": bear,
            "bull_ratio": round(bull / rated, 4) if rated > 0 else 0.0,
            "eps_mean": round(sum(eps_vals) / len(eps_vals), 4) if eps_vals else 0.0,
            "pe_mean": round(sum(pe_vals) / len(pe_vals), 2) if pe_vals else 0.0,
            "stock_count": len(stocks),
            "eps_upgrade_rate": eps_upgrade_rate,
            "new_coverage_count": new_cov,
            "broker_concentration": broker_conc,
            "broker_count": len(broker_counts),
        }

    # 每日全市场研报总数（用于heat_7d, report_share_chg）
    by_date_total: dict[str, int] = defaultdict(int)
    for it in items:
        by_date_total[it["date"]] += 1

    # 每日Top5行业（用于rotation_signal）
    dates_with_data = sorted(set(dt for dt, _ in base))
    top5_by_date: dict[str, set[str]] = {}
    for dt in dates_with_data:
        day_sectors = [(s, base[(dt, s)]["report_count"]) for (d, s) in base if d == dt]
        day_sectors.sort(key=lambda x: -x[1])
        top5_by_date[dt] = {s for s, _ in day_sectors[:5]}

    # 7日滚动衍生因子
    def _slope(vals: list[float]) -> float:
        """简单线性回归斜率。"""
        n = len(vals)
        if n < 2:
            return 0.0
        x_mean = (n - 1) / 2
        y_mean = sum(vals) / n
        num = sum((i - x_mean) * (v - y_mean) for i, v in enumerate(vals))
        den = sum((i - x_mean) ** 2 for i in range(n))
        return round(num / den, 4) if den > 0 else 0.0

    result: dict[str, list[SectorReportDensity]] = {}
    for dt in dates_with_data:
        day_entries: list[SectorReportDensity] = []
        dt_idx = dates_with_data.index(dt)
        window_dates = dates_with_data[max(0, dt_idx - 6):dt_idx + 1]
        prev_window_dates = dates_with_data[max(0, dt_idx - 13):dt_idx - 6]
        attention_dates = dates_with_data[max(0, dt_idx - REPORT_ATTENTION_LOOKBACK):dt_idx]

        for (_, sector), vals in sorted([(k, v) for k, v in base.items() if k[0] == dt]):
            # 该行业7日窗口数据
            sector_window: list[dict[str, object] | None] = []
            for wd in window_dates:
                key = (wd, sector)
                sector_window.append(base.get(key))

            valid = [s for s in sector_window if s is not None]

            # heat_7d
            sector_7d_count = sum(s["report_count"] for s in valid)
            market_7d_count = sum(by_date_total.get(wd, 0) for wd in window_dates)
            heat_7d = round(sector_7d_count / market_7d_count, 6) if market_7d_count > 0 else 0.0

            # momentum: 7日report_count线性回归斜率；行业缺席日补0，不能跳过。
            rc_series = [
                base.get((wd, sector), {}).get("report_count", 0)
                for wd in window_dates
            ]
            momentum = _slope(rc_series)

            # eps_revision: eps_mean_today - mean(eps_mean, 7d)
            eps_today = vals["eps_mean"]
            eps_7d = [s["eps_mean"] for s in valid if s["eps_mean"] > 0]
            eps_mean = sum(eps_7d) / len(eps_7d) if eps_7d else 0.0
            eps_revision = round(eps_today - eps_mean, 4) if eps_today > 0 else 0.0

            # rotation_signal: 连续出现在Top5的天数
            rot = 0
            for wd in reversed(window_dates):
                if sector in top5_by_date.get(wd, set()):
                    rot += 1
                else:
                    break

            # breadth：只使用当前日及之前59个有研报日，不能使用全样本未来最大值。
            breadth_dates = dates_with_data[
                max(0, dt_idx - REPORT_ATTENTION_LOOKBACK + 1):dt_idx + 1
            ]
            rolling_stock_counts = [
                base.get((bd, sector), {}).get("stock_count", 0)
                for bd in breadth_dates
            ]
            max_sc = max(rolling_stock_counts, default=1)
            breadth = round(vals["stock_count"] / max_sc, 4) if max_sc > 0 else 0.0

            # report_share_chg: 本期占比 - 前期占比
            share_now = vals["report_count"] / by_date_total.get(dt, 1)
            if prev_window_dates:
                prev_sector = sum(base.get((wd, sector), {}).get("report_count", 0) for wd in prev_window_dates)
                prev_total = sum(by_date_total.get(wd, 0) for wd in prev_window_dates)
                share_prev = prev_sector / prev_total if prev_total > 0 else 0.0
            else:
                share_prev = 0.0
            report_share_chg = round(share_now - share_prev, 6)

            # report_attention_surge: 当日研报数达到过去60个有研报日均值的2倍，且不少于5篇。
            # 缺少完整历史窗口时不发信号，避免样本起点和新覆盖行业产生假激增。
            attention_surge = 0
            attention_surprise = 0.0
            attention_breadth = 0.0
            attention_confirmation = 0.0
            if len(attention_dates) == REPORT_ATTENTION_LOOKBACK:
                attention_counts = [
                    base.get((ad, sector), {}).get("report_count", 0)
                    for ad in attention_dates
                ]
                attention_mean = sum(attention_counts) / REPORT_ATTENTION_LOOKBACK
                current_count = vals["report_count"]
                attention_surge = int(
                    current_count >= REPORT_ATTENTION_MIN_COUNT
                    and current_count >= REPORT_ATTENTION_MULTIPLE * attention_mean
                )

                # 关注度异常：行业研报占全市场比例相对过去60个有研报日的
                # 中位数/MAD，仅取正向异常，避免绝对市场研报量变化造成误判。
                attention_shares = [
                    base.get((ad, sector), {}).get("report_count", 0)
                    / max(by_date_total.get(ad, 0), 1)
                    for ad in attention_dates
                ]
                share_median = float(median(attention_shares))
                share_mad = float(median(
                    [abs(value - share_median) for value in attention_shares]
                ))
                share_scale = 1.4826 * share_mad
                if share_scale <= 1e-6:
                    share_scale = max(abs(share_median) * 0.5, 1e-6)
                current_share = vals["report_count"] / max(by_date_total.get(dt, 0), 1)
                attention_surprise = round(
                    min(
                        REPORT_ATTENTION_SURPRISE_CAP,
                        max(0.0, (current_share - share_median) / share_scale),
                    ),
                    4,
                )

                # 覆盖广度异常：当前覆盖股票数相对过去60个有研报日中位数。
                stock_median = max(
                    float(median([
                        base.get((ad, sector), {}).get("stock_count", 0)
                        for ad in attention_dates
                    ])),
                    1.0,
                )
                attention_breadth = round(vals["stock_count"] / stock_median, 4)

                # 确认度：券商参与数增加 + Top3集中度下降，各占一半。
                broker_median = float(median([
                    base.get((ad, sector), {}).get("broker_count", 0)
                    for ad in attention_dates
                ]))
                concentration_median = float(median([
                    base.get((ad, sector), {}).get("broker_concentration", 0.0)
                    for ad in attention_dates
                ]))
                broker_expansion = int(vals["broker_count"] > broker_median)
                concentration_relief = int(
                    vals["broker_concentration"] < concentration_median
                )
                attention_confirmation = round(
                    (broker_expansion + concentration_relief) / 2.0,
                    4,
                )

            entry = SectorReportDensity(
                date=dt, sector=sector,
                report_count=vals["report_count"],
                report_attention_surge=attention_surge,
                report_attention_surprise=attention_surprise,
                report_attention_breadth=attention_breadth,
                report_attention_confirmation=attention_confirmation,
                bull_count=vals["bull_count"],
                bear_count=vals["bear_count"],
                bull_ratio=vals["bull_ratio"],
                eps_mean=vals["eps_mean"],
                pe_mean=vals["pe_mean"],
                stock_count=vals["stock_count"],
                heat_7d=heat_7d,
                momentum=momentum,
                eps_revision=eps_revision,
                rotation_signal=rot,
                breadth=breadth,
                eps_upgrade_rate=vals["eps_upgrade_rate"],
                new_coverage_count=vals["new_coverage_count"],
                broker_concentration=vals["broker_concentration"],
                report_share_chg=report_share_chg,
            )
            day_entries.append(entry)
        result[dt] = day_entries
    return result


def build_report_momentum(items: list[ReportRawItem]) -> dict[str, dict[str, object]]:
    """个股评级动量：同一股票近期评级变化。"""
    by_stock: dict[str, list[ReportRawItem]] = defaultdict(list)
    for it in items:
        by_stock[it["stock_code"]].append(it)

    # 按日期排序每只股票的研报
    for stock_items in by_stock.values():
        stock_items.sort(key=lambda x: x["date"])

    # 按日期聚合动量信号
    result: dict[str, dict[str, object]] = defaultdict(lambda: {
        "rating_upgrades": 0, "rating_downgrades": 0, "new_coverage_count": 0,
        "consensus_count": 0, "coverage_count": 0,
    })

    for stock_code, stock_items in by_stock.items():
        for i, item in enumerate(stock_items):
            dt = item["date"]
            current_score = RATING_SCORE.get(item["rating"], 0)

            if i > 0:
                prev = stock_items[i - 1]
                prev_score = RATING_SCORE.get(prev["rating"], 0)
                if current_score > prev_score:
                    result[dt]["rating_upgrades"] += 1  # type: ignore[operator]
                elif current_score < prev_score:
                    result[dt]["rating_downgrades"] += 1  # type: ignore[operator]
            else:
                result[dt]["new_coverage_count"] += 1  # type: ignore[operator]

    # 每日共识度
    by_date: dict[str, list[ReportRawItem]] = defaultdict(list)
    for it in items:
        by_date[it["date"]].append(it)

    for dt, day_items in sorted(by_date.items()):
        stock_bull: dict[str, int] = defaultdict(int)
        stock_bear: dict[str, int] = defaultdict(int)
        for it in day_items:
            if it["rating"] in RATING_BULL:
                stock_bull[it["stock_code"]] += 1
            elif it["rating"] in RATING_BEAR:
                stock_bear[it["stock_code"]] += 1

        # 多家同时看多的股票数
        consensus_bull = sum(1 for code in stock_bull if stock_bull[code] >= 2)
        consensus_bear = sum(1 for code in stock_bear if stock_bear[code] >= 2)
        total_covered = len({it["stock_code"] for it in day_items})

        result[dt]["consensus_count"] = consensus_bull + consensus_bear  # type: ignore[operator]
        result[dt]["coverage_count"] = total_covered  # type: ignore[operator]

    return dict(result)


def save_all(
    heat: dict[str, DailyReportHeat],
    density: dict[str, list[SectorReportDensity]],
    momentum: dict[str, dict[str, object]],
    start: date,
    end: date,
) -> None:
    """保存所有因子，补齐起止日期之间的日历。"""
    HEAT_DIR.mkdir(parents=True, exist_ok=True)
    SECTOR_DIR.mkdir(parents=True, exist_ok=True)
    MOMENTUM_DIR.mkdir(parents=True, exist_ok=True)

    # 删除本次重算区间之外的旧日文件，避免历史回灌或旧样本被下游误读。
    removed = 0
    for output_dir in (HEAT_DIR, SECTOR_DIR, MOMENTUM_DIR):
        for output_file in output_dir.glob("*.json"):
            try:
                output_date = date.fromisoformat(output_file.stem)
            except ValueError:
                continue
            if output_date < start or output_date > end:
                output_file.unlink()
                removed += 1
    if removed:
        log.info("清理区间外旧因子文件: %d", removed)

    d = start
    while d <= end:
        ds = d.isoformat()

        # heat
        h = heat.get(ds, DailyReportHeat(
            date=ds, report_count=0, bull_count=0, bear_count=0,
            bull_ratio=0.0, eps_mean=0.0, pe_mean=0.0,
            unique_stocks=0, unique_brokers=0, top_sectors={},
            consensus_score=0.0,
        ))
        (HEAT_DIR / f"{ds}.json").write_text(
            json.dumps(h, ensure_ascii=False, indent=2), encoding="utf-8"
        )

        # density（含衍生因子）
        sd = density.get(ds, [])
        (SECTOR_DIR / f"{ds}.json").write_text(
            json.dumps({"date": ds, "sector_count": len(sd), "sectors": sd},
                       ensure_ascii=False, indent=2, default=str),
            encoding="utf-8",
        )

        # momentum — date在第一位
        mom_raw = momentum.get(ds, {})
        mom: dict[str, object] = {"date": ds}
        for k, v in mom_raw.items():
            if k != "date":
                mom[k] = v
        for k in ("rating_upgrades", "rating_downgrades", "new_coverage_count", "consensus_count", "coverage_count"):
            mom.setdefault(k, 0)
        (MOMENTUM_DIR / f"{ds}.json").write_text(
            json.dumps(mom, ensure_ascii=False, indent=2), encoding="utf-8"
        )

        d += timedelta(days=1)


def print_stats(
    heat: dict[str, DailyReportHeat],
    momentum: dict[str, dict[str, object]],
) -> None:
    """打印统计摘要。"""
    dates = sorted(heat.keys())
    total_reports = sum(h["report_count"] for h in heat.values())
    has_data = sum(1 for h in heat.values() if h["report_count"] > 0)

    log.info("\n%s", "=" * 50)
    log.info("日期范围: %s ~ %s", dates[0], dates[-1])
    log.info("总研报: %d", total_reports)
    log.info("有数据天: %d", has_data)
    log.info("无数据天: %d", len(dates) - has_data)
    log.info("日均: %.1f条", total_reports / has_data if has_data else 0)

    log.info("\n--- 每日热力因子 ---")
    report_counts = [h["report_count"] for h in heat.values() if h["report_count"] > 0]
    bull_ratios = [h["bull_ratio"] for h in heat.values() if h["report_count"] > 0]
    consensus = [h["consensus_score"] for h in heat.values() if h["report_count"] > 0]
    if report_counts:
        log.info("日均研报: %.1f", sum(report_counts) / len(report_counts))
        log.info("平均看多比: %.2f%%", sum(bull_ratios) / len(bull_ratios) * 100)
        log.info("平均共识度: %.4f", sum(consensus) / len(consensus))

    log.info("\n--- 评级动量因子 ---")
    total_up = sum(m.get("rating_upgrades", 0) for m in momentum.values())
    total_down = sum(m.get("rating_downgrades", 0) for m in momentum.values())
    total_new = sum(m.get("new_coverage_count", 0) for m in momentum.values())
    total_consensus = sum(m.get("consensus_count", 0) for m in momentum.values())
    log.info("总升级: %d", total_up)
    log.info("总降级: %d", total_down)
    log.info("新覆盖: %d", total_new)
    log.info("共识股票天数: %d", total_consensus)

    log.info("\n--- 可用因子 ---")
    for f in ["report_count", "bull_ratio", "consensus_score", "eps_mean", "pe_mean",
              "unique_stocks", "unique_brokers", "rating_upgrades", "rating_downgrades",
              "new_coverage_count", "consensus_count", "report_attention_surge",
              "report_attention_surprise", "report_attention_breadth",
              "report_attention_confirmation"]:
        log.info("  %s", f)


def main() -> None:
    log.info("研报因子挖掘")
    log.info("=" * 50)

    items = load_all_raw()
    if not items:
        log.error("无数据")
        sys.exit(1)

    log.info("\n构建因子...")
    heat = build_daily_heat(items)
    log.info("  热力因子: %d天", len(heat))

    density = build_sector_density(items)
    log.info("  行业密度: %d天", len(density))

    momentum = build_report_momentum(items)
    log.info("  评级动量: %d天", len(momentum))

    dates = sorted(heat.keys())
    start = date.fromisoformat(dates[0])
    end = date.fromisoformat(dates[-1])
    save_all(heat, density, momentum, start, end)
    log.info("\n保存完成: %s", HEAT_DIR.parent)

    print_stats(heat, momentum)


if __name__ == "__main__":
    main()
