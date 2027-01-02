# MewPilot Stage 13 — typed read-only Git fixture inspection

The existing Developer Studio Git implementation uses fixed arguments and
blocks several repository command settings. However, Git itself can consult
configuration, filters, alternate stores and other helpers; checking a
mutable repo then spawning Git is not a proven sandbox. This prototype
therefore **does not run Git at all** in the MewPilot worker.

The separately opted-in host registers only one disposable synthetic
repository. Session and exact action approval are required. It reads bounded
known metadata (.git/config, HEAD, branch ref and SHA-1 v2 index) via checked
regular-file handles, parses the index checksum, and compares up to 16
tracked files (64 KiB each) to their indexed Git blob IDs. Exact metadata
and tracked-file identity are bound to the lease at approval, claim and
checkpoint. It returns tracked byte differences or missing files, not file
contents. All permission/audit digests remain SHA-256; SHA-1 is only Git's
object/legacy index format. The worker rejects unsafe local configuration,
includes/filters/commands, worktree pointers/alternates, non-stage-0 entries,
unsafe filenames, links/hardlinks, active locks and unsupported index
extensions. No credentials, remotes, hooks, arbitrary shell or network are
used. This is NOT full Git status: staged versus HEAD, untracked, mode
changes, packed refs, SHA-256 repositories, worktrees/submodules and general
repositories remain unsupported; HEAD/ref syntax is read, not commit object
provenance. No security guarantee against arbitrary same-user mutation or
a malicious filesystem; trusted local roots and future native sandboxing
are required.

The test fixture constructs actual Git-compatible objects and a valid index
without a stage/commit command. A pinned Git executable is optionally used
as a read-only independent status oracle on this disposable fixture only,
with no optional locks, hooks, global config or network. The test checks
repository and tracked-file hashes before and after. No real repo mutation.

## Future commit/push contract (not implemented)

- Use a separate exact typed commit operation after human review: approved
  repository identity, branch and HEAD, exact prospective staged files and
  full diff fingerprints, exact commit message, worktree/index snapshots;
  do not auto-stage or silently alter anything.
- Push is a separate approval, with verified repository/host, exact remote
  branch and commit SHA, destination visibility and non-force default.
  Reject stale refs, mismatches, arbitrary URL or commands; no model-held
  credentials. Native credential/authorization flow must remain outside
  planner and audit. Never hide hooks, signing or policy failures.
- Do not enable any mutation before native Tauri authority, isolation,
  recovery/stop and independent real platform acceptance. No existing
  general Developer Studio command runner may bypass the permission broker.
