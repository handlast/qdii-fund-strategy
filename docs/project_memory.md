# Project Memory

Last updated: 2026-07-05

This file records confirmed project decisions so future work does not reopen settled questions.

## Daily Signal Pipeline

- Stable daily entry is `python scripts\daily_pipeline.py signals --signals-only --signal-fund <fund> --fast-daily`.
- This entry is for "latest available NAV signal refresh", not "today's real-time market quote".
- For 012922 and 021842, the latest known NAV date during validation was 2026-07-02.
- Do not run full `daily_pipeline`, `daily_fetch`, `market_fetch.py`, LLM/news flows, or A-share full backfill unless the user explicitly asks.
- Do not use `git add -A`; keep future commits narrow and review staged files explicitly.

Confirmed commits:

- `f58caff Add signals-only signal pipeline mode`
- `33de7ad Clarify daily fetch signal boundaries`
- `5cdbada Guard stale optional market data merges`
- `c0bc241 Add fund signal argument baseline`

## Market And Macro Data

- `data\sp500_valuation.csv` was restored to a usable production file with latest date 2026-05-31, within the 95-day stale guard as of 2026-07-05.
- `data\sp500_breadth.csv` is usable only as a proxy, latest date 2026-07-02, within the 7-day stale guard as of 2026-07-05.
- The breadth source is `proxy_etf_rsp_spy`; never describe it as true S&P 500 constituent breadth.
- A-share raw CSV backfill is not full green. Treat it as partially backfilled unless revalidated.

## A-Share Market State

- A-share sidecar output exists under `data\factor\daily\a_share_market_state`.
- Official anchor for 2026-07-03:
  - `a_share_score = 66.12`
  - `a_share_regime = strong`
  - `top_style = 中证500`
  - component scores: trend 53.64, breadth 77.78, liquidity 73.31, style 76.41, risk 53.74
- A-share stock JSON coverage at validation time:
  - 683 total stock JSON files
  - 680 fresh to 2026-07-03
  - stale symbols: 000524 to 2026-06-23, 601369 to 2026-06-26, 688072 to 2026-06-26
- The A-share breadth used here is a local 683-stock sample proxy, not a production-grade full-market breadth source.

## Production Decision On A-Share State

- `a_share_market_state` remains a sidecar / environment note only.
- It must not change 012922 or 021842 buy amounts.
- It must not feed `score`, `execution_score`, `score_to_amount`, pause logic, or purchase-limit logic.
- It must not be described as a buy signal.
- Suggested wording:
  - `A股市场状态：strong（旁路观察；不改变本次买入金额；历史与 GP 验证未证明其可作为稳定买入信号）`

## A-Share Market State Read-Only Display

- Backend read-only display interfaces now exist:
  - `GET /api/a_share_market_state/latest`
  - `GET /api/research/a_share_market_state_gp`
- The daily signal page has a top-level `A股市场状态` card before `dailyKpi`.
- These interfaces and the frontend card are display-only. They are not trading signals and must not affect buy amounts.
- `GET /api/a_share_market_state/latest` must keep `is_trading_signal=false` and `affects_buy_amount=false`.
- `GET /api/research/a_share_market_state_gp` must keep `status=failed`, `reason=no_gp_rule`, `production_allowed=false`, `shadow_mode_allowed=false`, and `ga_allowed_now=false` unless a future explicit research cycle revalidates and the user approves changing the boundary.
- Do not rewrite the failed GP/GA result into trading advice, a buy/sell hint, a risk-on/risk-off recommendation, or a shadow-mode candidate.
- A-share market state remains outside shadow mode, production allocation, `daily_strategy` buy amount logic, and any 012922/021842 order-sizing path.

## Simple Daily Signal

- `GET /api/daily_signal/simple` is the read-only lazy daily summary endpoint.
- It gives one daily user-facing signal while keeping fund selection dynamic.
- Target scope is not hardcoded to 012922/021842.
- `actionable_funds` may only come from current holdings or explicitly configured daily funds in `core.config.FUNDS`.
- Current holdings should be read before configured daily funds, using positions data such as `positions.db`, holding CSV files, or position history.
- Existing `*_today_buy_amount.csv` and `*_latest_recommendation.csv` files are read only as signal outputs; the endpoint must not run fetch, backfill, daily pipeline, LLM/news, or any network flow.
- `dynamic_pool.json` and watchlist funds are observation-only. They may appear under `watchlist_funds`, but must not generate real `buy_amount` unless they are also held or explicitly configured for daily signals.
- A-share market state and GP/GA research results are context/warnings only.
- They must not affect `signal`, `action`, or `buy_amount`, and must not create trading advice.
- If there are no held funds and no configured daily funds, return no-action/unavailable instead of recommending a new fund.
- The UI card is for display only and must not imply automated trading.

## A-Share Fund Timing Research

- Expanded A-share fund pool validation found only weak full-sample direction and no reliable 2025-2026 out-of-sample edge.
- Sample-out 2025-2026 theme-equal validation failed:
  - 5D Spearman -0.0138, strong minus weak/panic -0.17 pct
  - 20D Spearman -0.0030, strong minus weak/panic -0.19 pct
  - 60D Spearman -0.0875, strong minus weak/panic -0.84 pct
- Simple regime timing did not beat fixed DCA in a production-worthy way.
- `panic` can contain rebound windows; do not interpret regimes linearly as strong=buy and panic=sell.

## GP Research Result

- Research script: `scripts\research_a_share_market_state_gp_dca.py`.
- Report: `results\research\a_share_market_state_gp_report.md`.
- Initial loose research found a rule, but it failed acceptance:
  - `style_score >= 1.1998z` then half allocation, otherwise normal allocation
  - raw `style_score` threshold about 77.02
  - nodes=1, depth=1
- 2025-2026 sample-out result:
  - baseline total return 61.91%, max drawdown -21.86%, Calmar 1.266
  - GP total return 55.54%, max drawdown -20.00%, Calmar 1.259, invested ratio 85.71%
- The loose GP result failed acceptance:
  - total return below baseline
  - Calmar not improved
  - key themes did not pass stability checks
  - invested return improvement is mainly cash-cushion / lower-investment effect
- After tightening the research objective and acceptance gates, no GP rule survived constraints:
  - final acceptance reason: `no_gp_rule`
  - invested ratio is now a hard constraint at >= 95%
  - total return below baseline is a hard rejection
  - validation rule selection includes key-theme stability
  - no-op / baseline-identical rules do not count as theme-stable
- Tightened validation command completed with: `No GP rule survived constraints`.
- Conclusion: GP did not prove the signal is more than noise fitting. Do not enter shadow mode.

## GP / GA Research Guardrails

- Current GP implementation does not show an obvious same-day leakage bug: train standardization, train thresholds, and next-trade signal shift are present.
- The previous loose objective was distorted: fitness over-rewarded invested return, invested-ratio penalties were too soft, acceptance allowed 85% invested ratio, and validation did not enforce theme stability.
- The research-only script was tightened:
  - invested ratio >= 95% is a hard constraint
  - total return below baseline is rejected
  - fitness prioritizes total return and Calmar; invested return is only weak auxiliary evidence
  - key-theme stability is checked in validation, especially新能源、科技成长、宽基/指数主题
  - cash-cushion attribution separates total-return alpha, invested-return alpha, Calmar alpha, drawdown alpha, and invested-ratio gap
- GA is not allowed to continue from the current state because there are no valid GP candidates.
- GA may be used only as research-only validation weighting after fixed, non-no-op GP candidates already satisfy the tightened gates.
- Test data must remain fully locked; do not tune on 2025-2026.

## Do Not Do Without Explicit User Approval

- Do not connect A-share state or GP/GA results to production buy amounts.
- Do not modify `daily_strategy` allocation logic for 012922 or 021842 based on A-share state.
- Do not call A-share state `strong` a buy signal.
- Do not run full data backfills or slow network-heavy jobs by default.
- Do not clean or delete CSV outputs as part of unrelated research.
- Do not commit research outputs or code unless the user explicitly asks for a commit and the staged range is reviewed.
