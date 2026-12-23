#!/usr/bin/env python3
"""Export, store, verify, restore and install the jobs collector's saved source state.

The stored jobs snapshot names no workflow run, and the newest Actions cache can
come from a dry run or from a run that stored nothing. So the export starts from
the stored snapshot, finds the one run whose seal and store steps produced it,
and takes that run's cache and diagnostics artifact by exact identity. The
contents must then agree before a bundle is written. See docs/jobs-state-export.md.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import gzip
import hashlib
import html
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from urllib.parse import quote, unquote, urlencode, urlsplit
import zipfile
import zlib

from source_state import RECOVERY_MARKERS, expected_sources, missing_sources

REPO_ROOT = Path(__file__).resolve().parents[2]
SCHEMA_VERSION = 1
KIND = 'okg-jobs-source-state'
MANIFEST = 'manifest.json'
RUN_FILES = ('identity-history.json', 'run.json')
STATE_FOLDERS = ('raw', 'sources')
STATE_FILE = re.compile(r'(?:raw|sources)/[A-Za-z0-9][A-Za-z0-9._-]*\.json')
MAX_MANIFEST_BYTES = 5 * 1024 * 1024
MAX_BUNDLE_BYTES = 2 * 1024 * 1024 * 1024

SNAPSHOT_REF = 'refs/heads/dataset-snapshots/jobs'
BRANCH = 'main'
# A called workflow carries its caller's run ID, so either file can own the run.
WORKFLOWS = ('refresh-catalog-data.yml', 'update-jobs.yml')
# These names and the cache key are pinned to update-jobs.yml by the tests.
ARTIFACT_STEP = 'Retain source diagnostics outside the public Pages artifact'
CACHE_STEP = 'Save last-good source evidence'
SEAL_STEP = 'Seal validated jobs snapshot'
STORE_STEP = 'Store immutable jobs output independently of publication'
CACHE_KEY = 'kg-jobs-private-last-good-{branch}-{run_id}'
ARTIFACT_NAME = 'first-party-diagnostics-{run_id}'
# Step times are whole seconds; cache and artifact times come from other hosts.
TOLERANCE = timedelta(seconds=5)
# A run can be repeated for 30 days and keeps its original creation time.
RUN_LOOKBACK = timedelta(days=35)

MIN_VALUE_LENGTH = 6
# A non-empty app_key query parameter on adzuna.com or a subdomain, and a
# jooble.org/api/ path whose segment looks generated. Other sites' app_key links
# and ordinary pages such as jooble.org/api/about do not match.
KEYED_QUERY = re.compile(r'(?<![A-Za-z0-9-])adzuna\.com(?::\d+)?(?:/[^?#\s"\'<>\\]*)?'
                         r'\?(?:[^#\s"\'<>\\]*&)?app_key=[^&#\s"\'<>\\]', re.I)
KEYED_PATH = re.compile(r'jooble\.org(?::443)?/api/(?=[A-Za-z_-]*[0-9])[A-Za-z0-9_-]{16,}', re.I)

STORAGE_ENV = ('JOBS_STATE_S3_ENDPOINT', 'JOBS_STATE_S3_BUCKET',
               'JOBS_STATE_S3_ACCESS_KEY_ID', 'JOBS_STATE_S3_SECRET_ACCESS_KEY')
OBJECT_PREFIX = 'jobs-source-state/v1/'
OBJECT_NAME = re.compile(re.escape(OBJECT_PREFIX) + r'[0-9TZ]+-[0-9a-f]{16}-run[0-9]+\.tar\.gz')


class StateError(RuntimeError):
    """The state cannot be exported, stored or restored safely."""


def sha256(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def json_bytes(value) -> bytes:
    return (json.dumps(value, indent=2, sort_keys=True) + '\n').encode()


def load_json(body: bytes, name: str):
    try:
        return json.loads(body)
    except ValueError:
        raise StateError(f'{name} is not valid JSON') from None


def timestamp(value: str) -> datetime:
    return datetime.fromisoformat(value.replace('Z', '+00:00'))


# --- Find the run that produced the stored snapshot ------------------------

def github_api(path: str):
    result = subprocess.run(['gh', 'api', path], capture_output=True)
    if result.returncode:
        raise StateError('GitHub API request failed: ' + path.split('?')[0])
    return json.loads(result.stdout)


def pages(api, path: str, field: str, **query):
    page = 1
    while True:
        rows = api(path + '?' + urlencode({**query, 'per_page': 100, 'page': page}))[field]
        yield from rows
        if len(rows) < 100:
            return
        page += 1


def completed_during(step: dict | None, moment: datetime) -> bool:
    return bool(step and step.get('conclusion') == 'success'
                and step.get('started_at') and step.get('completed_at')
                and timestamp(step['started_at']) - TOLERANCE <= moment
                <= timestamp(step['completed_at']) + TOLERANCE)


def one(rows: list, description: str):
    if len(rows) != 1:
        raise StateError(f'Expected exactly one {description}; found {len(rows)}')
    return rows[0]


def find_run(api, repository: str, created_at: str, committed_at: str) -> dict:
    """Return the run attempt, cache and artifact behind one stored snapshot."""
    created, committed = timestamp(created_at), timestamp(committed_at)
    base = f'repos/{repository}/actions'
    since = (created - RUN_LOOKBACK).astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    matches = []
    for workflow in WORKFLOWS:
        for run in pages(api, f'{base}/workflows/{workflow}/runs', 'workflow_runs',
                         branch=BRANCH, created='>=' + since):
            if (run['head_branch'] != BRANCH or timestamp(run['created_at']) > created
                    or (run['status'] == 'completed'
                        and timestamp(run['updated_at']) < created)):
                continue
            # Repeating only failed jobs lists a finished job again under each new
            # attempt with its original step times. That is still one execution.
            executions = {}
            for job in sorted(pages(api, f'{base}/runs/{run["id"]}/jobs', 'jobs', filter='all'),
                              key=lambda row: row['run_attempt']):
                steps = {step['name']: step for step in job.get('steps') or []}
                if (completed_during(steps.get(SEAL_STEP), created)
                        and completed_during(steps.get(STORE_STEP), committed)):
                    times = tuple((steps[name]['started_at'], steps[name]['completed_at'])
                                  for name in (SEAL_STEP, STORE_STEP))
                    executions.setdefault(times, (workflow, run, job, steps))
            matches.extend(executions.values())
    workflow, run, job, steps = one(matches, 'run that sealed and stored this snapshot')

    run_id = run['id']
    key = CACHE_KEY.format(branch=BRANCH, run_id=run_id)
    # The API filters by key prefix, so compare the whole key here.
    caches = [row for row in pages(api, f'{base}/caches', 'actions_caches',
                                   key=key, ref='refs/heads/' + BRANCH) if row['key'] == key]
    cache = one(caches, f'source-state cache for run {run_id}')
    if not completed_during(steps.get(CACHE_STEP), timestamp(cache['created_at'])):
        raise StateError(f'The cache for run {run_id} was not saved by the attempt that '
                         'stored the snapshot')
    name = ARTIFACT_NAME.format(run_id=run_id)
    artifact = one([row for row in pages(api, f'{base}/runs/{run_id}/artifacts', 'artifacts', name=name)
                    if row['name'] == name and not row['expired']
                    and completed_during(steps.get(ARTIFACT_STEP), timestamp(row['created_at']))],
                   f'unexpired diagnostics artifact from the storing attempt of run {run_id}')
    if not str(artifact.get('digest') or '').startswith('sha256:'):
        raise StateError('The diagnostics artifact has no recorded SHA-256')
    return {'repository': repository, 'workflow': workflow, 'runId': run_id,
            'runAttempt': job['run_attempt'], 'cacheKey': key,
            'artifactId': artifact['id'], 'artifactDigest': artifact['digest']}


def download_artifact(repository: str, record: dict, target: Path) -> None:
    with target.open('wb') as stream:
        result = subprocess.run(
            ['gh', 'api', f'repos/{repository}/actions/artifacts/{record["artifactId"]}/zip'],
            stdout=stream, stderr=subprocess.DEVNULL)
    if result.returncode:
        raise StateError('The diagnostics artifact could not be downloaded')
    if 'sha256:' + sha256_file(target) != record['artifactDigest']:
        raise StateError('The diagnostics artifact does not match its recorded SHA-256')


def pin_snapshot(target: Path) -> tuple[str, str, dict]:
    """Extract and verify the head of the stored jobs snapshot branch."""
    sys.path.insert(0, str(REPO_ROOT / 'scripts'))
    import dataset_snapshots as snapshots
    # A depth limit would truncate a full clone, so use one only where history is
    # already limited, as in the workflow's checkout.
    shallow = snapshots.git(REPO_ROOT, 'rev-parse', '--is-shallow-repository') == 'true'
    snapshots.git(REPO_ROOT, 'fetch', '--no-tags', *(['--depth=1'] if shallow else []),
                  'origin', SNAPSHOT_REF)
    commit = snapshots.git(REPO_ROOT, 'rev-parse', 'FETCH_HEAD')
    snapshots.extract(REPO_ROOT, commit, target)
    manifest = snapshots.verify(target, 'jobs')
    return commit, snapshots.git(REPO_ROOT, 'show', '-s', '--format=%cI', commit), manifest


def locate(repository: str, output: Path, *, download: bool = True, api=github_api) -> dict:
    """Pin the stored snapshot once, then identify and fetch its run's evidence."""
    output.mkdir(parents=True)
    commit, committed_at, manifest = pin_snapshot(output / 'snapshot')
    record = find_run(api, repository, manifest['createdAt'], committed_at)
    record['snapshotCommit'] = commit
    if download:
        download_artifact(repository, record, output / 'diagnostics.zip')
    (output / 'producer.json').write_bytes(json_bytes(record))
    return record


# --- Check that the pieces agree, then write one bundle --------------------

def read_state(directory: Path) -> dict[str, bytes]:
    """Read the restored cache; anything but plain source JSON is an error."""
    files = {}
    for folder in STATE_FOLDERS:
        root = Path(directory) / folder
        if root.is_symlink() or not root.is_dir():
            raise StateError(f'The restored cache has no {folder} directory')
        for path in sorted(root.iterdir()):
            relative = f'{folder}/{path.name}'
            if path.is_symlink() or not path.is_file() or not STATE_FILE.fullmatch(relative):
                raise StateError(f'Unexpected entry in the restored cache: {relative}')
            files[relative] = path.read_bytes()
    return files


def is_shared_evidence(name: str) -> bool:
    """Name state files that a run saves to both its cache and its artifact."""
    return bool(STATE_FILE.fullmatch(name)) and name.startswith(('sources/', 'raw/first-party-'))


def read_diagnostics(archive: Path) -> dict[str, bytes]:
    """Read only the comparison files; other artifact members stay unopened."""
    try:
        with zipfile.ZipFile(archive) as bundle:
            names = [name for name in bundle.namelist() if name == 'run.json' or is_shared_evidence(name)]
            if len(names) != len(set(names)):
                raise StateError('The diagnostics artifact repeats a file')
            return {name: bundle.read(name) for name in names}
    except (zipfile.BadZipFile, zlib.error, EOFError):
        raise StateError('The diagnostics artifact is unreadable') from None


def read_snapshot(directory: Path) -> tuple[dict, dict[str, bytes]]:
    manifest = load_json((Path(directory) / 'snapshot.json').read_bytes(), 'snapshot.json')
    files = {}
    for name in RUN_FILES:
        relative = 'data/jobs/' + name
        path = Path(directory) / relative
        if not path.is_file():
            raise StateError(f'The stored snapshot has no {name}')
        files[name] = path.read_bytes()
        if sha256(files[name]) != manifest['files'].get(relative):
            raise StateError(f'Stored snapshot checksum mismatch: {name}')
    return manifest, files


def check_same_run(state: dict, diagnostics: dict, run_files: dict) -> None:
    if diagnostics.get('run.json') != run_files['run.json']:
        raise StateError('run.json differs between the diagnostics artifact and the stored snapshot')
    cached = {name: body for name, body in state.items() if is_shared_evidence(name)}
    saved = {name: body for name, body in diagnostics.items() if name != 'run.json'}
    different = sorted(name for name in set(cached) | set(saved) if cached.get(name) != saved.get(name))
    if different:
        raise StateError('The cache and the diagnostics artifact are not from the same run: '
                         + ', '.join(different))


def describe_sources(files: dict[str, bytes]) -> dict[str, dict]:
    """Audit saved state against run.json and record what each source holds."""
    run = load_json(files['run.json'], 'run.json')
    history = run.get('sourceRefreshes') if isinstance(run, dict) else None
    if not isinstance(history, dict) or not history:
        raise StateError('run.json records no source refreshes')
    if not isinstance(load_json(files['identity-history.json'], 'identity-history.json'), dict):
        raise StateError('identity-history.json has an unexpected shape')
    with tempfile.TemporaryDirectory() as directory:
        runtime = Path(directory)
        (runtime / 'sources').mkdir()
        for name, body in files.items():
            if name == 'run.json' or name.startswith('sources/'):
                (runtime / name).write_bytes(body)
        missing = missing_sources(runtime)
    if missing:
        raise StateError('Missing or invalid saved state for: ' + ', '.join(missing))
    sources = {}
    names = {PurePosixPath(name).stem for name in files if name.startswith('sources/')}
    for key in sorted(names | expected_sources(history)):
        rows = load_json(files[f'sources/{key}.json'], f'sources/{key}.json')
        if not isinstance(rows, list) or not all(isinstance(row, dict) and row.get('id') for row in rows):
            raise StateError(f'Missing or invalid saved state for: {key}')
        has_raw = f'raw/{key}.json' in files
        if not has_raw and key in history and history[key] == run.get('retrievedAt'):
            raise StateError(f'Refreshed source has no raw response: {key}')
        sources[key] = {'refreshedAt': history.get(key), 'records': len(rows), 'raw': has_raw}
    for name in files:
        if name.startswith('raw/'):
            load_json(files[name], name)
    return sources


def decoded_forms(body: bytes):
    """Yield text as saved, then with JSON, HTML and URL escapes removed in turn."""
    text = body.decode('utf-8', 'replace')
    for _ in range(4):
        yield text
        plain = re.sub(r'\\+u00([0-7][0-9a-fA-F])', lambda match: chr(int(match[1], 16)), text)
        plain = html.unescape(re.sub(r'\\+/', '/', plain))
        # Test each layer: decoding a quoted value can end the address early.
        if plain != text:
            yield plain
        plain = unquote(plain)
        if plain == text:
            return
        text = plain


def has_request_address(body: bytes) -> bool:
    """Match the two authenticated address shapes built in live_sources.py."""
    lowered = body.lower()
    if b'adzuna' not in lowered and b'jooble' not in lowered:
        return False
    return any(KEYED_QUERY.search(text) or KEYED_PATH.search(text) for text in decoded_forms(body))


def passes_content_checks(files: dict[str, bytes], names: list[str]) -> bool:
    """Check configured values and request addresses without saying what matched."""
    forms = set()
    for name in names:
        value = os.environ.get(name, '').strip()
        if len(value) < MIN_VALUE_LENGTH:
            print(f'::warning::{name} is unset or too short, so its value is not checked.')
            continue
        forms |= {form.encode() for form in (value, quote(value, safe=''), json.dumps(value)[1:-1],
                                             json.dumps(value)[1:-1].replace('/', '\\/'))}
    return not any(has_request_address(body) or any(form in body for form in forms)
                   for body in files.values())


def write_bundle(files: dict[str, bytes], manifest: dict, output: Path) -> None:
    """Write a reproducible archive with the manifest first."""
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open('xb') as raw, gzip.GzipFile(filename='', fileobj=raw, mode='wb', mtime=0) as packed, \
            tarfile.open(fileobj=packed, mode='w') as archive:
        for name, body in [(MANIFEST, json_bytes(manifest)), *sorted(files.items())]:
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(body), 0o600
            archive.addfile(info, io.BytesIO(body))


def build(*, state: Path, diagnostics: Path, snapshot: Path, producer: dict, output: Path,
          check_env: list[str]) -> dict:
    files = read_state(state)
    snapshot_manifest, run_files = read_snapshot(snapshot)
    check_same_run(files, read_diagnostics(diagnostics), run_files)
    files.update(run_files)
    sources = describe_sources(files)
    history = json.loads(files['run.json'])['sourceRefreshes']
    manifest = {
        'schemaVersion': SCHEMA_VERSION,
        'kind': KIND,
        'producer': producer,
        'snapshotId': snapshot_manifest['snapshotId'],
        'snapshotCreatedAt': snapshot_manifest['createdAt'],
        'sources': sources,
        'recoveryMarkers': {key: value for key, value in history.items()
                            if RECOVERY_MARKERS.get(key) == value},
        'files': {name: {'sha256': sha256(body), 'size': len(body)}
                  for name, body in sorted(files.items())},
    }
    if not passes_content_checks({**files, MANIFEST: json_bytes(manifest)}, check_env):
        raise StateError('The bundle did not pass its content checks')
    for note, keys in (('no raw response', [k for k, row in sources.items() if not row['raw']]),
                       ('no recorded refresh', [k for k, row in sources.items() if not row['refreshedAt']])):
        if keys:
            print(f'::warning::Sources with {note}: {", ".join(keys)}')
    write_bundle(files, manifest, output)
    check_bundle(output)
    return manifest


# --- Verify and restore ----------------------------------------------------

def check_manifest(manifest) -> dict:
    if not isinstance(manifest, dict) or manifest.get('kind') != KIND:
        raise StateError('Not a jobs source-state bundle')
    if manifest.get('schemaVersion') != SCHEMA_VERSION:
        raise StateError('Unsupported bundle schema version')
    files = manifest.get('files')
    if not isinstance(files, dict) or not set(RUN_FILES) <= set(files):
        raise StateError('The bundle manifest is incomplete')
    for name, entry in files.items():
        if name not in RUN_FILES and not STATE_FILE.fullmatch(name):
            raise StateError(f'The bundle manifest lists an unsafe path: {name!r}')
        if (not isinstance(entry, dict) or type(entry.get('size')) is not int or entry['size'] < 0
                or not re.fullmatch(r'[0-9a-f]{64}', str(entry.get('sha256')))):
            raise StateError(f'The bundle manifest entry is invalid: {name}')
    if sum(entry['size'] for entry in files.values()) > MAX_BUNDLE_BYTES:
        raise StateError('The bundle is larger than the supported size')
    return manifest


def read_bundle(archive: Path) -> tuple[dict, dict[str, bytes]]:
    """Read every member under the manifest's limits before anything is written."""
    manifest, files = None, {}
    try:
        with tarfile.open(archive, 'r|gz') as bundle:
            for member in bundle:
                name = member.name
                if member.type not in (tarfile.REGTYPE, tarfile.AREGTYPE) or member.issparse():
                    raise StateError(f'Links and special entries are not allowed: {name!r}')
                if manifest is None:
                    if name != MANIFEST or member.size > MAX_MANIFEST_BYTES:
                        raise StateError('The bundle must start with its manifest')
                    manifest = check_manifest(load_json(bundle.extractfile(member).read(), MANIFEST))
                    continue
                if name not in manifest['files']:
                    raise StateError(f'The bundle holds an unlisted or unsafe path: {name!r}')
                if name in files:
                    raise StateError(f'The bundle repeats a file: {name}')
                expected = manifest['files'][name]
                if member.size != expected['size']:
                    raise StateError(f'Size mismatch: {name}')
                files[name] = bundle.extractfile(member).read()
                if sha256(files[name]) != expected['sha256']:
                    raise StateError(f'Checksum mismatch: {name}')
    except (tarfile.TarError, zlib.error, EOFError, gzip.BadGzipFile):
        raise StateError('The bundle is damaged or is not a gzip tar archive') from None
    if manifest is None:
        raise StateError('The bundle must start with its manifest')
    absent = sorted(set(manifest['files']) - set(files))
    if absent:
        raise StateError('The bundle lacks listed files: ' + ', '.join(absent))
    return manifest, files


def check_bundle(archive: Path, *, checksum: str | None = None,
                 snapshot: Path | None = None) -> tuple[dict, dict[str, bytes]]:
    if checksum and sha256_file(archive) != checksum:
        raise StateError('The bundle does not match the expected SHA-256')
    manifest, files = read_bundle(archive)
    if describe_sources(files) != manifest.get('sources'):
        raise StateError('The recorded source details do not match the bundled files')
    if snapshot:
        expected = load_json(Path(snapshot).read_bytes(), 'snapshot.json')
        if (manifest.get('snapshotId') != expected.get('snapshotId')
                or any(manifest['files'][name]['sha256'] != expected['files'].get('data/jobs/' + name)
                       for name in RUN_FILES)):
            raise StateError('The bundle belongs to a different snapshot')
    return manifest, files


def restore(archive: Path, destination: Path, **checks) -> dict:
    """Unpack a fully checked bundle into a new or empty directory."""
    destination = Path(destination)
    if destination.is_symlink() or (destination.exists() and
                                    (not destination.is_dir() or any(destination.iterdir()))):
        raise StateError('The destination must be a new or empty directory')
    manifest, files = check_bundle(archive, **checks)
    destination.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix='.jobs-state-', dir=destination.parent))
    try:
        for folder in STATE_FOLDERS:
            (stage / folder).mkdir()
        for name, body in {**files, MANIFEST: json_bytes(manifest)}.items():
            (stage / name).write_bytes(body)
            (stage / name).chmod(0o600)
        os.replace(stage, destination)
    finally:
        if stage.exists():
            shutil.rmtree(stage)
    return manifest


def check_head(archive: Path, *, checksum: str | None = None) -> dict:
    """Check a bundle against the stored snapshot branch as it is now."""
    with tempfile.TemporaryDirectory() as directory:
        pin_snapshot(Path(directory) / 'snapshot')
        return check_bundle(archive, checksum=checksum,
                            snapshot=Path(directory) / 'snapshot/snapshot.json')[0]


def install(archive: Path, runtime: Path, *, checksum: str) -> dict:
    """Put a bundle in the collector's runtime if it matches the stored snapshot's head."""
    runtime = Path(runtime)
    names = (*STATE_FOLDERS, 'run.json')
    if any((runtime / name).exists() or (runtime / name).is_symlink() for name in names):
        raise StateError('The runtime directory already holds collector state')
    with tempfile.TemporaryDirectory() as directory:
        snapshot, state = Path(directory) / 'snapshot', Path(directory) / 'state'
        pin_snapshot(snapshot)
        manifest = restore(archive, state, checksum=checksum, snapshot=snapshot / 'snapshot.json')
        for name in names:
            shutil.move(state / name, runtime / name)
    return manifest


# --- Private object storage ------------------------------------------------

def object_key(manifest: dict) -> str:
    created = re.sub(r'[^0-9TZ]', '', manifest['snapshotCreatedAt'])
    return f'{OBJECT_PREFIX}{created}-{manifest["snapshotId"][:16]}-run{manifest["producer"]["runId"]}.tar.gz'


def storage_settings() -> dict[str, str]:
    values = {name: os.environ.get(name, '').strip() for name in STORAGE_ENV}
    absent = [name for name, value in values.items() if not value]
    if absent:
        raise StateError('Storage is not configured; missing: ' + ', '.join(absent))
    endpoint = urlsplit(values['JOBS_STATE_S3_ENDPOINT'])
    if endpoint.scheme != 'https' or not endpoint.hostname or endpoint.path not in ('', '/'):
        raise StateError('JOBS_STATE_S3_ENDPOINT must be an https address without a path')
    return values


def s3(settings: dict, operation: str, *arguments: str) -> None:
    """Run one S3 request, reporting only the provider's error code."""
    env = {name: os.environ[name] for name in ('PATH', 'HOME', 'TMPDIR', 'LANG') if name in os.environ}
    env.update({
        'AWS_ACCESS_KEY_ID': settings['JOBS_STATE_S3_ACCESS_KEY_ID'],
        'AWS_SECRET_ACCESS_KEY': settings['JOBS_STATE_S3_SECRET_ACCESS_KEY'],
        'AWS_ENDPOINT_URL_S3': settings['JOBS_STATE_S3_ENDPOINT'],
        'AWS_DEFAULT_REGION': 'auto',
        # Optional checksum extensions vary between S3-compatible services.
        # The read-back comparison below checks the stored bytes instead.
        'AWS_REQUEST_CHECKSUM_CALCULATION': 'when_required',
        'AWS_RESPONSE_CHECKSUM_VALIDATION': 'when_required',
        'AWS_EC2_METADATA_DISABLED': 'true',
        'AWS_CONFIG_FILE': os.devnull,
        'AWS_SHARED_CREDENTIALS_FILE': os.devnull,
    })
    result = subprocess.run(
        ['aws', 's3api', operation, '--bucket', settings['JOBS_STATE_S3_BUCKET'], *arguments],
        env=env, capture_output=True, text=True)
    if result.returncode:
        code = re.search(r'An error occurred \(([A-Za-z0-9]+)\)', result.stderr)
        raise StateError(f'Storage {operation} failed ({code.group(1) if code else "no error code"})')


def upload(archive: Path) -> dict:
    """Store a checked bundle, then read it back and compare the bytes."""
    settings = storage_settings()
    manifest, _ = check_bundle(archive)
    checksum, key = sha256_file(archive), object_key(manifest)
    s3(settings, 'put-object', '--key', key, '--body', str(archive),
       '--content-type', 'application/gzip', '--metadata', 'sha256=' + checksum)
    with tempfile.TemporaryDirectory() as directory:
        copy = Path(directory) / 'readback.tar.gz'
        s3(settings, 'get-object', '--key', key, str(copy))
        if not copy.is_file() or sha256_file(copy) != checksum:
            raise StateError('The stored object does not match the uploaded bundle')
    return {'object': key, 'sha256': checksum, 'size': archive.stat().st_size}


def download(key: str, checksum: str, output: Path) -> dict:
    """Fetch one named object; keep it only if it is the intact bundle of that name."""
    if not OBJECT_NAME.fullmatch(key):
        raise StateError('Give the full object name shown in the export log')
    if not re.fullmatch(r'[0-9a-f]{64}', checksum):
        raise StateError('Give the 64-character SHA-256 shown in the export log')
    settings = storage_settings()
    with tempfile.TemporaryDirectory() as directory:
        copy = Path(directory) / 'bundle.tar.gz'
        s3(settings, 'get-object', '--key', key, str(copy))
        manifest, _ = check_bundle(copy, checksum=checksum)
        if object_key(manifest) != key:
            raise StateError('The stored object holds a bundle that belongs to another name')
        shutil.move(copy, output)
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest='command', required=True)
    command = commands.add_parser('locate', help='pin the stored snapshot and fetch its run evidence')
    command.add_argument('--repository', required=True)
    command.add_argument('--output', type=Path, required=True)
    command.add_argument('--github-output', type=Path)
    command.add_argument('--no-download', action='store_true', help='identify the run without fetching its artifact')
    command = commands.add_parser('build', help='compare the evidence and write a bundle')
    command.add_argument('--evidence', type=Path, required=True, help='directory written by locate')
    command.add_argument('--state', type=Path, required=True, help='directory holding restored sources/ and raw/')
    command.add_argument('--output', type=Path, required=True)
    command.add_argument('--check-env', action='append', default=[], metavar='NAME')
    command = commands.add_parser('upload', help='store a bundle and check the stored copy')
    command.add_argument('--bundle', type=Path, required=True)
    command = commands.add_parser('download', help='fetch and check one named stored bundle')
    command.add_argument('--object', required=True)
    command.add_argument('--sha256', required=True)
    command.add_argument('--output', type=Path, required=True)
    command = commands.add_parser('install', help='place a bundle in a runtime directory that holds no state')
    command.add_argument('--bundle', type=Path, required=True)
    command.add_argument('--sha256', required=True)
    command.add_argument('--runtime', type=Path, required=True)
    for name in ('verify', 'restore'):
        command = commands.add_parser(name, help=f'{name} a bundle')
        command.add_argument('--bundle', type=Path, required=True)
        command.add_argument('--sha256', help='expected SHA-256 of the bundle')
        command.add_argument('--snapshot', type=Path, help='snapshot.json the bundle must belong to')
        if name == 'restore':
            command.add_argument('--destination', type=Path, required=True)
        else:
            command.add_argument('--head', action='store_true', help='require the snapshot now at the branch head')
    args = parser.parse_args(argv)
    try:
        if args.command == 'locate':
            record = locate(args.repository, args.output, download=not args.no_download)
            if args.github_output:
                with args.github_output.open('a') as stream:
                    stream.write(f'cache_key={record["cacheKey"]}\n')
            print(json.dumps(record, sort_keys=True))
            return 0
        if args.command == 'upload':
            print(json.dumps(upload(args.bundle), sort_keys=True))
            return 0
        if args.command == 'build':
            manifest = build(
                state=args.state, diagnostics=args.evidence / 'diagnostics.zip',
                snapshot=args.evidence / 'snapshot',
                producer=load_json((args.evidence / 'producer.json').read_bytes(), 'producer.json'),
                output=args.output, check_env=args.check_env)
        elif args.command == 'download':
            manifest = download(args.object, args.sha256, args.output)
        elif args.command == 'install':
            manifest = install(args.bundle, args.runtime, checksum=args.sha256)
        elif args.command == 'verify' and args.head:
            manifest = check_head(args.bundle, checksum=args.sha256)
        elif args.command == 'verify':
            manifest, _ = check_bundle(args.bundle, checksum=args.sha256, snapshot=args.snapshot)
        else:
            manifest = restore(args.bundle, args.destination, checksum=args.sha256, snapshot=args.snapshot)
        print(json.dumps({'snapshotId': manifest['snapshotId'], 'runId': manifest['producer']['runId'],
                          'sources': len(manifest['sources']), 'files': len(manifest['files'])}, sort_keys=True))
    except (StateError, OSError, ValueError, KeyError, subprocess.CalledProcessError) as exc:
        detail = str(exc) if isinstance(exc, StateError) else type(exc).__name__
        print(f'::error::Jobs source-state {args.command} failed: {detail}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
