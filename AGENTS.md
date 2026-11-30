# Execution And Completion Rules

These rules apply to every agent and every task in this repository.

## Definition Of Done

Each logical change gets one complete Definition of Done in the same execution
unit. It is complete only when the execution unit has:

1. Implemented the requested change within scope.
2. Reviewed the final diff or output, fixed issues found, and checked for
   regressions or unrelated edits.
3. Run and recorded checks appropriate to the risk of the final content. If a
   check causes a fix, rerun only the affected checks after that fix.
4. Compared the final result with every user requirement and output constraint.

The report must provide reproducible evidence: checks and results, files or
artifacts reviewed, skipped checks with their residual risk, and confirmation
that no known incomplete content or requested follow-up remains. Never claim a
check was run or a result was obtained when it was not.

## Risk-Based Verification

- Documentation-only changes require content review and a diff or equivalent
  check. Run a related test only when the test directly depends on the
  documentation; for unchanged final content, run it once and reuse that
  evidence thereafter.
- Ordinary code changes require focused tests and diff self-review. Expand the
  suite for shared or high-impact code.
- Data writes, permissions, financial Gates, deployments, and production
  behavior require the complete project gates and explicit, scoped
  authorization.
- Do not mechanically require a full `pytest` run from the repository root.
  Use the project's formal test boundary and a suite proportional to the risk.
- Evidence from the same content or the exact same Git tree may be reused only
  after proving that the relevant content did not change. Any content change
  requires re-evaluating and rerunning the affected checks.

## Git Follow-Up Verification

After a logical change has passed its Definition of Done, a commit or ordinary
push with unchanged content is a Git lifecycle action, not a new full
verification or acceptance task.

- For a commit, verify the intended parent, file list, tree and diff, and index
  or staging state.
- For an ordinary push, verify the expected remote pre-push hash, fast-forward
  behavior, and final remote hash.
- For unchanged content, perform only these structural and reference checks;
  do not rerun tests. Reuse prior evidence only after the content or Git-tree
  identity has been proven. If content changes, run the affected
  risk-appropriate checks again.

## Status Gate

Use these states in order:

- `implemented`: the requested change exists but has not passed all required
  checks.
- `verified`: relevant checks pass and their results are available.
- `finalized`: self-review and requirement reconciliation are complete.
- `accepted`: an independent orchestrator has accepted the result.

An execution agent must not report `finalized` before implementation,
verification, self-review, and requirement reconciliation are complete. Only
the orchestrator may assign `accepted`.

If validation fails or work remains, report `in_progress`, not completed.
Report `blocked` only when progress requires unavailable authority,
information, access, or an external state change. State the remaining work or
blocker without claiming success.

## Orchestrator Acceptance

The orchestrator must treat a completion report as a submission for independent
review, not as automatic acceptance. Before assigning `accepted`, it must
confirm that the requested scope and criteria are covered, the evidence is
relevant and sufficient, skipped checks have an explained residual risk,
failures and unfinished content are resolved, and the final diff or artifact
has no obvious unrelated changes. This independent review does not replace the
execution unit's self-review.

Commit or ordinary push of unchanged content for the same logical task does not
reopen its Definition of Done or create a new acceptance task. A content or
requirement change is reviewed under the applicable risk rules. `accepted`
remains an orchestrator-only state.

## Scope And Permission Boundaries

- Inspect the worktree before editing and preserve all existing user changes.
  Never overwrite, revert, reset, or check out unrelated work. Modify only
  files within the requested scope.
- Before understanding, reviewing, or editing code, use the `codegraph` MCP
  as the primary navigation tool: use `codegraph_explore` for architecture or
  behavior, `codegraph_search` for symbols, and callers/callees/impact for
  change scope. Use `rtk rg` only for literal searches or details not returned
  by CodeGraph.
- Do not use `imagegen` or any image-generation/editing tool in this repository
  unless the user explicitly requests image generation or image editing in the
  current task.
- Commit, ordinary push, force push, deployment, Gate unlock, and production
  actions require explicit, scoped authorization for that action. Authorization
  to implement or test does not imply any of them.
- Do not bypass financial Gates or deployment and production protections.

## Reporting

Report detail scales with risk. A low-risk task may use the short form:
`Result`, `Changes`, `Verification`, and `Residual Risk`. Higher-risk work
must also identify its authorization, gates, failures, and remaining risks.
No fixed multi-section report format is required.

## Artifact Checksums

- `SHA256SUMS` files are UTF-8 with LF line endings. When Python creates one
  on Windows, pass `newline="\n"`, then verify it with the consuming checksum
  command before reporting the artifacts as complete.

## ETF Price Adapter For T Research

- Before a full ETF replay via `run_t_trading(..., nav_data=...)`, prepare each
  frame with explicit `date` and `nav` columns (`close` renamed to `nav`) and
  smoke-test one instrument. Identify exchange-close inputs as ETF prices;
  they are not approved fund NAV evidence.

## DCA Research Baseline

- For ETF DCA upgrade comparisons, reuse `prepare_dca` and `dca_curve` from
  `scripts/backtest_external_filter_v1.py` and confirm the fee-free baseline
  matches before applying costs or overlays. Freeze close-based signals and
  rebalance sizing at T and execute the resulting orders at T+1.

## Human Confirmation Popup (1/2/3)

Use the mouse-clickable popup only for a real choice among options, a
destructive operation, or new permission. Do not use it for a mechanical next
step with no meaningful branch.

For a real choice, run the popup with the actual question and options, for
example:

```powershell
python ".\tools\codex_option_popup\popup.py" --title "Codex 需要你确认" --prompt "请选择是否继续" --option "1|继续" --option "!2|修改" --option "3|取消" --format id
```

Exit `0` means selected, `1` means cancelled, and `2` means invalid arguments.
For details, see `tools/codex_option_popup/README.md` and the global
`codex-option-popup` skill.

### Live Codex Window Capture

To capture the currently running Codex or Terminal window:

```powershell
python ".\tools\codex_option_popup\capture_live.py"
python ".\tools\codex_option_popup\capture_live.py" --watch
```
