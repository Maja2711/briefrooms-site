# BRs — Git capacity oversight (stage 1)
Extends existing Automation Health Audit, without a new agent or changes
to CT-01/IN-01, TR-03, LE-08 or Release Coordinator authority.
## Contract
- On main: hourly and manual observation plus pushes to existing audit
  paths. PRs run read-only tests only, never newsroom recovery.
- Verify exact observation SHA. GitHub Git Trees API returns blob sizes
  without reading their content; truncation, identity mismatch or API
  error fails the observation rather than pretending health. Coverage
  includes tracked Git files, not LFS storage, databases, API quotas,
  Actions quotas or liveness.
- Limit 100 MiB; levels 60% watch, 75% warning, 85% repair, 95% critical.
  Time-to-limit estimation uses the largest positive growth rate between
  the exact head and available snapshots about 1/7 days earlier; ETA
  <=72h raises warning, <=24h repair. Linear estimate, not a guarantee.
  A missing baseline path or nonpositive growth has no ETA.
- Separate hosted runner, same SHA and run/attempt, recomputes findings
  via GitHub API and requires identical JSON. Separate execution, not
  independent implementation or formal Meta-RSI review.
- One open incident on warning/repair/critical; a path/severity fingerprint
  limits repeated writes. Close only after verified below warning with
  historical baseline and exact current main SHA. If main moved before
  creation/update, allow one additional observation of the new SHA with
  identical risk fingerprint. Further movement or fingerprint change
  withholds mutation, retains artifact and fails visibly. Recovery of capacity
  does not prove recovery of any engine.
- No file mutation, workflow dispatch, PR, merge, strategy, history or
  deployment authority. Verifier has contents:read and issues:write only.
  Report contains a diagnostic plan, not generated repair code.
- The 104850931-byte EUR/USD ledger is reproduced as a local regression
  case. Neither serialization changes nor ledger segmentation belong
  in this PR. No claim of SUCCESS_PROVEN.
## Next stages
Separate reviewed TR-03 contract to migrate writers/readers, append-only,
IDs/hashes/manifests, concurrency, validation and rollback.
Extending Self-Healing beyond newsroom and Meta-RSI needs separate
governance and independent review; release allowlist remains unchanged.
After merge verify real main run IDs, artifacts and issue deduplication;
CI is not production evidence. Rollback: normal reviewed PR reverting
monitoring, without modifying data or trading permissions.
