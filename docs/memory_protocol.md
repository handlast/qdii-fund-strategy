# Project Memory Protocol

`docs/project_memory.md` is the single authoritative project-memory entrypoint.
Do not create a second project-state file.

## Read Order

1. Read `Current Snapshot` at the top of `docs/project_memory.md`.
2. Check `git status --short --branch` for uncommitted work that may be newer.
3. Read only the dated section or artifact linked by the snapshot for the task.
4. Treat global Codex memory as a discovery aid, not as authority over the live
   workspace.

When the snapshot conflicts with an older dated section, the snapshot wins.
When the worktree conflicts with the snapshot, report the mismatch and verify it
before acting.

## Update Triggers

Update memory only when at least one of these changes:

- mainline or next action;
- blocker, authorization, or formal Gate state;
- verified result or failed check;
- a prior current statement becomes superseded;
- the user explicitly requests a durable handoff.

Do not update memory for exploration, repeated failures with no state change,
generated-file churn, or speculative plans.

## Update Format

1. Replace `Current Snapshot` in place; keep it short and current.
2. Add one dated cutpoint below it only when durable evidence or decision detail
   must be preserved.
3. State `confirmed`, `pending`, `blocked`, or `superseded` explicitly.
4. Record exact commands/results only when they determine the next action.
5. Never store secret values. Record only rotation status and variable names.
6. Separate project state from host/runtime diagnostics unless one blocks the
   other.

## Completion Check

Before calling memory current:

- compare the snapshot with the relevant diff and latest handoff;
- run the smallest applicable verification and `git diff --check`;
- confirm `.env`, credentials, and generated data are not staged;
- keep unresolved claims fail-closed;
- update `Last updated` and snapshot time;
- stage or commit only the intended memory files when Git work is authorized.

At the start of future tasks, stale history must never override the `Current
Snapshot` section. At the end, update memory only if an update trigger fired.
