# MewPilot permission and session core

Status: experimental local core only. Disabled by default. No public route, native control adapter, unrestricted terminal access, Git mutations, or remote-control endpoint is added.

## Existing architecture and separation

Mewlith's Tauri shell starts the Python engine on a loopback origin. Its current launch/session token is suitable for existing local app APIs, not evidence of a human consent gesture. The existing desktop tools have their own general approval policy and optional pyautogui/shell paths. The policy supports auto mode and is intentionally not reused as authority for MewPilot. Developer Studio's local Git implementation pins the selected repository, disables network protocols/hooks/credential helpers and requires explicit confirmation for commits. No existing routes, tools, policy settings, or native capabilities were broadened.

MewPilot's create_broker is a future trusted-host composition point. The planner receives PilotBroker (propose a session, propose exact actions, revoke, stop); native consent UI retains ConsentPort, and the native worker retains DispatchPort. Python object references are not security capabilities across a hostile in-process caller. During native integration, these ports must live behind distinct authenticated process boundaries, not arbitrary webview JS or model tools. No IPC transport has been built in this milestone.

## Contract

1. Trusted host registers a small number of explicit local project roots and opaque window identities. Reject links/reparse points, hardlinks, sensitive paths, drive roots, traversal and ambiguous path components. A session must request bounded action kinds, exact registered roots/windows, duration no more than 15 minutes, and at most 100 actions. Session proposal does not approve anything.
2. Trusted native consent displays review details and approves the exact challenge digest. It cannot be replayed, widened or substituted. Grant expires, is process-local and is never restored after restart. The general approval/auto-approve setting cannot grant a pilot session.
3. Each typed action requires a separate review and exact consent. No shell command, Git push/commit, unrestricted typing, URL opening, file deletion or other generic write operation is in the broker registry. Allowed contract kinds: list directory, read file, Git status, inspect/capture/focus a selected window, click a selected opaque element. No action is actually executed by this core.
4. Trusted dispatch claims the approved action exactly once. Validate scope, root/resource identity, action budget and expiry again. Lease is immutable; stop and revoke set cancellation immediately, block future claims and prevent further cooperative checkpoints. Control actions are serialized; no parallel window actions. A cancelled lease retains its dispatch slot until the native worker explicitly acknowledges completion. Native adapters must prove held-handle identity/target generation, re-check immediately before each effect, enforce bounded input, and support interruption. Path metadata validation is not sufficient by itself to prevent TOCTOU. No claim of killing an already-running native operation or OS-level emergency-stop latency is made.
5. JSONL audit is bounded, create-only per process, hash chained, append-only, fsync before authority is granted. It excludes raw paths, window titles, screen content, text, credentials, and review digests. Audit failure latches stop. The local chain is evidence of consistency, not tamperproof against local administrators. Future native UI must surface audit errors and explicit stop/revoke status.

## Test evidence

Windows isolated candidate: 44 tests passed, one skipped because Windows symlink creation was unavailable. Hardlink refusal, changed root/file, exact approvals, replay, action budget, concurrent claims, cross-session scope, stop, expiry, flag disable, audit failure/capacity, durable exact audit event chain and no HTTP/model registration verified. Initial audit test expected five events rather than the actual six; corrected to assert all six exact event types. No real local window, keyboard, shell, Git or network operation was performed.

## Gated next work

Build native trust boundary (Tauri consent UI, authenticated local IPC with peer identity and anti-replay, per-session controls, revocation and immediate local kill switch). Keep off until tested. Then bounded OS-specific adapters, exact Git staging/commit/push approval, named safe external application chooser, visual companion and Windows/macOS/Linux native acceptance. Never use the general legacy desktop/shell path as a fallback to bypass broker decisions. Actual Mac and Linux native control not validated.

Linux exact initial backup: 45/45 tests passed. Follow-up cancellation-slot and rejected-request audit hardening: 47/47 Linux tests passed (native adapter still absent). Final Windows retest is recorded in the durable checkpoint after transfer.
