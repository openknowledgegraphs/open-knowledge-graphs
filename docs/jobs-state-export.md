# Jobs source-state export

`Export Jobs Source State` copies the collector's saved source state to private
storage. It never runs the collector and makes no requests to job sites. It runs
from `main` only: after each successful `Refresh Resources Software and Jobs` run,
daily at 09:47 UTC, and by hand.

The daily run covers what the first trigger does not: a refresh that stored a jobs
snapshot but failed elsewhere, and a jobs run started on its own.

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

The refresh that starts an export is not assumed to be that run. A refresh that
finds no effective change keeps the older snapshot, and its own cache then does not
belong to what is stored.

Exporting a snapshot again writes the same bytes to the same object name while the
code is unchanged. It still needs the original run's cache and artifact.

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

With none of these set, automatic runs skip with a notice and manual runs fail.
With some set, every run fails.

The build step also receives the Adzuna key and the Jooble key, to check that the
bundle does not contain their current values. If one is unset, the build warns and
continues without that comparison. Separately, and whatever the values are, it
checks for the authenticated address shapes the collector uses: a non-empty
`app_key` query parameter on `adzuna.com` or a subdomain, and `jooble.org/api/`
followed by a segment of at least 16 characters with a digit in it. A replaced key that appears outside those
shapes is not detected. If a content check fails, no bundle is written and the log
gives no further detail.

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

## Use a restored bundle with the collector

The collector also needs `jobs.json` and `jobs.ttl`, which are in the stored
snapshot and not in the bundle. Use the exact snapshot the bundle belongs to: its
commit is `producer.snapshotCommit` in `manifest.json`. Work in a fresh checkout
where `jobs/runtime` holds only `.gitignore`, because other files would be mixed
in with the restored state.

```bash
git fetch origin dataset-snapshots/jobs
mkdir /path/to/snapshot
git archive <snapshotCommit> snapshot.json data/jobs | tar -x -C /path/to/snapshot
python jobs/scripts/export_source_state.py restore --bundle state.tar.gz --sha256 <checksum> \
  --snapshot /path/to/snapshot/snapshot.json --destination /path/to/new-directory

for name in jobs.json jobs.ttl run.json identity-history.json; do
  cp "/path/to/snapshot/data/jobs/$name" jobs/runtime/
done
cp -R /path/to/new-directory/sources /path/to/new-directory/raw jobs/runtime/
python jobs/scripts/restore_source_state.py --runtime jobs/runtime
```

The last command should report an empty `missingSourceSnapshots` list. This
prepares a local checkout only. To give the state back to the refresh workflow,
use the next section.

## Recover the refresh workflow's state

The refresh starts from the stored snapshot and an Actions cache. If that cache is
lost, `Install Jobs Source State` makes a new one from a stored bundle. It runs by
hand, from `main` only. It never collects and does not change the stored snapshot.

1. Open the latest successful `Export Jobs Source State` run. In the log of its step
   `Store the bundle privately and check the stored copy`, copy the `object` and
   `sha256` values. The bundle must belong to the snapshot now at the
   head of `dataset-snapshots/jobs`; any other bundle is refused.
2. Run `Install Jobs Source State` with both values and `dry_run` on (the default).
   This does everything except save the cache, so it is also the restore rehearsal.
3. Run it again with `dry_run` off. The last check must pass: it asks for the cache
   the way the refresh does and requires the new one.
4. Start a new `Update KG Jobs Data` or refresh run. Do not repeat an old run: it
   looks first for the cache with its own run ID.

The install waits for a refresh or jobs run and makes later ones wait. It refuses to
start while a publication run is active; try again when that has finished. A
publication normally follows each refresh. A dry run takes the same locks, so it can
delay a refresh: avoid the nightly window, which opens at 06:17 UTC.

### If no bundle matches the head snapshot

This is possible for a short time after each refresh, until the export it starts has
finished. It lasts longer if that export fails, if the refresh stored a jobs snapshot
but failed elsewhere, or if a jobs run was started on its own; the daily export then
tries again. It is due at 09:47 UTC, but GitHub can start it hours late.

1. Run `Export Jobs Source State` by hand. It works only while the cache and the
   diagnostics artifact of the run that stored the head snapshot both exist. If it
   passes, use its new bundle in the steps above.
2. If it fails, leave collection stopped and tell the maintainers. Published jobs
   stay up.

Do not start refreshes to get past this. With no cache left, a refresh stops before
collecting: its old recovery file covers only a few sources, and only at the refresh
times it recorded. If an older cache is left, a refresh would use it, although it
does not belong to the stored snapshot.

After an install, the export keeps failing if the original run's cache is gone,
because the installed cache is not that run's. It works again after the next refresh
that stores a snapshot. Keep the bundle you installed until then.

### Why the refresh picks the installed cache

GitHub looks for the exact `key`, then for keys starting with it, then for keys
starting with `restore-keys`, taking the most recently created match. It searches
only caches from the same branch or the default branch, saved with the same paths
and compression
([reference](https://docs.github.com/en/actions/reference/workflows-and-actions/dependency-caching)).

- A new refresh asks for its own run ID, which no cache has yet, so it falls through
  to the newest key starting with `kg-jobs-private-last-good-main-`.
- The installed key is that prefix plus `restored-<run ID>-<attempt>`. It is created
  last, while no refresh can save another, so it is the newest. No run ID can match
  `restored-`, and the attempt keeps the key unique, because a saved key cannot be
  changed.
- The install runs on `main` with the same path list and runner type as the refresh.

Any later successful collection saves a newer cache and takes over, as usual.

## Sources removed from the registry

`run.json` keeps a removed source in `sourceRefreshes`, but the next refresh drops
its file from `sources/`. The export then stops and names that source as missing.
This is deliberate: the export cannot tell a removal from a loss.
