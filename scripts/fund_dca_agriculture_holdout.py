"""Run from repo root: python -m scripts.fund_dca_agriculture_holdout."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd

from scripts.fund_dca_research import assess, load_nav, replay, schedules


def run():
    root = Path(__file__).resolve().parents[1]
    pool = json.loads(
        (root / "data/research/industry_fund_pool.json").read_text("utf8")
    )
    names = pool["881101"]["fund_names"]
    codes = ["001195", "001579", "003634", "005106"]
    fee = {
        "purchase": 0.0015,
        "redemption": [[0, 0.015], [7, 0.005], [365, 0]],
        "source": "统一研究情景，非已核验渠道费率",
    }
    config = {
        "reference": codes[0],
        "peer_group": "农业主题主动股票基金",
        "weekly_amount": 100,
        "max_drawdown": 0.30,
        "funds": {c: {"name": names[c], "fees": fee} for c in codes},
    }
    cutoff = pd.Timestamp("2023-12-31")
    end = pd.Timestamp("2026-08-14")
    with TemporaryDirectory() as folder:
        snapshots = Path(folder)
        for code in codes:
            (path,) = (
                root / "data/research/persistent_store/views/fund_nav_input"
            ).glob(f"fund.nav.{code}.*.csv")
            (snapshots / f"{code}.csv").write_bytes(path.read_bytes())
        train = assess(config, cutoff, snapshots)
        selected = train["ranking"].copy()
        result = {
            "config": config,
            "cutoff": str(cutoff.date()),
            "end": str(end.date()),
            "selected": selected,
            "failures": train["failures"],
            "warnings": train["warnings"],
            "funds": {},
        }
        prices = {}
        for code in codes:
            nav, digest, _ = load_nav(code, end, snapshots, "local")
            future = nav.loc[nav.index > cutoff]
            row = train["funds"][code]
            result["funds"][code] = {
                "sha256": digest,
                "train_reasons": row["reasons"],
                "train_drawdown": row.get("nav_max_drawdown"),
                "train_windows": {
                    w: {k: v for k, v in s.items() if k != "items"}
                    for w, s in row["windows"].items()
                },
            }
            if not future.empty and np.allclose(
                future.unit_nav, future.acc_nav, rtol=0, atol=1e-8
            ):
                prices[code] = future.unit_nav
            else:
                result["funds"][code]["holdout_issue"] = "缺少无分红拆分疑点的净值序列"
        # Keep rejected peers as descriptive controls without changing the frozen shortlist.
        for code in codes[1:]:
            if code not in prices or codes[0] not in prices:
                result["funds"][code]["holdout_issue"] = "候选或基准缺少可核算序列"
                continue
            common = prices[code].index.intersection(prices[codes[0]].index)
            for weeks in (52, 104):
                window = next(schedules(common, weeks), None) if len(common) else None
                if window:
                    buys, exit_date = window
                    assert cutoff < buys[0] < exit_date <= end
                    own, base = [
                        replay(prices[c], buys, exit_date, 100, fee)
                        for c in (code, codes[0])
                    ]
                    result["funds"][code][f"holdout_{weeks}"] = {
                        "own": own,
                        "reference": base,
                        "excess": own["net_return"] - base["net_return"],
                    }
                else:
                    result["funds"][code][f"holdout_{weeks}"] = "缺少完整窗口"
        return result


if __name__ == "__main__":
    print(json.dumps(run(), ensure_ascii=False, indent=2, allow_nan=False))
