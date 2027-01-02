# MewPilot Stage 9: native selected-window identity (Windows fixture)

This is **not production desktop control**. It creates exactly one hidden,
disposable static Win32 window in the isolated authenticated sidecar when
the trusted harness explicitly enables the fixture and read-only flags.
Only its fixed opaque ID is registered. Planner cannot specify a HWND, title,
process ID, or generation. The planner never enumerates desktops or processes.

- Native handle, process/thread, and random generation property are checked
  at approval, claim, each checkpoint and before returning metadata.
- Exact selected-window metadata is obtained with GetClientRect and
  IsWindowVisible. Only the fixture ID, own child PID, dimensions and
  hidden state are returned. No screen capture, title text, keyboard or
  mouse input, focus, arbitrary Win32 invocation, or window enumeration.
- A stale/destroyed window, wrong owner, changed generation, unsupported
  action, replayed lease, revoked session or disabled feature is refused.
- A test initially exposed a Windows virtual-environment redirector:
  subprocess PID was not the window-owner PID. The host now launches the
  trusted base Python interpreter directly while retaining the verified
  runtime dependency directory, so hard stop targets the real worker.
- Windows test checks the actual window-owner process terminates using a
  held SYNCHRONIZE-only process handle. No other processes are opened.
- This is not an OS sandbox against malicious same-user code and does not
  prove arbitrary application window selection or control. Linux and macOS
  intentionally cannot create this Win32 fixture. Tauri native UI,
  platform-specific actual desktop permission and input adapters remain
  outstanding. No production changes or default enablement.
