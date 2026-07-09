# Evidence Gap Log

The controlling specification is
`docs/akshare_adjusted_nav_evidence_packet_spec.md`.

| Gap | Status | Blocking reason |
| --- | --- | --- |
| Provider/source identity not proven | missing | No local packet evidence proves the provider/source identity. |
| Endpoint/file identity not proven | missing | No endpoint or source file identity has been documented. |
| License/terms not reviewed | not reviewed | No license or terms basis is recorded. |
| Field dictionary not provided | missing | No field dictionary exists for NAV-like values. |
| Adjusted_nav semantics not proven | missing | No evidence proves adjusted NAV semantics. |
| Dividend/reinvestment treatment not proven | missing | No dividend or reinvestment basis is documented. |
| Split/share-class treatment not proven | missing | No split or share-class handling is documented. |
| FX/currency basis not proven | missing | No currency or FX basis is documented. |
| QDII valuation/publication/visible-date timing not proven | missing | No timing evidence is documented. |
| Frozen-universe coverage not proven | missing | No frozen-universe coverage evidence exists. |
| Sample checksum not available | missing | No sample artifact or checksum is included. |
| Read-only validation command not designed/run | missing | No read-only validation command exists or has been run. |
| No adjusted_nav_source_contract approval | not approved | No source contract approval is recorded. |
| Gate remains blocked | blocked | Gate state remains `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED`. |

Until these gaps are closed, this candidate route must not enter backtest,
optimization, shadow, production, or gate unlock.
