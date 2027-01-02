# MewPilot native permission centre — Stage 10

## What is built

A separate, opt-in **native Tk prototype**, not a production Tauri integration.
It displays an exact session and action review from the authenticated private
sidecar, with a countdown, approve/decline buttons, revocation, action budget
and an independent red emergency stop. No model/webview can submit approval.
The UI is a demonstration only, with one disposable file created by the
trusted host. The bounded read is real; contents are not displayed or logged.
The result shows length and a verified SHA-256 prefix. GUI test clicks are
explicitly synthetic test decisions, not actual user approval.

A pending review is bound to an immutable private token and retained signed
review digest. A decision consumes it once. Changed tokens, missing grants,
expired decisions, revocation and stopped channels are refused. Ordinary
private I/O runs in a worker thread so the native emergency stop stays accessible.
The stop UI only reports worker termination once the process exits.

## Tauri integration contract (not implemented or compiled)

Windows Cargo/rustc absent from PATH and standard .cargo/bin. Existing
apps/desktop/src-tauri/Cargo.toml requires Rust 1.90 and Tauri 2.12;
tauri-plugin-dialog is already a dependency. Existing custom-caption
menu path calls on_menu from a webview command. Therefore do not route
MewPilot permission approval, dispatch, credentials or file paths through
that menu dispatcher, page_dialog, generic invoke handlers, HTTP or a
webview. Native app menu or native host-owned dialog must use a distinct
trusted callback with exact signed review ID/digest, retained pending token,
expiry, one-shot resolution and independent stop; use inherited private
pipes with isolated role keys. Make the native pilot host separate from the
general loopback engine and from legacy desktop.py. The UI must only display
native-authenticated fixed descriptors and cannot receive raw model commands.
Keep the experimental flag off until compiled Windows/macOS/Linux native
acceptance. Never mark this Tk test as Tauri acceptance.

## Testing

Focused Windows controller/IPC/native tests run headless, no user desktop
app opened. Explicit Linux GUI fixture may be run only under an isolated
virtual display and egress guard. Test invokes the prototype's own buttons,
no other window; screenshot only its synthetic window. No mouse/keyboard
control of external apps, no actual user files, network, Git mutations,
external app launch, public push or production installation.
