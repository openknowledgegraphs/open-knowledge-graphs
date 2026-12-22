# Jobs source-state export

`Export Jobs Source State` copies the collector's saved source state to private
storage. It never runs the collector and makes no requests to job sites. It runs
daily and by hand, from `main` only.

## What a bundle holds

One `.tar.gz`, with `manifest.json` first:

- `sources/` and `raw/` from `jobs/runtime`;
- `run.json` and `identity-history.json` from the stored jobs snapshot.

The manifest records the schema version, the producing run, the snapshot ID, and
the SHA-256 and size of each file. For each source it records the refresh time,
the record count and whether a raw response was saved. A count of zero is a valid
saved result; a missing file is not. `nightly-run.json` is not included.

## How the run is chosen

Aggregator raw responses exist only in the Actions cache, and every successful
collection saves a cache, including dry runs. The newest cache is therefore not
evidence of what is stored. The export:

1. pins the head of `dataset-snapshots/jobs` and verifies the snapshot;
2. finds the one run attempt whose seal and store steps ran when that snapshot
   was created and committed;
3. takes the cache with that run's exact key and the run's diagnostics artifact,
   both created by the same attempt;
4. requires `run.json` to be identical in the artifact and the snapshot, and
   `sources/` and first-party `raw/` files to be identical in the cache and the
   artifact.

Any mismatch, missing source or missing piece of evidence stops the export.
Aggregator raw files have no second copy to compare with. They are tied to the
run by the cache key, its save time and the matching files beside them.

If this fails because the run's cache or artifact is gone, the next refresh that
stores a snapshot provides a new set. Do not substitute another run's cache. The
step names, cache key and cache paths used here must match `update-jobs.yml`;
tests check this.

## Setup

Repository secrets. The first step checks only whether each one is set; their
values go to the upload step alone:

| Secret | Value |
| --- | --- |
| `JOBS_STATE_S3_ENDPOINT` | `https://` address of the S3-compatible service, without a path |
| `JOBS_STATE_S3_BUCKET` | Name of a private bucket |
| `JOBS_STATE_S3_ACCESS_KEY_ID` | Access key ID |
| `JOBS_STATE_S3_SECRET_ACCESS_KEY` | Secret access key |

The credentials need only to write and read objects in that bucket. Object expiry
is a rule on the bucket, not part of this workflow.

With none of these set, scheduled runs skip with a notice and manual runs fail.
With some set, every run fails.

The build step also receives the collector's API credentials, only to check that
the bundle does not contain them. A key found in a file stops the export and
names the secret and the file. The Adzuna application ID is an identifier that a
response may repeat, so it is reported by name and does not stop the export.

After upload the object is read back in full and compared by SHA-256. The run log
shows the object name, size and checksum.

## Check or restore a bundle

```bash
python jobs/scripts/export_source_state.py verify --bundle state.tar.gz --sha256 <checksum>
python jobs/scripts/export_source_state.py restore --bundle state.tar.gz --sha256 <checksum> \
  --destination /path/to/new-directory
```

Add `--snapshot snapshot.json` to require a particular stored snapshot. Every file
is checked before anything is written. Links, unsafe paths, unlisted files and
repeated files are refused, and the destination must be new or empty.
