---
name: research-transport-recovery
description: Diagnose and recover proxy/no-proxy transport and in-app Browser/iab startup or configuration failures in the project's bounded Chinese fund/NAV research workflow. Use when comparing Python/WinHTTP/Git proxy observations, running one authorized no-proxy retry, or recording Browser initialization failures; delegate source fetching, hashing, deduplication, and round artifacts to `nav-source-harvester` and do not change NAV semantics, Gate state, or production permissions.
---

# Research Transport Recovery

Use this skill as the orchestration layer for a blocked research transport.
It records whether a failure is caused by the fetch process, a proxy layer, or
the in-app Browser runtime; it does not create a new source-admission or
browser-automation policy.

## Load and preserve boundaries

1. Read `AGENTS.md` and the current `docs/project_memory.md` cutpoint first.
2. Delegate target manifests, bounded URL fetching, response retention/hashing,
   deduplication, and round comparison to the project
   `nav-source-harvester` skill. This skill records the transport diagnosis and
   config boundary around that work.
3. Load `browser:control-in-app-browser` before any Browser action; it owns
   Browser initialization, selection, interaction, session, and no-cookie
   rules. If adjusted-NAV semantics, event coverage, or packet verdicts are in
   scope, invoke `$adjusted-nav-evidence` separately; do not duplicate its
   evidence rules here.
4. Keep `research_only=true`, `gate_unlock=false`,
   `production_allowed=false`, and the existing Gate decision unchanged. Write
   operational artifacts only below a dated `D:\tmp\...` root. Never write
   `data/**`, `results/**`, trading databases, or production source paths.
5. Do not read cookies, credentials, tokens, password stores, or session
   headers; do not log in, submit forms, bypass a challenge, or crawl a host.
   Preserve unrelated dirty worktree changes.

## Workflow

### 1. Freeze a comparable baseline

- Record a new bounded `run_id`, the exact target codes, requested NAV field,
  URL allowlist, timeout, retry budget, user agent, and input-manifest SHA-256.
- Keep the manifest immutable for the comparison. Use only already-known,
  finite official URL variants; do not expand the target set because a route
  failed.
- Capture the relevant worktree status and current memory cutpoint. Put logs,
  summaries, and any selected response bodies under a dated temp root, not the
  repository data paths.

### 2. Audit transport layers separately

Run read-only checks in the same environment as the failing fetcher and redact
proxy credentials before saving or reporting output:

- Python `urllib`: record `urllib.request.getproxies()` and the proxy-related
  environment variables (`HTTP_PROXY`, `HTTPS_PROXY`, `ALL_PROXY`, `NO_PROXY`
  and lowercase variants). The harvester's `urlopen` path uses Python's
  default opener, so this is the relevant layer for that fetcher.
- Windows WinHTTP: record whether `netsh winhttp show proxy` is `Direct access`
  or names a proxy. WinHTTP status is not proof of Python `urllib` behavior.
- Git: record the origin and values of `http.*.proxy` / `https.*.proxy` only
  as transport context. A Git proxy (for example, a loopback proxy) does not
  explain a Python fetch unless the fetch process actually uses Git.
- Browser runtime: record setup, discovery, and selection results separately
  from the three command-line layers. Never infer Browser availability from
  Python or Git connectivity.

Classify each observation as `DIRECT`, `PROXY_CONFIGURED`, `UNAVAILABLE`, or
`UNKNOWN`; do not collapse them into a single “the proxy is on/off” claim.

### 3. Run one controlled no-proxy round

- Use the same immutable manifest, targets, URL order, timeout, retry budget,
  parser, and output schema as the baseline. Change only transport settings.
- Run in a fresh process. Clear both uppercase and lowercase proxy variables
  and record the resulting `urllib.request.getproxies()` value. If Windows
  registry settings still affect discovery, use an explicit diagnostic opener
  with `urllib.request.ProxyHandler({})`; do not silently alter the production
  harvester to make one retry pass.
- Retain the complete candidate-attempt trail and selected-body SHA-256. A
  network error is not evidence of no event, missing fund data, or absent NAV.
- Compare the no-proxy round with the baseline using the harvester's offline
  comparator before changing the next manifest:

  ```text
  rtk python .agents/skills/nav-source-harvester/scripts/compare_rounds.py <current-run> --baseline-run <baseline-run> --output-root D:\tmp\<comparison-id>
  ```

  The comparator reads only manifests and fetch records; it makes no network
  request. Preserve its JSON, SHA-256, per-target transitions, and
  `next_round_actions`. Treat `NO_TRANSPORT_IMPROVEMENT` as a valid result when
  status, body, errors, and stable evidence are unchanged; do not spend more
  retries or widen routes without a new transport fact.

### 4. Diagnose the in-app Browser startup/configuration boundary

For Browser/iab initialization, discovery, selection, or visible-page work,
load and follow `browser:control-in-app-browser`; it owns Browser interaction,
session, and no-cookie rules. This skill adds only the project-specific
configuration and restart boundary. If the runtime reports a
configuration/schema error, treat it as a local configuration blocker, not a
network result:

- Read the active config and exact failing section/line before editing.
- Back it up to `D:\tmp\codex_config_pre_browser_fix_<timestamp>.toml`.
- Ask for explicit authorization for the real config choice (use the project's
  clickable popup for that choice), then make the smallest schema repair and
  preserve unrelated settings. Do not change model/provider settings as a
  side effect unless separately authorized.
- Re-run only the Browser bootstrap check and record the old/new error. An
  external Codex/browser-service restart is a separate boundary: report it as
  pending and do not imply that a process-local retry restarted the service.
- If no usable Browser remains, hand off only the bounded no-login `HEAD`/`GET`
  fallback for already-known URLs to `nav-source-harvester`, and record the
  remaining visual/interactive risk.

### 5. Close the round and memory cutpoint

Report, in one compact ledger:

- baseline and retry run IDs, manifest/comparison hashes, target count, URL
  candidates, status/error classes, final hosts, body hashes, and duplicate
  counts;
- Python/WinHTTP/Git/Browser observations, config-backup path if applicable,
  external-restart requirement, and the exact comparator action;
- what changed and what did not change in transport, plus residual Browser,
  identity, field-semantics, license, and historical as-of risks;
- repository writes (normally empty), `research_only`, Gate, and production
  flags.

Update `docs/project_memory.md` only with factual, dated evidence when the
execution unit requires a new cutpoint. State explicitly when the no-proxy
round is unchanged and keep the Gate blocked. A successful HTTP response or a
working Browser transport is never, by itself, adjusted-NAV proof, source
approval, backtest eligibility, Gate unlock, shadow permission, or production
authorization.

## Stop conditions

Stop and hand off instead of improvising when the next step requires:

- credentials, login, paid data, license evidence, an undocumented endpoint,
  an unbounded crawl, or a semantic decision about `unit_nav`, `acc_nav`, or
  `adjusted_nav`;
- an external service restart or a meaningful configuration choice without
  explicit authorization;
- a source approval, Gate change, production action, commit, or push.

Use the existing harvester's non-approving status vocabulary for the round;
this skill adds transport evidence and comparison, not a new admission state.
