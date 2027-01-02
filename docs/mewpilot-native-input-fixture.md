# MewPilot Stage 14 — isolated native input fixture

**Actual native Windows control notification; not general desktop control.**
The separately opted-in authenticated sidecar creates a hidden static parent
and exactly one hidden native Button child. No user windows, window titles,
screen data, global coordinates, focus changes, SendInput, keyboard, or
external applications are accessed. A distinct fixture-input mode requires
the selected opaque window AND element IDs, a scoped session, an exact
per-action approval, and a one-shot dispatch lease. It uses only a bounded
same-owner BM_CLICK message; a real matching BN_CLICKED callback increments
the counter. Failure to receive exactly one notification refuses success.

The actual owner process/thread, parent-child relationship and independent
generation properties must match at approval, claim, before and after effect.
The fixture remains hidden. Revocation, decline, wrong element, destroyed
button, generation change, wrong dispatch method, expired/replayed lease,
and feature disabled all refuse. Emergency stop terminates the actual local
worker; a completed action cannot be undone. A same-thread Win32 dispatch
cannot promise the OS message timeout is enforceable during an arbitrary
native callback; parent hard-stop is the fallback. The fixture callback is
bounded and does not execute external programs. This is not an OS sandbox
against malicious same-user code.

Tests prove actual native notification and count, not merely a mock.
No real desktop button, cursor or keyboard was used. Linux/macOS explicitly
cannot run this Win32 fixture. Native selection of other processes, real
cross-platform desktop control, Tauri permission UI and production
acceptance remain outstanding. The experimental flags remain off.
