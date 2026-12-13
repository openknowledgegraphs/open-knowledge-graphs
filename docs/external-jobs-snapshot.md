# External jobs snapshot staging (issue #670)

Opt-in migration tooling; no production workflow calls it. The current OKG jobs
collector, schedules and publication remain authoritative.

Install requirements-jobs-contract.txt in addition to normal requirements. It
pins the shared kg-jobs validator to an immutable source commit, not moving main.
The producer contract and vocabulary ownership are described in
[KG Jobs contracts](https://github.com/openknowledgegraphs/kg-jobs/blob/main/migration/CONTRACTS.md).

Prepare a disposable staging tree containing the current assembled datasets,
shared vocabularies, classification review/correction stores and jobs publication
utilities. Prepare the normal pinned input directory with selection.json.
Do not use the source checkout or live publication directory as staging.

Run: python scripts/external_jobs_snapshot.py --request reviewed-request.json
--root /tmp/catalog-stage --pinned /tmp/pinned-inputs (on one line).

The request must pin producerRepository, ref, commit, code, snapshotId
and inputCatalog (commit, generationId, manifestSha256). Only the KG Jobs
repository and its jobs snapshot ref are accepted. Requests must be reviewed;
this command is not an unauthenticated notification endpoint.

Validation finishes before incoming records enter staging. The tool preserves
previous jobs/vocabulary context, reapplies OKG-owned shared classifications and
converts the collected schema 3 bundle into the normal validated schema 2 jobs
input. Previous resource/software selections stay unchanged. Producer and input
provenance are saved with the jobs selection and dataset. Normal dataset assembly
and publication verification must still run afterward. On any error, discard the
staging tree; do not publish partially projected output.

Tests cover tampering before mutation, immutable delivery/ancestry in the shared
package, stable IDs/first-seen history, previous classification context and normal
snapshot conversion. Existing review tests cover corrections and stale evidence.
Broader end-to-end review carryover and source-failure parity, operational state
migration, one-writer orchestration and rollback are cutover prerequisites. This
PR does not enable external collection or close #670.
