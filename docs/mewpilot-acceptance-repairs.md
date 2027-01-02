# Mewlith acceptance repairs (Stage 17)

## Director: verified decoded loudness

The wider Stage 16 run failed on its synthetic Director finishing chain at
`loudnorm_2pass.py`: -14.05 LUFS and -0.48 dBTP for the social preset
(-14 LUFS, -1 dBTP). The exact failing input reproduced identical output on the
original base. A separate complete base run passed; the problem is input-
dependent AAC peak overshoot, not a deterministic regression in MewPilot.

The normaliser now writes in a disposable private temporary directory on the
destination volume. It measures the decoded trial, retries from the original
with additional measured true-peak headroom (at most three attempts), and only
replaces the destination after the original strict loudness and peak tolerances
pass. Failed verification leaves an existing destination intact. It copies
video without re-encoding and does not relax QC. The exact failing input passed
on retry at -14.26 LUFS / -1.65 dBTP; original and resulting video packet
stream SHA-256 matched. The full Linux Director suite passed 32 tests with one
optional self-test skipped. No protected music, user recordings or real data
were used; only existing synthetic test tones and video fixtures.

## Managed-copy retention

Deleting a chat previously made its managed copies inaccessible through the
chat API but left catalog rows and blobs behind. This is now a deliberate
local retention workflow, not automatic destruction.

Enable both `MEWLITH_ARTIFACT_CATALOG_EXPERIMENTAL=1` and
`MEWLITH_MANAGED_RETENTION_EXPERIMENTAL=1` only in an isolated test instance.
Open Files → Managed chat copies. For an already deleted chat, inspect exact
retained managed file names, revision and exclusive-byte counts, shared blobs,
and pending cleanup. Cancel or explicitly select **Permanently remove managed
copies**. A one-use five-minute review binds the exact catalog state and
refuses changed reviews, active tasks and generating artifacts. Local session
authentication is mandatory; this is not a native human-presence boundary or a
model tool. Both flags are off by default.

The additive v2 catalog migration retains v1 data. An approved review commits a
scope tombstone and digest-specific cleanup queue before touching blobs. Foreign
keys remove only that scope's managed records and associated revisions/events.
The queue rechecks digest references under the existing SQLite write lock;
shared bytes are preserved, and substituted or unsafe files are left for retry.
Exact size/hash/identity is checked before unlink. A failure remains visibly
pending and a fresh review is required. Tombstones stop late capture into the
retired scope. Catalog orphan maintenance does not bypass the reviewed queue.

Workspace files, original exports, already-downloaded files, backups and other
chats are never selected by this cleanup. A native process that already holds a
copy may retain it, and deletion is not forensic erasure. The operation is
bounded; scopes above review limits or retirement cap fail closed. Same-user
filesystem races and native OS isolation remain release gates. Downgrading to a
v1-only build after v2 migration needs a documented migration/backup strategy.
No existing real-user files have been removed; all tests acted only on newly
created synthetic local data.

Tests cover disabled/unauthenticated/LAN access, live-scope refusal, exact
one-use review, expiry, explicit confirmation, stale revisions, active and
generating scopes, shared content, late producers, simulated cleanup failure,
retry, tampered same-size blob, v1 migration and source preservation.
`scripts/artifact_ui_fixture/run_retention.py` exercises actual Chromium UI:
inventory, exact review, cancel, removal and shared/original-byte preservation.

## Still gated

Production deployment, independent security review, native Tauri shell,
real device control/chooser/overlay and macOS testing. Neither this repair nor
the earlier browser companion creates unrestricted desktop access.
