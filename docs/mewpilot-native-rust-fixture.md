# MewPilot | Native Windows build and private IPC interoperability

**Stage 18 — 2 January 2027; separate test candidate, not a release**

## Real build evidence

- Official Rust 1.90.0 release manifest (2025-09-18) SHA-256
  489c19f20d331765ab2835661eb546de90f6446a107a8db83045e7371e45cae2.
- Exact Windows MSVC rustc, cargo and rust-std component archives were verified
  against the manifest SHA-256. Extracted only regular expected component
  members into a project-local portable compiler. No installer executed;
  no system PATH, registry, installed Mewlith or OS dependency changes.
- Rust 1.90.0 and Cargo 1.90.0 actually executed; VS2019 16.11.59 C++ build
  tools linked and ran a synthetic hello-world.
- Official registry dependencies fetched into private workspace cache with
  `cargo fetch --locked --target x86_64-pc-windows-msvc`. The native
  `Cargo.lock` remained SHA-256
  9ae06152dc9a959e62c6c54befb8c9bc872d81f65feee028ef557c4125b0c605.
- Tauri 2.12.5 existing host: `cargo check --locked --offline` passed in
  81 seconds. Actual `cargo build --locked --offline` compiled and linked
  the Windows debug executable in 53.96 seconds:
  mewlith-desktop.exe, 28,339,712 bytes, SHA-256
  3c407df4f9ed5d3d147446ec5931720dd8a0ac766b7958305f48d0837be60b95.
  It was not launched, installed, signed or published. The build is the
  existing shell, not an enabled MewPilot control feature.
- Linux native desktop prerequisites are missing (GTK3, WebKitGTK 4.1,
  libsoup3 development libraries); Linux full desktop compile unverified.
  Native macOS computer unavailable. Cross-platform acceptance remains open.

## Actual native Rust/Python private IPC

`apps/desktop/mewpilot-native-fixture` is a standalone, test-only Rust
crate. No Tauri invoke commands, capabilities or new production entry points.
It uses pinned ring HMAC-SHA256, serde_json and getrandom packages already
in the root native lock. All 30 registry entries in the fixture lock match
existing package versions/checksums. The existing native lock was unchanged.

Eight Windows Rust tests passed. The actual direct base Python child runs
the existing experimental private stdio sidecar with a cleared environment
and test network guard; no TCP listener, model tools, shell, browser,
keyboard, global mouse, external apps or user files. The fixture creates
a unique synthetic root and reads exactly the approved note through its
held Windows file handle. The Rust host independently authenticates
responses with distinct role keys and validates version/channel/role/sequence.
It enforces a native-side role allowlist, bounded frame size, canonical
printable-ASCII/integer JSON, response fields, deadline and sequence budget.
The mock review in these tests is not real human consent.

Actual negative tests prove read claimed before approval denied, one-shot
lease consumption, declined session, forbidden operation, forged role
authentication, replay, duplicate and oversized frames, incomplete-pipe
timeout reaping the exact child, and absence of raw fixture text or keys in
the audit. Test fixture logs have no external network attempts. Initial
real read failed because Windows Rust canonicalize returned a verbatim
DOS path; the fixture now converts only fixed-drive DOS spelling and rejects
UNC and device namespaces without weakening the broker's handle checks.
Unicode protocol support beyond the bounded fixture remains unimplemented.

## Reproduce (isolated only)

Use the official Rust 1.90.0 compiler and an exact verified dependency cache.
Set `CARGO_HOME` and `CARGO_TARGET_DIR` to a new workspace-only location,
and configure the trusted Visual Studio compiler for Windows. Set
`MEWPILOT_FIXTURE_PY` to the actual base Python executable,
`MEWPILOT_FIXTURE_PURELIB` to the trusted venv purelib, SOURCE to this
checkout, GUARD to the tested network guard, and RUNROOT to an empty disposable
test folder (use the full `MEWPILOT_FIXTURE_*` names). Then run:

    cargo test --locked --offline --target x86_64-pc-windows-msvc       --manifest-path apps/desktop/mewpilot-native-fixture/Cargo.toml       -- --nocapture --test-threads=1

Do not run this against an existing user workspace or start the normal app.
The fixture crate is cfg(test) only and grants no actual desktop permission.

## Further release gates

The dependency resolver directly reported existing pinned serde 1.0.229 as
yanked during fresh offline fixture resolution; retaining the exact original
lock demonstrated reproducibility but does not make that version appropriate
for a fresh release. Review official RustSec advisories and update the affected
locked family with regression tests before distribution. This is a confirmed
registry state, not an asserted CVE. Also review the existing Windows native
external-URL fallback that invokes cmd.exe; replace shell fallback with an
explicit safe native API or fail closed. Neither risk was exploited in this
test.

Next wire the compiled transport into a separately scoped, native-owned
permission centre with exact human review, emergency stop, and default off;
then test actual native chooser/pet/accessibility on each supported OS. No
production or unrestricted computer control yet.

Official references: https://rust-lang.github.io/rustup/environment-variables.html
; https://forge.rust-lang.org/infra/other-installation-methods.html
; https://v2.tauri.app/start/prerequisites/