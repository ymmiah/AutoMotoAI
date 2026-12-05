# Nexus: external agent orchestration (phase 1)

This change adds a process-local dispatcher, not a live connection to personal agents.
The existing model router remains unchanged.

## Adapter contract

Register only explicitly authorised external agents, separately for each user/account.
Each adapter implements `run(task: Task) -> str`. It must enforce provider permissions,
timeouts and budget, and use the task ID as an idempotency key where supported.
Return output only after verified completion. For a provider-confirmed stopped or
rejected attempt, raise `LimitReached` or `Unavailable` with the provider reset
interval in seconds and the latest authorised checkpoint if available. Do not
classify an ambiguous timeout as a safe failure. Reconcile provider task status
first. Never bypass subscription limits or transfer private data to a different
provider without permission.

The dispatcher selects an eligible worker by capability and priority, avoids
busy/limited workers, records attempted IDs, passes the latest checkpoint to
the next worker, and allows reuse after cooldown. If no worker is eligible,
the caller receives the checkpoint and attempted IDs. Unknown outcomes require
reconciliation rather than automatic resubmission. No secrets are stored here.

## Remaining work before live use

- Implement and verify Grok Bot and Manus Cue adapters against their official
  APIs, with explicit user consent and secret storage in the existing keychain.
- For Muse and Dot, use only supported account integrations; keep them disabled
  until a reliable task submission/status interface or authorised manual bridge
  exists. Do not scrape sessions or use undocumented private endpoints.
- Add per-user durable task/attempt storage, recovery across restarts, atomic
  leases, bounded retries, spending limits, verified artefact references and
  operator reconciliation. This dispatcher is not restart-safe or distributed.
- Add task DAG scheduling, parallel independent tasks, peer review and approvals
  using the existing agent/sandbox permission model.
- Add the dashboard and audit trail with agent state, reason, reset time,
  progress and handover history. No paid fallback without explicit budget.
- Add integration tests with sandbox accounts and simulated quota/reset errors.

## Verification

```sh
python -m pytest tests/test_nexus_dispatch.py -q
```

All current tests use fake adapters. They do not validate real provider accounts,
live quota detection, browser control or external task execution.
