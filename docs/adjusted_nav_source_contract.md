# Adjusted NAV Source Contract

## Qualified Adjusted NAV Source Criteria

- A qualified source must explicitly provide an adjusted NAV series for the fund. `acc_nav` is not `adjusted_nav`.
- The source must be clear enough to separate adjusted NAV from unit NAV, accumulated NAV, dividends, splits or share changes, FX treatment, and NAV publication lag.
- The allowlist is independent of this source contract. `docs/qdii_nav_backfill_allowlist.csv` only controls future backfill / policy guard eligibility; it is not the truth source for adjusted NAV.
- Current project state has no trusted adjusted NAV source.

## Upgrade Preconditions

- Docs-only contract notes cannot clear `missing_adjusted_nav_source`.
- The real gate must stay `BACKTEST_CREDIBILITY_BLOCKED` with `adjusted_nav_complete_count=0`, `adjusted_nav_complete_codes=[]`, all allowed flags false, and `missing_adjusted_nav_source` retained.
- The real gate should not output the future source taxonomy below in the current state.
- Even after a future source contract is verified, the next state must be research-only first. Factor mining, optimization, shadow mode, and production remain prohibited unless a later explicit gate change says otherwise.

## Future Taxonomy Vocabulary

These names are vocabulary only. They are not current gate output and do not grant permission.

- `adjusted_nav_source_candidate_unverified`
- `adjusted_nav_source_contract_missing`
- `adjusted_nav_source_contract_verified_research_only`
