"""Offline tests with made-up data: no network, real credentials or run files."""
import gzip
import io
import json
import os
from pathlib import Path
import re
import sys
import tarfile
from urllib.parse import quote
import zipfile

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'jobs/scripts'))
import export_source_state as state  # noqa: E402

WORKFLOWS = ROOT / '.github/workflows'
RUN_AT = '2030-01-02T06:00:00Z'
CREATED, COMMITTED = '2030-01-02T06:10:03Z', '2030-01-02T06:10:12Z'
REPOSITORY = 'example/repository'
FAKE_KEYS = {'FAKE_PRIVATE_KEY': 'made-up/private+value'}
STORAGE = {'JOBS_STATE_S3_ENDPOINT': 'https://storage.example.invalid', 'JOBS_STATE_S3_BUCKET': 'example-bucket',
           'JOBS_STATE_S3_ACCESS_KEY_ID': 'made-up-access', 'JOBS_STATE_S3_SECRET_ACCESS_KEY': 'made-up-secret'}


# --- Finding the producing run ---------------------------------------------

def step(name, start, end, conclusion='success'):
    return {'name': name, 'conclusion': conclusion,
            'started_at': f'2030-01-02T06:{start}Z', 'completed_at': f'2030-01-02T06:{end}Z'}


def job(run_id, attempt=1, *, dry=False, base=10):
    done = 'skipped' if dry else 'success'
    return {'run_attempt': attempt, 'steps': [
        step(state.ARTIFACT_STEP, f'{base - 1:02}:50', f'{base - 1:02}:55'),
        step(state.CACHE_STEP, f'{base - 1:02}:55', f'{base - 1:02}:58'),
        step(state.SEAL_STEP, f'{base:02}:02', f'{base:02}:09', done),
        step(state.STORE_STEP, f'{base:02}:09', f'{base:02}:20', done)]}


class FakeGitHub:
    """Answer the read-only listing calls from in-memory rows."""

    def __init__(self):
        self.runs = {name: [] for name in state.WORKFLOWS}
        self.jobs, self.caches, self.artifacts = {}, [], []

    def add(self, run_id, workflow='refresh-catalog-data.yml', *, jobs=None, base=10):
        self.runs[workflow].append({
            'id': run_id, 'head_branch': 'main', 'status': 'completed',
            'created_at': '2030-01-02T05:59:00Z', 'updated_at': '2030-01-02T07:00:00Z'})
        self.jobs[run_id] = jobs or [job(run_id, base=base)]
        self.caches.append({'key': state.CACHE_KEY.format(branch='main', run_id=run_id),
                            'created_at': f'2030-01-02T06:{base - 1:02}:58.4Z'})
        self.artifacts.append({'id': run_id * 10, 'name': state.ARTIFACT_NAME.format(run_id=run_id),
                               'expired': False, 'digest': 'sha256:' + '0' * 64,
                               'created_at': f'2030-01-02T06:{base - 1:02}:55Z'})

    def __call__(self, path):
        path = path.split('?')[0]
        for workflow, runs in self.runs.items():
            if path.endswith(f'/workflows/{workflow}/runs'):
                return {'workflow_runs': runs}
        if path.endswith('/jobs'):
            return {'jobs': self.jobs[int(path.split('/')[-2])]}
        if path.endswith('/caches'):
            return {'actions_caches': self.caches}
        return {'artifacts': self.artifacts}


def find(api):
    return state.find_run(api, REPOSITORY, CREATED, COMMITTED)


@pytest.mark.parametrize('workflow', state.WORKFLOWS)
def test_finds_the_storing_run_and_ignores_a_newer_dry_run(workflow):
    api = FakeGitHub()
    api.add(1001, workflow)
    api.add(1002, 'update-jobs.yml', jobs=[job(1002, dry=True)])
    record = find(api)
    assert (record['runId'], record['workflow']) == (1001, workflow)
    assert record['cacheKey'] == 'kg-jobs-private-last-good-main-1001'
    assert record['artifactId'] == 10010


def test_a_dry_run_cache_alone_is_never_used():
    api = FakeGitHub()
    api.add(1002, jobs=[job(1002, dry=True)])
    with pytest.raises(state.StateError, match='found 0'):
        find(api)


def test_a_run_that_stored_at_another_time_is_not_used():
    api = FakeGitHub()
    api.add(1001, base=40)
    with pytest.raises(state.StateError, match='found 0'):
        find(api)


def test_the_storing_run_is_chosen_whichever_refresh_started_the_export():
    api = FakeGitHub()
    api.add(1001)
    assert find(api)['runId'] == 1001
    # A later successful refresh found no effective change and kept the snapshot.
    api.add(1002, base=40)
    record = find(api)
    assert (record['runId'], record['cacheKey']) == (1001, 'kg-jobs-private-last-good-main-1001')


def test_two_candidate_runs_are_ambiguous():
    api = FakeGitHub()
    api.add(1001)
    api.add(1002, 'update-jobs.yml')
    with pytest.raises(state.StateError, match='found 2'):
        find(api)


def test_a_repeated_run_does_not_pair_its_first_cache_with_a_later_snapshot():
    api = FakeGitHub()
    api.add(1001, jobs=[job(1001, 1, dry=True, base=5), job(1001, 2)])
    assert find(api)['runAttempt'] == 2
    api.caches[0]['created_at'] = '2030-01-02T06:04:58Z'  # the first attempt's cache was kept
    with pytest.raises(state.StateError, match='was not saved by the attempt'):
        find(api)


def test_repeating_other_failed_jobs_still_counts_as_one_execution():
    api = FakeGitHub()
    api.add(1001, jobs=[job(1001, 3), job(1001, 1), job(1001, 2)])
    assert find(api)['runAttempt'] == 1


@pytest.mark.parametrize('change', ['no-cache', 'prefix-only', 'expired', 'old-artifact'])
def test_missing_run_evidence_stops_the_export(change):
    api = FakeGitHub()
    api.add(1001)
    if change == 'no-cache':
        api.caches.clear()
    if change == 'prefix-only':
        api.caches[0]['key'] += '9'
    if change == 'expired':
        api.artifacts[0]['expired'] = True
    if change == 'old-artifact':
        api.artifacts[0]['created_at'] = '2030-01-02T06:00:00Z'
    with pytest.raises(state.StateError):
        find(api)


@pytest.mark.parametrize('shallow', ['true', 'false'])
def test_locate_pins_one_commit_and_never_truncates_a_full_clone(tmp_path, monkeypatch, shallow):
    sys.path.insert(0, str(ROOT / 'scripts'))
    import dataset_snapshots as snapshots
    calls = []

    def git(repository, *arguments):
        calls.append(arguments)
        return {'--is-shallow-repository': shallow, 'FETCH_HEAD': 'c' * 40}.get(arguments[-1], COMMITTED)
    monkeypatch.setattr(snapshots, 'git', git)
    monkeypatch.setattr(snapshots, 'extract', lambda repository, commit, target: calls.append(('extract', commit)))
    monkeypatch.setattr(snapshots, 'verify', lambda root, dataset: {'createdAt': CREATED})
    api = FakeGitHub()
    api.add(1001)
    record = state.locate(REPOSITORY, tmp_path / 'evidence', download=False, api=api)
    fetch = next(call for call in calls if call[0] == 'fetch')
    assert ('--depth=1' in fetch) == (shallow == 'true')
    assert ('extract', 'c' * 40) in calls
    assert record['snapshotCommit'] == 'c' * 40
    assert json.loads((tmp_path / 'evidence/producer.json').read_text()) == record


def test_promotion_keeps_run_files_byte_for_byte(tmp_path):
    """The artifact and snapshot copies of run.json are compared as bytes."""
    from promote_jobs_snapshot import promote
    runtime = tmp_path / 'runtime'
    runtime.mkdir()
    bodies = {'jobs.json': b'[ ]', 'jobs.ttl': b'# made up', 'run.json': b'{"b": 1,  "a": "\\u00e9"}',
              'identity-history.json': b'{ "records": {} }'}
    for name, body in bodies.items():
        (runtime / name).write_bytes(body)
    promote(runtime, tmp_path / 'data/jobs')
    assert {name: (tmp_path / 'data/jobs' / name).read_bytes() for name in bodies} == bodies


# --- Building a bundle -----------------------------------------------------

def dump(value):
    return json.dumps(value).encode()


@pytest.fixture
def case(tmp_path, monkeypatch):
    """Made-up state: one aggregator, one first-party and one retained source."""
    files = {
        'sources/agg.json': dump([{'id': 'a1'}]),
        'sources/first-party-one.json': dump([]),
        'sources/first-party-old.json': dump([{'id': 'o1'}]),
        'raw/agg.json': dump({'results': ['a1']}),
        'raw/first-party-one.json': dump({'listing': []}),
    }
    run = dump({'retrievedAt': RUN_AT, 'sourceRefreshes': {
        'agg': RUN_AT, 'first-party-one': RUN_AT, 'first-party-old': '2029-12-30T06:00:00Z',
        **state.RECOVERY_MARKERS}})
    history = dump({'records': {}})
    runtime, snapshot = tmp_path / 'runtime', tmp_path / 'snapshot'
    for name, body in files.items():
        (runtime / name).parent.mkdir(parents=True, exist_ok=True)
        (runtime / name).write_bytes(body)
    data = snapshot / 'data/jobs'
    data.mkdir(parents=True)
    (data / 'run.json').write_bytes(run)
    (data / 'identity-history.json').write_bytes(history)
    (snapshot / 'snapshot.json').write_bytes(dump({
        'snapshotId': 'ab' * 32, 'createdAt': CREATED,
        'files': {'data/jobs/run.json': state.sha256(run),
                  'data/jobs/identity-history.json': state.sha256(history)}}))
    for name, value in FAKE_KEYS.items():
        monkeypatch.setenv(name, value)

    class Case:
        output, archive = tmp_path / 'out/bundle.tar.gz', tmp_path / 'diagnostics.zip'

        def save_artifact(self, changes=None):
            members = {name: body for name, body in files.items() if state.is_shared_evidence(name)}
            members |= {'run.json': run, 'nightly-run.json': b'{"not": "read"}', **(changes or {})}
            with zipfile.ZipFile(self.archive, 'w') as archive:
                for name, body in members.items():
                    archive.writestr(name, body)

        def build(self, output=None):
            return state.build(state=runtime, diagnostics=self.archive, snapshot=snapshot,
                               producer={'runId': 1001}, output=output or self.output,
                               check_env=['FAKE_PRIVATE_KEY'])

    result = Case()
    result.runtime, result.snapshot = runtime, snapshot
    result.save_artifact()
    return result


def test_matching_state_makes_a_complete_repeatable_bundle(case, tmp_path):
    manifest = case.build()
    assert manifest['schemaVersion'] == 1
    assert manifest['producer']['runId'] == 1001
    assert manifest['snapshotId'] == 'ab' * 32
    assert manifest['sources'] == {
        'agg': {'refreshedAt': RUN_AT, 'records': 1, 'raw': True},
        'first-party-one': {'refreshedAt': RUN_AT, 'records': 0, 'raw': True},
        'first-party-old': {'refreshedAt': '2029-12-30T06:00:00Z', 'records': 1, 'raw': False}}
    assert manifest['recoveryMarkers'] == state.RECOVERY_MARKERS
    assert {'raw/agg.json', 'run.json', 'identity-history.json'} <= set(manifest['files'])
    assert not any('nightly' in name for name in manifest['files'])

    case.build(tmp_path / 'again.tar.gz')
    assert (tmp_path / 'again.tar.gz').read_bytes() == case.output.read_bytes()

    restored = tmp_path / 'restored'
    state.restore(case.output, restored, checksum=state.sha256_file(case.output),
                  snapshot=case.snapshot / 'snapshot.json')
    for name, entry in manifest['files'].items():
        assert state.sha256((restored / name).read_bytes()) == entry['sha256']
    assert (restored / 'raw/agg.json').read_bytes() == (case.runtime / 'raw/agg.json').read_bytes()
    with pytest.raises(state.StateError, match='new or empty'):
        state.restore(case.output, restored)


@pytest.mark.parametrize('name', ['run.json', 'sources/agg.json', 'raw/first-party-one.json', 'sources/extra.json'])
def test_files_from_a_different_run_are_refused(case, name):
    case.save_artifact({name: b'[ ]'})
    with pytest.raises(state.StateError, match='differs between|not from the same run'):
        case.build()
    assert not case.output.exists()


def test_a_missing_source_is_named_even_when_both_copies_lack_it(case):
    (case.runtime / 'sources/first-party-old.json').unlink()
    with zipfile.ZipFile(case.archive) as archive:
        members = {name: archive.read(name) for name in archive.namelist() if name != 'sources/first-party-old.json'}
    with zipfile.ZipFile(case.archive, 'w') as archive:
        for name, body in members.items():
            archive.writestr(name, body)
    with pytest.raises(state.StateError, match='first-party-old'):
        case.build()


def test_a_refreshed_source_without_its_raw_response_is_named(case):
    (case.runtime / 'raw/agg.json').unlink()
    with pytest.raises(state.StateError, match='no raw response: agg'):
        case.build()


def test_links_in_the_restored_cache_are_refused(case):
    (case.runtime / 'raw/linked.json').symlink_to(case.runtime / 'raw/agg.json')
    with pytest.raises(state.StateError, match='Unexpected entry'):
        case.build()


FAKE_PATH_KEY = '00000000-aaaa-1111-bbbb-222222222222'
FAKE_QUERY = 'https://api.adzuna.com/v1/api/jobs/us/search/1?app_id=fake&app_key=fakevalue&what=x'
FAKE_SITE_QUERY = 'https://www.adzuna.com/details/1?what=%22made+up%22&app_key=fakevalue'
FAKE_PATH = 'https://jooble.org/api/' + FAKE_PATH_KEY


@pytest.mark.parametrize('body', [
    b'"made-up/private+value"', b'"made-up%2Fprivate%2Bvalue"', b'"made-up\\/private+value"',
    *(form.encode() for address in (
        FAKE_QUERY, FAKE_SITE_QUERY, 'https://adzuna.com?app_key=fakevalue', FAKE_PATH) for form in (
        json.dumps(address),
        json.dumps('https://example.invalid/?next=' + quote(address, safe='')),
        json.dumps('https://example.invalid/?next=' + quote(quote(address, safe=''), safe='')),
        json.dumps(address).replace('/', '\\/').replace('&', '\\u0026'),
        json.dumps(json.dumps(address).replace('/', '\\/').replace('&', '\\u0026')),
        json.dumps('<a href="' + address.replace('&', '&amp;') + '">')))])
def test_a_failed_content_check_gives_no_detail(case, capsys, body):
    (case.runtime / 'raw/agg.json').write_bytes(b'{"value": ' + body + b'}')
    with pytest.raises(state.StateError) as error:
        case.build()
    assert str(error.value) == 'The bundle did not pass its content checks'
    output = capsys.readouterr()
    assert output.out + output.err == ''
    assert not case.output.exists()


@pytest.mark.parametrize('text', [
    'https://jooble.org/api/about', 'https://jooble.org/api/', 'https://jooble.org/api/documentation-overview',
    'https://jooble.org/desc/1234567890123456789', 'https://api.adzuna.com/search?app_key=&what=x',
    'https://api.adzuna.com/search?app_key=', 'https://api.adzuna.com/search?my_app_key=value',
    'https://employer.example.invalid/jobs?app_key=value', 'https://notadzuna.com/?app_key=value',
    'https://adzuna.com.example.invalid/?app_key=value',
    'https://employer.example.invalid/?app_key=value&from=https://www.adzuna.com/details/1',
    'https://www.adzuna.com/details/1?a=b https://employer.example.invalid/?app_key=value'])
def test_ordinary_links_pass_the_content_check(case, text):
    for body in (json.dumps(text), json.dumps(text).replace('/', '\\/').replace('&', '\\u0026'),
                 json.dumps(quote(text, safe=''))):
        (case.runtime / 'raw/agg.json').write_bytes(b'{"value": ' + body.encode() + b'}')
        case.build()
        case.output.unlink()


@pytest.mark.parametrize('value', [None, '', 'abc'])
def test_an_unset_value_warns_but_other_checks_still_apply(case, monkeypatch, capsys, value):
    if value is None:
        monkeypatch.delenv('FAKE_PRIVATE_KEY')
    else:
        monkeypatch.setenv('FAKE_PRIVATE_KEY', value)
    case.build()
    assert '::warning::FAKE_PRIVATE_KEY is unset or too short' in capsys.readouterr().out
    case.output.unlink()
    (case.runtime / 'raw/agg.json').write_bytes(dump({'url': FAKE_PATH}))
    with pytest.raises(state.StateError, match='content checks'):
        case.build()


@pytest.mark.parametrize('error', [ValueError('private detail'), KeyError('private detail')])
def test_unexpected_errors_print_only_their_type(tmp_path, monkeypatch, capsys, error):
    def fail(*arguments, **options):
        raise error
    monkeypatch.setattr(state, 'check_bundle', fail)
    assert state.main(['verify', '--bundle', str(tmp_path / 'any')]) == 1
    output = capsys.readouterr()
    assert output.err.strip().endswith('verify failed: ' + type(error).__name__)
    assert 'private detail' not in output.out + output.err


def test_an_artifact_with_the_wrong_checksum_is_refused(tmp_path, monkeypatch):
    def run(arguments, stdout, stderr):
        stdout.write(b'other bytes')
        return type('Result', (), {'returncode': 0})()
    monkeypatch.setattr(state.subprocess, 'run', run)
    with pytest.raises(state.StateError, match='recorded SHA-256'):
        state.download_artifact(REPOSITORY, {'artifactId': 1, 'artifactDigest': 'sha256:' + '0' * 64},
                                tmp_path / 'diagnostics.zip')


# --- Verifying and restoring -----------------------------------------------

def rewrite(source, target, change):
    """Repack a good bundle after changing its list of (member, body) pairs."""
    with tarfile.open(source) as archive:
        members = [(member, archive.extractfile(member).read()) for member in archive]
    with tarfile.open(target, 'w:gz') as archive:
        for member, body in change(members):
            archive.addfile(member, io.BytesIO(body))
    return target


def extra(name, kind=tarfile.REGTYPE, link=''):
    info = tarfile.TarInfo(name)
    info.type, info.linkname, info.size = kind, link, 0
    return info, b''


def corrupt(members):
    return [(member, b'!' * len(body) if member.name == 'raw/agg.json' else body) for member, body in members]


def unsafe_manifest(members):
    manifest = json.loads(members[0][1])
    manifest['files']['../escape.json'] = {'sha256': state.sha256(b''), 'size': 0}
    body = state.json_bytes(manifest)
    members[0][0].size = len(body)
    return [(members[0][0], body), *members[1:], extra('../escape.json')]


@pytest.mark.parametrize('change, message', [
    (corrupt, 'Checksum mismatch: raw/agg.json'),
    (lambda members: [*members, extra('../escape.json')], 'unlisted or unsafe'),
    (lambda members: [*members, extra('/escape.json')], 'unlisted or unsafe'),
    (unsafe_manifest, 'unsafe path'),
    (lambda members: [*members, extra('raw/unlisted.json')], 'unlisted or unsafe'),
    (lambda members: [*members, extra('raw/x.json', tarfile.SYMTYPE, '/etc/hosts')], 'Links'),
    (lambda members: [*members, extra('raw/x.json', tarfile.LNKTYPE, 'run.json')], 'Links'),
    (lambda members: [*members, extra('raw/x.json', tarfile.FIFOTYPE)], 'Links'),
    (lambda members: [*members, members[-1]], 'repeats a file'),
    (lambda members: members[:-1], 'lacks listed files'),
    (lambda members: members[1:], 'start with its manifest'),
])
def test_damaged_or_unsafe_bundles_write_nothing(case, tmp_path, change, message):
    case.build()
    bad = rewrite(case.output, tmp_path / 'bad.tar.gz', change)
    before = {path for path in tmp_path.rglob('*')}
    with pytest.raises(state.StateError, match=message):
        state.restore(bad, tmp_path / 'restored')
    assert {path for path in tmp_path.rglob('*')} == before


def test_truncated_or_foreign_files_are_refused(case, tmp_path):
    case.build()
    packed = case.output.read_bytes()
    for number, body in enumerate([packed[:len(packed) // 2], b'not an archive', gzip.compress(b'text')]):
        path = tmp_path / f'{number}.tar.gz'
        path.write_bytes(body)
        with pytest.raises(state.StateError):
            state.check_bundle(path)


def test_verify_can_require_a_checksum_and_snapshot(case, tmp_path):
    case.build()
    with pytest.raises(state.StateError, match='expected SHA-256'):
        state.check_bundle(case.output, checksum='0' * 64)
    other = tmp_path / 'other.json'
    other.write_bytes(dump({'snapshotId': 'cd' * 32, 'files': {}}))
    with pytest.raises(state.StateError, match='different snapshot'):
        state.check_bundle(case.output, snapshot=other)


# --- Storage ---------------------------------------------------------------

FAKE_AWS = '''#!{python}
import json, os, pathlib, shutil, sys
store = pathlib.Path({store!r})
with store.with_suffix('.log').open('a') as log:
    log.write(json.dumps(dict(argv=sys.argv[1:], env=dict(os.environ))) + '\\n')
if {mode!r} == 'fail':
    sys.exit('An error occurred (AccessDenied) when calling: private detail')
if 'put-object' in sys.argv:
    shutil.copy(sys.argv[sys.argv.index('--body') + 1], store)
else:
    shutil.copy(store, sys.argv[-1])
    if {mode!r} == 'corrupt':
        open(sys.argv[-1], 'ab').write(b'x')
'''


@pytest.fixture
def storage(tmp_path, monkeypatch):
    def install(mode='ok'):
        folder = tmp_path / 'bin'
        folder.mkdir()
        tool = folder / 'aws'
        tool.write_text(FAKE_AWS.format(python=sys.executable, store=str(tmp_path / 'object'), mode=mode))
        tool.chmod(0o755)
        monkeypatch.setenv('PATH', str(folder) + os.pathsep + os.environ['PATH'])
        for name, value in STORAGE.items():
            monkeypatch.setenv(name, value)
        return tmp_path / 'object.log'
    return install


def test_upload_reads_the_object_back(case, storage):
    log = storage()
    case.build()
    receipt = state.upload(case.output)
    assert receipt['object'] == 'jobs-source-state/v1/20300102T061003Z-abababababababab-run1001.tar.gz'
    assert receipt['sha256'] == state.sha256_file(case.output)
    calls = [json.loads(line) for line in log.read_text().splitlines()]
    assert [call['argv'][1] for call in calls] == ['put-object', 'get-object']
    for call in calls:
        assert STORAGE['JOBS_STATE_S3_SECRET_ACCESS_KEY'] not in ' '.join(call['argv'])
        assert call['env']['AWS_ENDPOINT_URL_S3'] == STORAGE['JOBS_STATE_S3_ENDPOINT']
        assert not set(FAKE_KEYS) & set(call['env'])


def test_exporting_the_same_snapshot_again_rewrites_the_same_object(case, storage, tmp_path, capsys):
    log = storage()
    receipts = []
    for name in ('first.tar.gz', 'second.tar.gz'):
        case.build(tmp_path / name)
        capsys.readouterr()
        assert state.main(['upload', '--bundle', str(tmp_path / name)]) == 0
        receipts.append(json.loads(capsys.readouterr().out))
    assert receipts[0] == receipts[1]
    puts = [argv for argv in (json.loads(line)['argv'] for line in log.read_text().splitlines())
            if 'put-object' in argv]
    assert len(puts) == 2
    assert puts[0][puts[0].index('--key') + 1] == puts[1][puts[1].index('--key') + 1]


@pytest.mark.parametrize('mode, message', [('corrupt', 'does not match'), ('fail', r'failed \(AccessDenied\)$')])
def test_a_bad_copy_or_failed_request_fails_the_upload(case, storage, mode, message):
    storage(mode)
    case.build()
    with pytest.raises(state.StateError, match=message):
        state.upload(case.output)


@pytest.mark.parametrize('name', state.STORAGE_ENV)
def test_missing_storage_settings_stop_before_any_request(case, storage, capsys, monkeypatch, name):
    log = storage()
    case.build()
    monkeypatch.delenv(name)
    assert state.main(['upload', '--bundle', str(case.output)]) == 1
    error = capsys.readouterr().err
    assert name in error
    assert not any(value in error for value in STORAGE.values())
    assert not log.exists()


def test_storage_requires_https(case, storage, monkeypatch):
    log = storage()
    case.build()
    monkeypatch.setenv('JOBS_STATE_S3_ENDPOINT', 'http://storage.example.invalid')
    with pytest.raises(state.StateError, match='https'):
        state.upload(case.output)
    assert not log.exists()


# --- Workflow contracts ----------------------------------------------------

def steps_of(name):
    return re.split(r'\n(?=      - )', (WORKFLOWS / name).read_text())


def path_block(text):
    return re.search(r'          path: \|\n((?:            .+\n)+)', text).group(1)


def test_export_uses_the_same_cache_identity_as_the_refresh_workflow():
    refresh = steps_of('update-jobs.yml')
    named = {name: next(text for text in refresh if f'- name: {name}\n' in text)
             for name in (state.ARTIFACT_STEP, state.CACHE_STEP, state.SEAL_STEP, state.STORE_STEP)}
    save = named[state.CACHE_STEP]
    assert 'key: ' + state.CACHE_KEY.format(
        branch='${{ github.ref_name }}', run_id='${{ github.run_id }}') + '\n' in save
    assert 'name: ' + state.ARTIFACT_NAME.format(
        run_id='${{ github.run_id }}') + '\n' in named[state.ARTIFACT_STEP]
    restore = next(text for text in steps_of('export-jobs-state.yml') if 'actions/cache/restore@' in text)
    assert path_block(restore) == path_block(save)
    assert 'fail-on-cache-miss: true' in restore
    assert 'restore-keys:' not in restore
    assert 'uses: ./.github/workflows/update-jobs.yml' in (WORKFLOWS / 'refresh-catalog-data.yml').read_text()


def test_export_workflow_keeps_the_bundle_and_secrets_private():
    text = (WORKFLOWS / 'export-jobs-state.yml').read_text()
    for absent in ('pull_request', 'upload-artifact', 'actions/cache/save', 'actions/cache@', 'set -x', ': write'):
        assert absent not in text
    assert "if: github.ref == 'refs/heads/main'" in text
    steps = steps_of('export-jobs-state.yml')
    for name in state.STORAGE_ENV:
        holders = [part for part in steps if f'secrets.{name} }}}}' in part]
        assert len(holders) == 1 and 'export_source_state.py upload' in holders[0]
    assert 'ADZUNA_APP_ID' not in text
    for name in ('ADZUNA_APP_KEY', 'JOOBLE_API_KEY'):
        holders = [part for part in steps if 'secrets.' + name in part]
        assert len(holders) == 1 and 'export_source_state.py build' in holders[0]
        assert f'{name}: ${{{{ secrets.{name} }}}}' in (WORKFLOWS / 'update-jobs.yml').read_text()


@pytest.mark.parametrize('present, event, code, configured', [
    (4, 'schedule', 0, 'true'), (4, 'workflow_dispatch', 0, 'true'), (0, 'schedule', 0, 'false'),
    (4, 'workflow_run', 0, 'true'), (0, 'workflow_run', 0, 'false'), (3, 'workflow_run', 1, None),
    (0, 'workflow_dispatch', 1, None), (3, 'schedule', 1, None)])
def test_missing_storage_skips_automatic_runs_and_fails_otherwise(tmp_path, present, event, code, configured):
    check = next(part for part in steps_of('export-jobs-state.yml') if 'id: storage' in part)
    script = check.split('run: |\n', 1)[1]
    names = re.findall(r'^          (HAS_\w+):', check, re.M)
    assert len(names) == 4
    output = tmp_path / 'output'
    output.touch()
    result = state.subprocess.run(['bash', '-e', '-c', script], capture_output=True, env={
        'PATH': os.environ['PATH'], 'GITHUB_OUTPUT': str(output), 'GITHUB_EVENT_NAME': event,
        **{name: str(index < present).lower() for index, name in enumerate(names)}})
    assert result.returncode == code
    assert output.read_text() == (f'configured={configured}\n' if configured else '')


# --- Installing a stored bundle --------------------------------------------

@pytest.fixture
def stored(case, storage, monkeypatch, tmp_path):
    """A bundle in fake storage, and a runtime directory as a fresh checkout has it."""
    storage()
    case.build()
    receipt = state.upload(case.output)
    monkeypatch.setattr(state, 'pin_snapshot', lambda target: state.shutil.copytree(case.snapshot, target))
    case.object, case.sha256 = receipt['object'], receipt['sha256']
    case.fetched, case.target = tmp_path / 'fetched.tar.gz', tmp_path / 'fresh'
    case.target.mkdir()
    (case.target / '.gitignore').write_text('*\n')
    return case


def fetch_and_install(case):
    return (state.main(['download', '--object', case.object, '--sha256', case.sha256,
                        '--output', str(case.fetched)])
            or state.main(['install', '--bundle', str(case.fetched), '--sha256', case.sha256,
                           '--runtime', str(case.target)]))


def test_a_good_bundle_is_installed_where_the_collector_reads_it(stored, tmp_path):
    assert fetch_and_install(stored) == 0
    for folder in state.STATE_FOLDERS:
        assert ({path.name: path.read_bytes() for path in (stored.target / folder).iterdir()}
                == {path.name: path.read_bytes() for path in (stored.runtime / folder).iterdir()})
    assert {path.name for path in stored.target.iterdir()} == {'.gitignore', 'raw', 'run.json', 'sources'}
    output = tmp_path / 'output'
    state.subprocess.run([sys.executable, str(ROOT / 'jobs/scripts/restore_source_state.py'),
                          '--runtime', str(stored.target), '--github-output', str(output)], check=True)
    assert output.read_text() == 'needed=false\n'
    # A second install must not mix two sets of state.
    with pytest.raises(state.StateError, match='already holds'):
        state.install(stored.fetched, stored.target, checksum=stored.sha256)


def test_a_bundle_for_another_snapshot_is_not_installed(stored, capsys):
    path = stored.snapshot / 'snapshot.json'
    path.write_bytes(dump({**json.loads(path.read_bytes()), 'snapshotId': 'cd' * 32}))
    assert fetch_and_install(stored) == 1
    assert 'belongs to a different snapshot' in capsys.readouterr().err
    assert [path.name for path in stored.target.iterdir()] == ['.gitignore']


@pytest.mark.parametrize('recorded', [True, False])
def test_a_damaged_stored_bundle_is_not_kept(stored, tmp_path, capsys, recorded):
    """Refuse it by checksum, and by content even if its own checksum was given."""
    rewrite(stored.output, tmp_path / 'object', corrupt)
    if not recorded:
        stored.sha256 = state.sha256_file(tmp_path / 'object')
    assert fetch_and_install(stored) == 1
    assert ('expected SHA-256' if recorded else 'Checksum mismatch') in capsys.readouterr().err
    assert not stored.fetched.exists()
    assert [path.name for path in stored.target.iterdir()] == ['.gitignore']


def test_only_an_exact_object_name_and_checksum_are_accepted(stored, tmp_path):
    log = tmp_path / 'object.log'
    before = log.read_text()
    for name in ('', 'latest', state.OBJECT_PREFIX, stored.object + '/../x', 'other/' + stored.object):
        with pytest.raises(state.StateError, match='full object name'):
            state.download(name, stored.sha256, stored.fetched)
    with pytest.raises(state.StateError, match='64-character'):
        state.download(stored.object, '', stored.fetched)
    assert log.read_text() == before
    with pytest.raises(state.StateError, match='another name'):
        state.download(stored.object.replace('run1001', 'run1002'), stored.sha256, stored.fetched)


def test_install_checks_the_given_checksum_itself(stored):
    with pytest.raises(state.StateError, match='expected SHA-256'):
        state.install(stored.output, stored.target, checksum='0' * 64)
    assert [path.name for path in stored.target.iterdir()] == ['.gitignore']


def test_a_snapshot_stored_during_the_install_is_noticed(stored, capsys):
    assert fetch_and_install(stored) == 0
    recheck = ['verify', '--head', '--bundle', str(stored.fetched), '--sha256', stored.sha256]
    assert state.main(recheck) == 0
    path = stored.snapshot / 'snapshot.json'
    path.write_bytes(dump({**json.loads(path.read_bytes()), 'snapshotId': 'cd' * 32}))
    assert state.main(recheck) == 1
    assert 'belongs to a different snapshot' in capsys.readouterr().err


INSTALL = 'install-jobs-state.yml'


def run_step(marker, **env):
    script = next(part for part in steps_of(INSTALL) if marker in part).split('run: |\n', 1)[1]
    return state.subprocess.run(['bash', '-e', '-c', script], capture_output=True,
                                env={'PATH': os.environ['PATH'], **env}).returncode


def test_a_failed_state_check_stops_the_install():
    assert run_step("if: steps.source_state.outputs.needed != 'false'") == 1


@pytest.mark.parametrize('selected, code', [('restored-2-1', 0), ('', 1), ('1', 1), ('restored-2-10', 1)])
def test_only_the_installed_cache_counts_as_success(selected, code):
    assert run_step('INSTALLED:', SELECTED=selected, INSTALLED='restored-2-1') == code
    step = next(part for part in steps_of(INSTALL) if 'INSTALLED:' in part)
    assert 'SELECTED: ${{ steps.selected.outputs.cache-matched-key }}\n' in step
    assert 'id: selected\n' in next(part for part in steps_of(INSTALL) if 'lookup-only: true' in part)


def test_install_can_only_read_the_repository():
    text = (WORKFLOWS / INSTALL).read_text()
    assert '\npermissions:\n  contents: read\n  actions: read\n\n' in text
    assert text.count('permissions:') == 1


def test_install_uses_the_same_cache_actions_and_paths_as_the_refresh():
    def cache_steps(name):
        return {re.search(r'uses: (actions/cache\S*)', part).group(1): path_block(part)
                for part in steps_of(name) if 'uses: actions/cache' in part}
    assert cache_steps(INSTALL) == cache_steps('update-jobs.yml')
    assert len(cache_steps(INSTALL)) == 2


def test_the_refresh_would_select_the_installed_cache():
    restore = next(text for text in steps_of('update-jobs.yml') if 'actions/cache/restore@' in text)
    save = next(text for text in steps_of(INSTALL) if 'actions/cache/save@' in text)
    probe = next(text for text in steps_of(INSTALL) if 'actions/cache/restore@' in text)
    assert path_block(save) == path_block(restore) == path_block(probe)
    # The lookup asks exactly as the refresh does, but downloads nothing.
    asked = re.search(r'          key: .+\n          restore-keys: \|\n            .+\n', restore).group()
    assert asked in probe and 'lookup-only: true' in probe
    primary, prefix = re.search(r'key: (.+)\n.+\n            (.+)\n', asked).groups()
    key = re.search(r'          key: (.+)\n', save).group(1)
    assert key == prefix + 'restored-${{ github.run_id }}-${{ github.run_attempt }}'
    # No refresh key, whatever its run ID, can be a prefix of the installed key.
    assert primary == prefix + '${{ github.run_id }}'
    confirm = next(text for text in steps_of(INSTALL) if 'INSTALLED:' in text)
    assert f'INSTALLED: {key}\n' in confirm and 'exit 1' in confirm
    for name in ('update-jobs.yml', INSTALL):
        assert re.findall(r'runs-on: (.+)', (WORKFLOWS / name).read_text()) == ['ubuntu-latest']


def test_install_saves_only_after_every_check_and_never_in_a_dry_run():
    text, steps = (WORKFLOWS / INSTALL).read_text(), steps_of(INSTALL)
    assert re.search(r'      dry_run:\n(?:        .+\n)*        default: true\n        type: boolean\n', text)
    order = [next(i for i, part in enumerate(steps) if marker in part) for marker in (
        'state.py download', 'state.py install', 'restore_source_state.py --runtime jobs/runtime',
        "if: steps.source_state.outputs.needed != 'false'", 'state.py verify --head', 'actions/cache/save@', 'lookup-only: true', 'INSTALLED:')]
    assert order == sorted(order)
    for index in order[-3:]:
        assert '\n        if: inputs.dry_run == false\n' in steps[index]
    assert text.count('actions/cache/save@') == 1
    assert text.count('uses: actions/cache') == 2
    assert 'continue-on-error' not in text and 'always()' not in text


def test_install_is_manual_private_and_never_collects():
    text, steps = (WORKFLOWS / INSTALL).read_text(), steps_of(INSTALL)
    triggers = re.search(r'\non:\n((?:  .+\n)+)', text).group(1)
    assert re.findall(r'^  (\w+):', triggers, re.M) == ['workflow_dispatch']
    assert "\n    if: github.ref == 'refs/heads/main'\n" in text
    for absent in ('upload-artifact', 'set -x', ': write', 'task42_nightly', 'cache: ', 'ADZUNA', 'JOOBLE'):
        assert absent not in text
    for name in state.STORAGE_ENV:
        holders = [part for part in steps if f'secrets.{name} }}}}' in part]
        assert len(holders) == 1 and 'export_source_state.py download' in holders[0]
    # Inputs reach the shell only as environment values.
    for line in text.splitlines():
        if 'inputs.' in line and ' if: ' not in line:
            assert re.fullmatch(r'          BUNDLE_\w+: \$\{\{ inputs\.\w+ \}\}', line)


def lock(name):
    return re.search(r'\nconcurrency:\n  group: (.+)\n  cancel-in-progress: false\n  queue: max\n',
                     (WORKFLOWS / name).read_text())


def test_install_cannot_overlap_refresh_jobs_or_publication():
    text = (WORKFLOWS / INSTALL).read_text()
    assert lock(INSTALL).group(1) == lock('refresh-catalog-data.yml').group(1)
    inner = re.search(r'\n    concurrency:\n      group: (.+)\n      cancel-in-progress: false\n      queue: max\n', text)
    assert inner.group(1) == lock('update-jobs.yml').group(1)
    publishers = {path.name for path in WORKFLOWS.glob('*.yml')
                  if '\n  group: repository-publication\n' in path.read_text()}
    assert set(re.search(r'for workflow in (.+); do', text).group(1).split()) == publishers


@pytest.mark.parametrize('active, code', [('0', 0), ('1', 1), ('', 1)])
def test_install_refuses_while_publication_is_active(tmp_path, active, code):
    check = next(part for part in steps_of(INSTALL) if 'for workflow in' in part)
    tool = tmp_path / 'gh'
    tool.write_text(f'#!/bin/sh\n[ -n "{active}" ] || exit 1\necho "{active}"\n')
    tool.chmod(0o755)
    script = check.split('run: |\n', 1)[1]
    result = state.subprocess.run(['bash', '-e', '-c', script], capture_output=True, env={
        'PATH': f'{tmp_path}{os.pathsep}{os.environ["PATH"]}', 'GITHUB_REPOSITORY': REPOSITORY})
    assert result.returncode == code
