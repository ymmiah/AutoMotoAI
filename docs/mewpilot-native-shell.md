# MewPilot native shell validation (experimental)

This draft brings the private native permission transport into the existing
Tauri executable in a developer-only Windows mode. Normal builds have the
feature disabled. The isolated native window has a native Start/Stop/Close
menu, no WebView or invoke commands, no application account or engine startup.
The same-image worker must receive a one-time private pipe ticket after the
parent assigns it to a kill-on-close Windows Job Object. It uses a frozen
stdlib-only embedded Python bundle with -S/-B and an explicit network guard.
Only a new disposable synthetic file can be read, after two independently
reviewed real native prompts; no model-supplied path or general desktop input.
The parent has a bounded independent deadline and redacted lifecycle logging.

The standalone lab's four human Windows scenarios previously passed (both
approvals: one exact read; session declined: no read; action declined: no read;
unanswered: expired at 60 seconds). This does **not** validate the newly rebased
Tauri shell. Hosted jobs run portable Rust/Python transport checks on Windows,
Linux and macOS, add Windows feature compilation and actual child/grandchild
process-tree termination, and deliberately do not simulate human approval.
Native Windows shell GUI acceptance and Linux/macOS native consent interfaces
remain pending. No production capability, release or general Git write is
introduced here.

The read-only worker no longer imports application configuration, preventing
indirect dotenv loading. Migration tests use exclusive temporary folders and
native path components, and retain all original assertions; Windows folder
creation errors are reported rather than suppressed. The hosted run is the
source of truth for the rebased code. Historical local results are not claims
that this draft is green.
