# PR 230 CI and related-regression review

30 December 2026, UK. The earlier PR 228 passed all 27 workflows and merged
at fe84e5f. PR 229 (ed30160) reintroduced the empty provider key crash and
added LAN routes and a Bandit warning. PR 230 (d7c4488) also added a Visual
Studio generate endpoint and collapsed the existing advanced controls; the
old browser smoke test tried to operate a hidden Format select.

## Corrections

- Restored the exact previously verified keyless/consent-aware CLI status
  logic. Checked intersections with the prior remediation: only cli.py and
  server.py were changed again in the two later PRs.
- Updated the exact router snapshot for six LAN routes and the one Visual
  Studio generation endpoint; no wildcard or removed assertion.
- Classified wildcard addresses for display with ipaddress, rather than
  suppressing the Bandit finding. Local mode no longer trusts forwarded
  client headers, hosted mode cannot enable phone pairing, and direct network
  peers must be in explicit private unicast ranges. Existing loopback-only
  operations and bearer/paired-cookie requirements remain.
- Fixed the pairing flow's inline script being blocked by the existing CSP,
  preserved hyphens in one-time URL tokens, restricted the unauthenticated
  public pairing asset to exactly one script, and pinned the existing segno
  dependency (1.6.6) with hashes. No other lock versions changed. Plain HTTP
  is clearly disclosed; private IP is not proof of same-Wi-Fi membership.
  Physical phone/router validation remains outstanding; no live network
  listener was exposed during local testing.
- Browser regressions now open real visible advanced sections, retaining all
  previous checks, and wait for the actual brand kit UI update. New UI checks
  cover real generated layers, Variation and declining multipage replacement.
- Generation cannot silently discard a multipage/unsaved design and ignores
  late responses if the canvas changed meanwhile. Single-page Undo history
  remains available. Invalid/out-of-range variation data returns 422 instead
  of a server exception and generation uses the existing expensive rate limit.
- Windows raster font discovery fell back to a 10-point face even at a
  requested size of 60. Added correct system font filenames and scalable
  fallback; tests assert actual glyph scaling rather than merely font class.

## Actual local verification

Windows, isolated checkout; locked dependencies installed with SHA-256
verification and system certificate validation. 286 focused tests passed
(5 Unix-only skips; 1 local Windows symlink test deselected because this
account lacks symlink privilege). A separate final 173-test Visual Studio
suite passed, including six invalid variation cases; 9 targeted final
font/rate-limit tests passed. These counts overlap, not cumulative.
Bandit 1.9.4 medium/high gate: exit 0. Desktop npm audit: zero reported
vulnerabilities. The local pip-audit process failed with OPENSSL_Applink;
hosted dependency audit remains required. No security or CI exclusions added.

Real headless Edge smoke run passed on the corrective candidate before
the font fix; it showed tiny fallback text. The final complete browser smoke run after the font
fix also passed, and captured visibly corrected text and grouped layers. Both screenshots
use the same synthetic prompt, not an AI-generated screenshot or real user
document. SHA-256:
- Before: 568568b4ca3cf406a0489399df08026ef958ec0750435709dba860b1078f1f76
- After: 9d81833d9259f546795e7dfc512d9467cb18f122f49cbdcadf112437623cab16

Hosted PR checks must pass on the new exact revision before merging. No
release, deployment, external AI provider call or live phone test was made.
