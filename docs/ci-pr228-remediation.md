# PR 228 CI remediation — 30 December 2026

Reviewed the failed jobs for head `78f24cc4f381fb717c0284a04a7721beacf412cb` (CI workflow run 52785319947, security run 52785319978, mobile run 52785319998).

- **XML:** use the existing `defusedxml` dependency for workbook metadata, shared strings, worksheet streaming and editable Office parts, forbidding DTDs, entities and external references. Existing size and streaming bounds remain. Add UTF-16 declaration regressions because ASCII byte checks alone are insufficient.
- **Secret scanner:** the single Gitleaks finding was in a mocked Groq failure test, an explicitly fake credential-shaped literal. Replace the current fixture with a simple placeholder and document the *exact historical fingerprint* in `.gitleaksignore`; no rule, path or scanner is disabled. No live key was tested or displayed.
- **Install:** release 5.7.4 was already pinned in both installers, and the hosted Linux job downloaded/checksummed that wheel. Bring the Windows/Linux/macOS install assertions to the actual pinned release; retain install, settings, permissions and sign-in tests.
- **API and documents:** preserve the full route-order/count check including the new Mewlith Review and document-edit routers. Assert each evidence source's actual neutral label and use explicit UTF-8 in the Windows naming test. Provide a visible Advanced editor link from the simple Documents screen; browser smoke verifies the simple front door then exercises the previous advanced workflow and queue.
- **Visual:** compare all six theme/layout screenshots from the exact earlier hosted artifact `18254707947`, SHA-256 `b7f5962e8caef022c714f7b594bf423234df904db2a522369cfc7a28f46fb210`, with the committed images. Differences are the intentional generic report wording, composer labels, Doctor entry and 5.7.4 footer. Replace only the six reviewed theme/layout baselines using the actual hosted images. Preserve UI-kit baselines and pixel thresholds.

Local targeted tests: **181 passed** against the locked dependencies. The initial local run exposed a sandbox-only SOCKS proxy dependency issue in a mocked test; using no proxy environment for that local mocked run reproduced the CI configuration and passed. No live provider calls. Native/hosted acceptance still requires the fresh CI run; no claim of green until observed.

## Second hosted run — 30 December, 19:00 UK

Head `e9a2378ec3d5db8d1be2493237dc08d6c3998f4c` passed Security & Pipeline Guard, visual regression and the initial installer version assertion. Subsequent installer status call finally reached the existing crash: a declined/unset no-key public provider has an empty `env_keys` list. Display “consent required” instead of indexing it; test unset, declined and explicitly enabled consent on the real CLI with synthetic settings. The browser smoke suite then reached the old central-agent bridge expectation; navigate via the visible Advanced editor link and retain the exact authenticated bridge assertion (the ordinary Files screen remains simple). A newly reported moderate dependency advisory GHSA-p9q2-3w37-w9wr affected minimatch 11.0.10; pin 11.0.31 (same major) in the existing override and regenerate only the relevant lock entries. The actual audit returned zero vulnerabilities for the extension and Monaco, and extension lint/unit tests passed (9 tests). **186 focused Python tests passed**. The Intel Mac build compiled but `hdiutil` reported a busy disk-image resource; rerun the unmodified workflow at the new head. The mobile iOS job was still queued. No checks were skipped or weakened, no paid service configured, and no merge yet.

## Third CI pass: incomplete APT indexes (30 December 2026)

The second remediation passed 26 of 27 workflows after retrying the Maven
Central HTTP 429 failure. The V28 real scientific job failed twice during
Ubuntu package setup (job IDs 163500753451 and 163516077365). The 90-second
APT refresh stopped mid-download; the old helper accepted the partial
output and misreported r-base-core as absent. No scientific test was run
on those failed jobs.

The helper now refreshes only the selected signed Ubuntu source, requires
APT's strict error mode, omits translations, and allows a bounded 240-second
refresh. Any nonzero update status triggers the existing mirror fallback,
not a missing-package conclusion. No signatures, package checks, scientific
runtime tests or workflow gates were disabled.

Local verification: Git Bash syntax check passed and all four mocked
refresh-status cases (0, 100, 124, 137) behaved as expected; 83 Python
CI guardrail tests passed (5 Unix-only skips, 1 YAML-dependent test
deselected). The broader reliability tests could not run locally because
PyYAML was unavailable and its download failed TLS verification. TLS
verification was not disabled. Hosted validation remains pending.
