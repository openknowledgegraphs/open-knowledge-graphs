# Jobs source-state recovery

After PR620 changed cached paths, December 11 run 48897721184 logged a cache
miss and saved a cache missing seven sources whose refresh timestamps survived.
December 10 artifact 48664103013 retains all seven. The reviewed file checksums
in jobs/curation/state-recovery-2026-12-10.json and current source timestamps must
match before restoration. No raw state is committed.

The workflow audits normalized source state before collection. Complete caches
need no download. Missing state triggers the pinned artifact restore. Unknown
sources, different freshness, corrupt existing files, missing/expired artifacts
or checksum mismatches stop collection. Existing files are never overwritten.
A valid empty snapshot counts as retained; timestamps and raw responses alone do
not. The exact September 17 recovery marker from PR78 is recognized as historical
metadata and remains unchanged in run.json.

This artifact is a bounded recovery bridge, not durable state storage. Following
a successful run, recovered state is saved in the current cache format. If that
cache is lost after artifact expiration, capture and review a new complete bundle;
do not bypass the audit. Public-repository caches/artifacts are not confidential.

Local verification recovered seven snapshots without changing run metadata or
public records. Migration transferred and restored 44 source snapshots, 571
public jobs and identity history byte-for-byte. Production refresh/publication
verification remains a separate step after merge.
