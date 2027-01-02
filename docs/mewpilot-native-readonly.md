# MewPilot Stage 8: bounded native read-only worker

Candidate only. Not registered as a model tool or HTTP route. Turned off by default.
The trusted host must explicitly enable the separate read-only mode, and both the
session and specific resource must be approved. There is no user-facing Tauri
integration yet; tests use synthetic fixtures and an explicitly mocked consent UI.

- Windows: actual regular-file reads on fixed local drives using an
  OPEN_EXISTING / OPEN_REPARSE_POINT kernel handle; no write/delete sharing.
  Verify disk type, final kernel path, link count and exact approved identity.
- POSIX: held root and directory descriptors, no-follow traversal, exact file
  identity; optional bounded directory enumeration by held descriptor.
- 4 KiB read cap, chunk checkpoints, final metadata verification and SHA-256.
  Binary data is returned as base64 only to authenticated trusted dispatch.
  Directory listings filter sensitive names, links and long names and refuse
  more than 48 entries. Never execute or interpret file content as instructions.
- One consumed lease, no caller-supplied path, no success from simulated worker
  acknowledgement in native read-only mode. Audit failure denies the result.
  No file contents are logged. A host hard stop terminates the separate child;
  checkpoints are cooperative, not a guarantee of OS cancellation latency.
- Windows directory listing, native selected-window metadata, capture, typing,
  clicks, shell, Git, Tauri UI, macOS real-device acceptance remain unimplemented
  or unverified. No network, remote endpoint, production data or publishing.
- This is not a hardened OS sandbox against arbitrary same-user processes.
  Native host must ensure explicit user-selected local roots before bootstrap.
