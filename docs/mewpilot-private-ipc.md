# MewPilot private local IPC and consent prototype

Stage 7 experimental contract. No production hook, browser route, model tool, socket listener, host control, keyboard/mouse actions, arbitrary command execution, Git mutation, or installation change.

## Architecture

The trusted desktop host launches a fixed Python sidecar with inherited stdin/stdout pipes. The child accepts no CLI arguments, is disabled unless the experimental host flag is set, and exits on EOF, invalid framing, authentication violation, role violation or replay. Every request/response is length-prefixed (16 KiB maximum), strict JSON (reject duplicate fields and nonfinite values), bound to a channel nonce, version, per-role independent 256-bit secret and monotonic sequence. Direction-specific HMAC prevents reflection. Keys are written through the private inherited pipe bootstrap, never placed in argv, environment, UI or audit. The trusted parent is responsible for OS peer ownership of those pipe handles; this protocol does not defend against malicious code already running within the trusted process or reading its memory.

- Planner facade: propose bounded sessions/actions, revoke, stop; cannot approve or claim.
- Native consent controller: render exact canonical review details and selected root, window/element and time limit; only accept a positive human callback. A negative response explicitly discards that review, so a declined nonce cannot be re-used. The sidecar revalidates digest, scope and expiry at approval.
- Dispatch facade: one-use lease, checkpoint and cooperative acknowledgement. All returned execution markers say disabled. No action calls native OS APIs. On EOF the broker stops and invalidates grants. Parent timeouts terminate the child; an abrupt kill cannot guarantee a closing audit event. Production host must invalidate the native worker and audit abnormal exit independently.
- Session status reports remaining time/actions, no raw resource content. Audit stays on the selected trusted local audit path, bounded and hash chained.

The Python host harness is explicitly synthetic and should not be exposed to a webview or model. It strips inherited credentials/provider configuration, launches only the fixed sidecar module and uses a test guard when requested. A native Tk consent prototype is in mewlith/mewpilot_consent_demo.py, with actual native messagebox review, countdown, revoke and emergency stop, using only disposable synthetic data and mock dispatch. It is manually opt-in, not registered or automatically launched. The current UI has not been visually exercised and does not prove Tauri native approval. Native Tauri integration must isolate consent and dispatch role credentials from planner/model and webview code. Do not reuse generic web session tokens, remote window-chrome capabilities or legacy auto-approval to grant MewPilot authority.

## Tests

Windows final focused suite: 72 passed, 1 skipped (symlink privilege unavailable). Real separate child processes tested; scope review, declining, typed action claim, status timer/action budget, revocation, stop, abrupt process kill, bounded timeout, EOF, truncated/oversized/malformed/duplicate JSON, wrong-role key, wrong channel, sequence replay, modified authenticated payload, forbidden operation, response direction integrity, redacted audit and no native execution. Test guard loaded in parent and child; no real external network. No native dialog was launched and no input was sent to the user's desktop. Rust/cargo toolchain was not found on this PC, so actual Tauri hookup remains pending. Linux retest recorded separately after backup transfer.

## Next acceptance gates

1. Integrate native Tauri-owned private sidecar process lifecycle and native dialog review, not a web approval. Keep role separation, fixed executable, authenticated peer and isolated worker shutdown. Validate Windows/macOS/Linux native test fixtures and real emergency-stop latency; no live personal data.
2. Implement bounded read-only native adapters using held OS resource identity/handles and selected application windows, not generic screenshot of whole desktop by default. Prove revocation before each bounded effect. Only then add exact explicitly approved write/interaction operations and Git workflow.
3. Native external file chooser, final file/Studio format coverage, MewPet resizable UI and complete three-OS acceptance. No public release until these gates are met.
