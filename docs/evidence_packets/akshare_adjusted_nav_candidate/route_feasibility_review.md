# AkShare Route Feasibility Review

## Scope

This is a docs-only, read-only feasibility review of whether AkShare,
Tiantian, Eastmoney, or local libraries can become a credible adjusted NAV
source route candidate.

Review inputs are limited to:

- `docs/project_memory.md`
- `docs/akshare_adjusted_nav_evidence_packet_spec.md`
- `docs/adjusted_nav_source_contract.md`
- `docs/evidence_packets/akshare_adjusted_nav_candidate/README.md`
- `docs/evidence_packets/akshare_adjusted_nav_candidate/source_identity.md`
- `docs/evidence_packets/akshare_adjusted_nav_candidate/evidence_gap_log.md`

No probe, import, network call, data fetch, backfill, checker, test, pipeline,
real backtest, factor mining, optimization, shadow, production, CSV creation,
manifest update, allowlist update, pilot NAV creation, `data/**` write, or
`results/**` write is part of this review.

## 1. AkShare / Tiantian / Eastmoney Route Decision

Current decision: no. The AkShare / Tiantian / Eastmoney route cannot currently
replace a credible adjusted NAV source.

The existing local evidence identifies AkShare only as a candidate route. The
packet skeleton explicitly states that it contains no sample data, no checksum,
no coverage manifest, no validation result, no source approval, and no gate
approval. The source identity file records the required identity and semantics
fields, but also records those fields as missing or unproven.

The `adjusted_nav_source_contract` requires a candidate source to prove source
identity, endpoint or file identity, license or terms, field schema, adjusted
NAV semantics, dividend and reinvestment treatment, split or share-class
treatment, FX/currency basis, QDII timing semantics, coverage, checksums, and
read-only reproducibility before it can enter the proof chain. The current
AkShare packet does not satisfy those requirements.

AkShare/local libraries may be candidate transport or candidate route only;
they do not substitute for credible adjusted NAV until the evidence packet
proves source identity, field semantics, timing semantics, license, coverage,
checksum, and read-only validation.

## 2. Local Libraries Decision

Current decision: no. Local libraries cannot replace a credible adjusted NAV
source by themselves.

Libraries are tooling or data-access channels. They can reduce connection,
normalization, or parsing cost, but they are not source credibility evidence.
A wrapper, adapter, package name, endpoint name, or locally available import
does not prove:

- who owns the source data.
- whether the source terms permit this use.
- what each NAV-like field means.
- whether the value is unit NAV, accumulated NAV, cumulative NAV, adjusted NAV,
  or a derived transform.
- how dividends, reinvestment, splits, share-class changes, FX, and QDII
  publication lag are treated.
- whether the frozen universe is covered with auditable checksums.

Therefore, local libraries can remain candidate tools or transport channels
only. They cannot become an approved adjusted NAV source without the same
evidence packet and `adjusted_nav_source_contract` review required of any other
candidate.

## 3. Minimum Acceptable Evidence

Before any route can be reviewed as a credible adjusted NAV source candidate,
the minimum acceptable evidence is:

- Provider/source identity: legal/provider name, source owner, and source
  authority.
- Endpoint/file identity: exact endpoint, file, table, export, or published
  dataset identifier.
- License/terms: permitted use, redistribution limits, research permission,
  and any access constraints.
- Field dictionary: exact source columns, types, units, currency, timezone or
  date convention, null behavior, and NAV-like field names.
- Adjusted NAV semantics: proof that the field is adjusted NAV, or a fully
  specified transform that can produce an adjusted NAV candidate.
- Dividend/reinvestment treatment: cash distribution handling, reinvestment
  convention, reinvestment price, and ex-dividend/payment timing.
- Split/share-class treatment: split, conversion, share-class, and fund share
  change treatment.
- FX/currency basis: RMB class handling, source currency, embedded FX status,
  FX timestamp or reference rate, and cross-market basis.
- QDII timing: `valuation_date`, `publication_datetime`, `visible_date`,
  `trade_date`, execution availability, NAV publication lag, holiday handling,
  and stale NAV behavior.
- Frozen-universe coverage: explicit coverage of the in-scope universe,
  including `026207`, `026247`, `026292`, `026439`, `026647`, and `026704`.
- Sample checksum: checksum and size for each sample artifact or vendor export.
- Read-only validation design: no-network, no-backfill validation that proves
  packet completeness and transform reproducibility from frozen inputs.
- `adjusted_nav_source_contract` review: explicit future review against the
  contract before any gate re-evaluation.

`acc_nav`, accumulated NAV, cumulative NAV, unit NAV, and legacy `nav` must
remain separate from `adjusted_nav`. They must not be renamed, inferred, or
promoted into adjusted NAV by policy, docs, interface names, or library names.

## 4. Current Gaps

The existing gap log remains controlling local evidence for the AkShare packet.
It records the following unresolved blockers:

- Provider/source identity not proven.
- Endpoint/file identity not proven.
- License/terms not reviewed.
- Field dictionary not provided.
- `adjusted_nav` semantics not proven.
- Dividend/reinvestment treatment not proven.
- Split/share-class treatment not proven.
- FX/currency basis not proven.
- QDII valuation/publication/visible-date timing not proven.
- Frozen-universe coverage not proven.
- Sample checksum not available.
- Read-only validation command not designed or run.
- No `adjusted_nav_source_contract` approval.
- Gate remains blocked.

These gaps are source-route blockers. They cannot be closed by the existence of
AkShare, by local library availability, or by any route/interface name.

## 5. Decision

- AkShare route approved source: no.
- Local libraries approved source: no.
- Adjusted NAV source approved: no.
- Real backtest credibility: still blocked.
- Gate unlock: no.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED`.
- Current state remains `BACKTEST_CREDIBILITY_BLOCKED`.
- `adjusted_nav_complete_count=0`.
- `adjusted_nav_complete_codes=[]`.
- `factor_mining_allowed=false`.
- `optimization_allowed=false`.
- `shadow_allowed=false`.
- `production_allowed=false`.

No gate status changes are made by this review.
