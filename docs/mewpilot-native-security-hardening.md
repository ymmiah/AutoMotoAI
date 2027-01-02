# Mewlith | Native security hardening and Linux private IPC

**Stage 19 — 2 January 2027. Experimental test candidate, not a release.**

## Verified outcome

| Actual check | Before | After |
|---|---:|---:|
| RustSec native Cargo.lock vulnerability matches | 7 | 0 |
| Unmaintained warnings | 5 | 5 |
| Unsoundness warnings | 1 | 1 |
| Serde-family yanked locked versions | 3 | 0 |
| Windows native test suite | — | 28 passed |
| Native private IPC, Windows | 8 passed | 8 passed |
| Native private IPC, Linux | not tested | 7 passed |
| Patched Linux D-Bus dependency compatibility | not tested | compiled |

The matches are advisory-to-lockfile findings; they are not seven confirmed
exploits or unique CVEs. Advisory database commit
4aa6f0f063d6bc82de71ffb96c2e6ac5477029e2, RustSec cargo-audit 0.23.0 official
asset SHA-256 aafeb61206730029601a72e669a12231f8674427e6248d02f6cb382cb36d56b4.
The same database and scanner were used locally before and after without
suppressions. Raw JSON results are preserved. A zero count is scoped to that
database snapshot and lockfile, not a whole-product penetration test.

## Exact advisory remediation

| Advisory | Locked vulnerable version | Fixed version | Other identifier |
|---|---|---|---|
| RUSTSEC-2026-0649 | serde_json 1.0.154 | 1.0.157 | No CVE supplied |
| RUSTSEC-2026-0650 | serde_json 1.0.154 | 1.0.157 | No CVE supplied |
| RUSTSEC-2026-0659 | serde_json 1.0.154 | 1.0.157 | No CVE supplied |
| RUSTSEC-2026-0724 | zbus 5.19.0 | 5.19.3 | GHSA-pw6x-mf6v-82h4 |
| RUSTSEC-2026-0740 | zbus 5.19.0 | 5.19.3 | GHSA-v9rf-3vmw-55xv |
| RUSTSEC-2026-0752 | zbus 5.19.0 | 5.19.3 | GHSA-jpqc-cvpm-8cx4 |
| RUSTSEC-2026-0741 | zvariant 5.15.1 | 5.15.2 | GHSA-v9rf-3vmw-55xv |

Official advisory source: https://rustsec.org/advisories/ and the pinned
https://github.com/RustSec/advisory-db repository. The registry explicitly
reported serde, serde_core and serde_derive 1.0.229 yanked; 1.0.230 is
non-yanked and Rust 1.71 compatible. This is a separate registry finding,
not an additional CVE. The root lock changed precisely eight packages:
serde, serde_core, serde_derive, serde_json, zbus, zbus_macros, zvariant and
zvariant_utils (4.2.0 → 4.2.2, because zvariant 5.15.2 requires ^4.2.1).
All other package versions/checksums remained identical. Standalone fixture
lock changed the four Serde packages. Verified metadata is in the evidence.

## URL launcher

Removed the custom native fallback to cmd.exe and other process launches.
Validated HTTP, HTTPS and mailto URLs now pass once to the existing Tauri
opener (Windows ShellExecute feature), with a fixed failure message. The
failed-open log omits raw URL/query and OS error detail. No real URL was
opened, no injection payload executed, and no new webview capability
was granted. Two inert URL regression tests passed inside the actual
native test harness, followed by all 28 native unit tests.

## Cross-platform evidence

Windows: locked, offline Rust1.90/MSVC debug build linked, 28,315,136 bytes,
SHA-256 7ce77da822b5dd8c92fab953ce147f1ba416b46ea8e3dbadc7228fa3032e9795.
Never launched, installed, signed or published. The 28 native unit tests
passed with isolated temporary home, and all 8 actual guarded Rust/Python
private IPC tests passed.

Linux: official Rust1.90 components verified against the same release
manifest and assembled in the disposable cloud workspace; compiler
hello-world passed. The exact candidate code and same locked fixture
dependencies passed all seven applicable native Rust/Python private IPC
checks (Windows-only DOS path test does not compile on Linux). The D-Bus
compatibility check compiled both patched zbus and zvariant with 85 exact
locked registry packages, without accessing a real D-Bus service. Native
Tauri GUI is still uncompiled on Linux (GTK3/WebKitGTK4.1/libsoup3 dev
missing); no native macOS machine present.

## Still open

- Informational maintenance warnings: chrono RUSTSEC-2026-0543,
  proc-macro-error RUSTSEC-2024-0370, zbus_names RUSTSEC-2026-0371,
  zvariant RUSTSEC-2026-0370, zvariant_derive RUSTSEC-2026-0372.
- Unsoundness warning: glib 0.18.5, RUSTSEC-2024-0429; advisory fixed
  >=0.20.0, but the existing GTK stack uses the older incompatible family.
  Track a supported upstream-compatible migration before production Linux
  release; do not ignore or force an incompatible major-family change.
- Native permission/consent window must be connected to the separately
  authenticated private worker; test-only Rust approvals are not real
  human consent. No native user control is enabled. Native GUI, chooser,
  overlay and macOS acceptance remain open.
- No GitHub publication, production install, system dependency changes,
  actual app launch or user-file access.

Candidate code tested identically on Windows/Linux:
stage19-native-hardening-candidate.patch
SHA-256 88272caa4aacecd1ec90e830195ba8b294cc686c0dbbcbc046a60544400f076c.
The final documentation patch adds only this report to those tested bytes.