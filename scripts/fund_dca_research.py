"""Compare recurring investments in an explicitly chosen peer group."""

import argparse
import hashlib
import json
import re
import subprocess
import sys
from io import BytesIO
from pathlib import Path

import numpy as np
import pandas as pd

from strategies.daily_strategy import max_drawdown, xirr


def fetch_akshare(code):
    import akshare as ak

    frames = []
    for indicator, column, field in (
        ("单位净值走势", "单位净值", "unit_nav"),
        ("累计净值走势", "累计净值", "acc_nav"),
    ):
        raw = ak.fund_open_fund_info_em(symbol=code, indicator=indicator)
        frames.append(raw.set_index("净值日期")[column].rename(field))
    return pd.concat(frames, axis=1).rename_axis("date").to_csv()


def fetch_eastmoney(code):
    import requests

    url = f"https://fund.eastmoney.com/pingzhongdata/{code}.js"
    with requests.get(url, timeout=8, allow_redirects=False, stream=True) as response:
        response.raise_for_status()
        if response.status_code != 200:
            raise ValueError(f"unexpected response status {response.status_code}")
        raw = response.raw.read(4_000_001, decode_content=True)
    if len(raw) > 4_000_000:
        raise ValueError("NAV response exceeds size limit")
    source = raw.decode("utf-8-sig")

    def assignment(name):
        match = re.search(rf"\bvar\s+{name}\s*=\s*", source)
        if match is None:
            raise ValueError(f"missing assignment {name}")
        return json.JSONDecoder().raw_decode(source, match.end())[0]

    if assignment("fS_code") != code:
        raise ValueError("supplier response fund code mismatch")
    unit = pd.DataFrame(assignment("Data_netWorthTrend"))[["x", "y"]].set_index("x")[
        "y"
    ]
    acc = pd.DataFrame(
        assignment("Data_ACWorthTrend"), columns=["x", "value"]
    ).set_index("x")["value"]
    nav = pd.concat([unit.rename("unit_nav"), acc.rename("acc_nav")], axis=1)
    nav.index = (
        pd.to_datetime(nav.index, unit="ms", utc=True)
        .tz_convert("Asia/Shanghai")
        .strftime("%Y-%m-%d")
    )
    return nav.rename_axis("date").to_csv()


def load_nav(code, as_of, nav_dir, source):
    if nav_dir is None:
        # Isolate provider calls so a stalled HTTP request has a hard deadline.
        result = subprocess.run(
            [
                sys.executable,
                "-X",
                "utf8",
                "-m",
                "scripts.fund_dca_research",
                "--fetch-nav",
                code,
                "--source",
                source,
            ],
            capture_output=True,
            check=True,
            timeout=45,
            encoding="utf-8",
        )
        raw, warning = result.stdout.encode(), result.stderr.strip()
    else:
        raw, warning = (nav_dir / f"{code}.csv").read_bytes(), ""
    nav = pd.read_csv(BytesIO(raw), usecols=["date", "unit_nav", "acc_nav"])
    nav["date"] = pd.to_datetime(nav["date"], format="%Y-%m-%d")
    if nav["date"].isna().any():
        raise ValueError("missing NAV observation date")
    nav = nav.set_index("date").sort_index().loc[:as_of].astype(float)
    if (
        len(nav) < 2
        or not nav.index.is_unique
        or not np.isfinite(nav.to_numpy()).all()
        or (nav <= 0).any().any()
    ):
        raise ValueError("missing, duplicate, or invalid NAV observations")
    return nav, hashlib.sha256(raw).hexdigest(), warning


def validate(config):
    funds = config["funds"]
    if (
        not config["peer_group"].strip()
        or not funds
        or config["reference"] not in funds
    ):
        raise ValueError("a peer group and its reference fund are required")
    if not 0 < config["max_drawdown"] <= 1 or not 0 < config["weekly_amount"] < float(
        "inf"
    ):
        raise ValueError("invalid weekly amount or drawdown limit")
    for code, fund in funds.items():
        if not re.fullmatch(r"[0-9]{6}", code) or not fund["name"].strip():
            raise ValueError("each fund needs a six-digit code and name")
        fee = fund.get("fees")
        if fee is None:
            continue
        bands = fee["redemption"]
        days = [day for day, _ in bands]
        if (
            not fee["source"].strip()
            or not 0 <= fee["purchase"] < 1
            or not days
            or days[0] != 0
            or days != sorted(set(days))
            or any(type(day) is not int or not 0 <= rate < 1 for day, rate in bands)
        ):
            raise ValueError(f"{code}: invalid fees or holding-day bands")


def replay(nav, buys, end, amount, fee):
    prices = nav.loc[buys].to_numpy()
    principal = amount / (1 + fee["purchase"])
    units = principal / prices
    ages = (end - buys).days.to_numpy()
    thresholds, rates = zip(*fee["redemption"], strict=True)
    rates = np.asarray(rates)[np.searchsorted(thresholds, ages, side="right") - 1]
    gross = float(nav.loc[end] * units.sum())
    proceeds = float(nav.loc[end] * np.dot(units, 1 - rates))
    invested = len(buys) * amount
    flows = [(date, -amount) for date in buys] + [(end, proceeds)]
    dd = max_drawdown(nav.loc[buys[0] : end])
    annual = float((nav.loc[end] / prices[0]) ** (365 / (end - buys[0]).days) - 1)
    irr = xirr(flows)
    return {
        "start": str(buys[0].date()),
        "end": str(end.date()),
        "payments": len(buys),
        "invested": invested,
        "purchase_fees": len(buys) * (amount - principal),
        "redemption_fees": gross - proceeds,
        "proceeds": proceeds,
        "net_return": proceeds / invested - 1,
        "xirr": float(irr) if np.isfinite(irr) else None,
        "nav_max_drawdown": dd,
        "nav_annual_return": annual,
        "nav_calmar": annual / abs(dd) if dd < 0 else None,
    }


def schedules(dates, weeks):
    mondays = pd.date_range(dates[0], dates[-1], freq="W-MON")
    for _, month in pd.Series(mondays, index=mondays).groupby(mondays.to_period("M")):
        planned = pd.date_range(month.iloc[0], periods=weeks + 1, freq="W-MON")
        # Preserve payments that land together after a holiday. Exit after the last purchase.
        indices = dates.searchsorted(planned)
        if indices[-1] < len(dates):
            actual = dates[indices]
            if (actual - planned).days.max() <= 14 and actual[-2] < actual[-1]:
                yield actual[:-1], actual[-1]


def assess(config, as_of, nav_dir=None, source="akshare"):
    validate(config)
    reference = config["reference"]
    rows, failures, warnings, eligible = {}, {}, {}, {}
    for code, fund in config["funds"].items():
        row = rows[code] = {"name": fund["name"], "reasons": [], "windows": {}}
        reasons = row["reasons"]
        try:
            nav, digest, warning = load_nav(code, as_of, nav_dir, source)
        except (ValueError, OSError, subprocess.SubprocessError) as exc:
            detail = (
                exc.stderr
                if isinstance(exc, subprocess.CalledProcessError)
                else str(exc)
            )
            failures[code] = (detail or str(exc)).strip()
            reasons.append("NAV_LOAD_FAILED")
            continue
        if warning:
            warnings[code] = warning
        age = (as_of - nav.index[-1]).days
        gap = int(nav.index.to_series().diff().dt.days.max())
        dd = max_drawdown(nav.unit_nav)
        row.update(
            dates=[str(d.date()) for d in nav.index[[0, -1]]],
            observations=len(nav),
            nav_sha256=digest,
            nav_max_drawdown=dd,
            last_nav=float(nav.unit_nav.iloc[-1]),
            age_days=int(age),
            max_gap_days=gap,
        )
        if age > 10 or gap > 15:
            reasons.append("STALE_OR_GAPPED_NAV")
        if not np.allclose(nav.unit_nav, nav.acc_nav, rtol=0, atol=1e-8):
            reasons.append("REQUIRES_DISTRIBUTION_OR_EVENT_RECONCILIATION")
        if fund.get("fees") is None:
            reasons.append("MISSING_FEES")
        if not reasons:
            eligible[code] = nav.unit_nav

    # Exclude each failed series before aligning, and expose the remaining pool.
    common = pd.DatetimeIndex([])
    if reference in eligible:
        common = pd.concat(eligible, axis=1, join="inner").index.sort_values()
    schedule_map = {
        weeks: list(schedules(common, weeks)) if len(common) else []
        for weeks in (52, 104)
    }
    benchmark = {
        weeks: [
            replay(
                eligible[reference],
                buys,
                end,
                config["weekly_amount"],
                config["funds"][reference]["fees"],
            )
            for buys, end in windows
        ]
        for weeks, windows in schedule_map.items()
    }
    ranking = []
    for code, nav in eligible.items():
        row = rows[code]
        reasons = row["reasons"]
        if abs(row["nav_max_drawdown"]) > config["max_drawdown"]:
            reasons.append("DRAWDOWN_LIMIT_EXCEEDED")
        for weeks, windows in schedule_map.items():
            pairs = []
            for (buys, end), base in zip(windows, benchmark[weeks], strict=True):
                own = (
                    dict(base)
                    if code == reference
                    else replay(
                        nav,
                        buys,
                        end,
                        config["weekly_amount"],
                        config["funds"][code]["fees"],
                    )
                )
                own["excess_return"] = own["net_return"] - base["net_return"]
                pairs.append(own)
            summary = {"count": len(pairs), "items": pairs}
            if pairs:
                returns = np.array([pair["net_return"] for pair in pairs])
                excess = np.array([pair["excess_return"] for pair in pairs])
                summary.update(
                    median=float(np.median(returns)),
                    worst=float(returns.min()),
                    losing=int((returns < 0).sum()),
                    excess_p25=float(np.quantile(excess, 0.25)),
                    excess_median=float(np.median(excess)),
                )
            row["windows"][str(weeks)] = summary
        short, long = (row["windows"][str(weeks)] for weeks in (52, 104))
        if min(short["count"], long["count"]) < 6:
            reasons.append("INSUFFICIENT_COMMON_WINDOWS")
        elif min(short["median"], long["median"]) <= 0:
            reasons.append("NONPOSITIVE_MEDIAN_AFTER_FEES")
        elif code != reference and min(short["excess_p25"], long["excess_p25"]) <= 0:
            reasons.append("LOWER_QUARTILE_DOES_NOT_BEAT_REFERENCE")
        if code != reference and not reasons:
            ranking.append(code)
    ranking.sort(key=lambda code: (-rows[code]["windows"]["104"]["excess_p25"], code))
    return {
        "method_version": 1,
        "as_of": str(as_of.date()),
        "config": config,
        "source": source if nav_dir is None else str(nav_dir.resolve()),
        "research_only": True,
        "gate_unlock": False,
        "production_allowed": False,
        "common_dates": (
            [str(d.date()) for d in common[[0, -1]]] if len(common) else []
        ),
        "common_observations": len(common),
        "comparison_pool": list(eligible) if len(common) else [],
        "funds": rows,
        "ranking": ranking,
        "decision": "RESEARCH_SHORTLIST" if ranking else "NO_ALTERNATIVE_QUALIFIED",
        "failures": failures,
        "failure_count": len(failures),
        "source_warnings": warnings,
        "warnings": [
            "Overlapping windows are historical scenarios, not independent probabilities.",
            "NAV dealing availability and registration dates are approximated by observation dates.",
            "Specified transaction fees are a scenario applied across all dates; ongoing fees are in NAV.",
            "Supplier unit NAV is unapproved. Unit/accumulated equality is an event screen, not event proof.",
            "Review portfolio mandate, manager changes, risk, and channel eligibility independently.",
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path, nargs="?")
    parser.add_argument("--as-of")
    parser.add_argument(
        "--nav-dir",
        type=Path,
        help="Read local CODE.csv files instead of using AKShare",
    )
    parser.add_argument("--fetch-nav", help="Print one fund's NAV snapshot as CSV")
    parser.add_argument("--source", choices=("akshare", "eastmoney"), default="akshare")
    args = parser.parse_args()
    if args.fetch_nav:
        if not re.fullmatch(r"[0-9]{6}", args.fetch_nav):
            parser.error("invalid fund code")
        fetch = fetch_akshare if args.source == "akshare" else fetch_eastmoney
        print(fetch(args.fetch_nav), end="")
        return
    if not args.config or not args.as_of:
        parser.error("config and --as-of are required")
    as_of = pd.to_datetime(args.as_of, format="%Y-%m-%d")
    config = json.loads(args.config.read_text(encoding="utf-8"))
    print(
        json.dumps(
            assess(config, as_of, args.nav_dir, args.source),
            ensure_ascii=False,
            allow_nan=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
