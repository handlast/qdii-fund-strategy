# Verdicts And Report Template

## Discovery Verdicts

| Verdict | Use when |
| --- | --- |
| `CANDIDATE_PACKET_ASSEMBLED` | Packet sealed with official checks + hashes; ready for later review only |
| `CREDENTIAL_OR_LICENSE_REQUIRED` | Most plausible next proof needs account/purchase/login |
| `DISCOVERY_EXHAUSTED_NOT_READY` | Scoped free official paths reasonably exhausted; still no adjusted proof |
| `NOT_READY` | Packet incomplete or not reviewable |
| `blocked` | Required user material/authorization absent |

Always attach a **qualifier** when free public review is incomplete or partial.

## Admission Verdicts (separate stage)

| Verdict | Use when |
| --- | --- |
| `ADMISSIBLE_FOR_SOURCE_REVIEW` | Offline packet passes pre-admission completeness gates |
| `NOT_READY` | Any critical category missing/failed |

Admission ≠ source approved ≠ Gate unlock.

## Required Final Report Sections

1. Status (`finalized` max for execution agent) + total verdict + qualifier
2. Exact temp package root and work root
3. Per-code official check table
4. Coverage matrix pointer
5. Counts: payload / control / total / unmanifested / mismatches
6. External `MANIFEST.json` SHA-256
7. Candidate ranking + next human login/export steps
8. Worktree proof: HEAD, no unauthorized `data/**` `results/**` writes
9. Residual risks
10. Non-claims: no source approval / Gate unlock / production

## Non-Claims Block (paste-ready)

```text
Not claimed: source approval, ADMISSIBLE_FOR_SOURCE_REVIEW (unless that stage passed),
Gate unlock, production/shadow authorization, factor mining, optimization,
or treating acc_nav as adjusted_nav.
```
