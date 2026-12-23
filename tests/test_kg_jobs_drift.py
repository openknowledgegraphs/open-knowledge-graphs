"""The collector copy here matches kg-jobs except where tests/kg_jobs_drift.json says."""
import json
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))

import kg_jobs_drift as drift  # noqa: E402

SOURCES = '''@prefix kgjs: <https://openknowledgegraphs.com/jobs/source/> .
@prefix ex: <https://example.test/> .
kgjs:board ex:publisher [ ex:name "Board" ] .
'''


def test_collector_copy_matches_the_record():
    record = json.loads((ROOT / drift.RECORD).read_text(encoding='utf-8'))
    problems = drift.check(ROOT, record)
    assert not problems, '\n' + '\n'.join(problems)


def git(repository, *args):
    return subprocess.check_output([
        'git', '-C', str(repository), '-c', 'user.name=test', '-c', 'user.email=test@example.test',
        '-c', 'commit.gpgsign=false', *args], text=True).strip()


def write(root, path, text):
    (root / path).parent.mkdir(parents=True, exist_ok=True)
    (root / path).write_text(text, encoding='utf-8')


def publish(repository):
    git(repository, 'add', '-A')
    git(repository, 'commit', '-qm', 'change')
    git(repository, 'update-ref', 'refs/remotes/origin/main', 'HEAD')
    return git(repository, 'rev-parse', 'HEAD')


def publish_if_changed(repository):
    if git(repository, 'status', '--porcelain'):
        return publish(repository)
    git(repository, 'update-ref', 'refs/remotes/origin/main', 'HEAD')
    return git(repository, 'rev-parse', 'HEAD')


@pytest.fixture
def copies(tmp_path):
    main, other = tmp_path / 'main', tmp_path / 'kg-jobs'
    for repository in (main, other):
        repository.mkdir()
        git(repository, 'init', '-q')
        write(repository, 'jobs/shared.py', 'same\n')
        write(repository, 'jobs/adapted.py', 'kg-jobs\n' if repository == other else 'main\n')
        write(repository, 'sources.ttl', SOURCES)
    write(main, 'jobs/publish.py', 'main\n')
    write(main, 'jobs/registry.py', 'main\n')
    write(main, '.gitignore', 'jobs/runtime/\n')
    write(other, 'jobs/loader.py', 'kg-jobs\n')
    commit = publish(other)
    kg = drift.KgJobs(other)
    start = {
        'shared_parts': {'sources.ttl': {'commit': commit, 'sha256': kg.digest(commit, 'sources.ttl')}},
        'differs': {'jobs/adapted.py': {'reason': 'loader'}},
        'main_owned': {'jobs/registry.py': 'registry'},
        'main_only': {'jobs/publish.py': 'publishing'},
        'kg_jobs_only': {'jobs/loader.py': {'reason': 'loader'}},
    }
    record, refused = drift.regenerate(main, start, kg, commit)
    assert not refused
    assert drift.check(main, record) == []
    return main, other, kg, record, commit


def only_problem(main, record):
    problems = drift.check(main, record)
    assert len(problems) == 1, problems
    return problems[0]


def test_changed_shared_file_fails(copies):
    main, _, _, record, _ = copies
    write(main, 'jobs/shared.py', 'edited\n')
    assert only_problem(main, record).startswith('jobs/shared.py: shared file changed')


def test_changed_deliberate_difference_fails(copies):
    main, _, _, record, _ = copies
    write(main, 'jobs/adapted.py', 'edited\n')
    assert only_problem(main, record).startswith('jobs/adapted.py: differs from kg-jobs on purpose')


def test_unlisted_new_file_fails_but_ignored_runtime_output_does_not(copies):
    main, _, _, record, _ = copies
    write(main, 'jobs/runtime/run.json', '{}\n')
    assert drift.check(main, record) == []
    write(main, 'jobs/new.py', 'new\n')
    message = only_problem(main, record)
    assert message.startswith('jobs/new.py: not listed') and message.endswith('Then run "record"')


@pytest.mark.parametrize('path', ['jobs/shared.py', 'jobs/adapted.py', 'jobs/publish.py', 'jobs/registry.py'])
def test_removed_listed_file_fails(copies, path):
    main, _, _, record, _ = copies
    (main / path).rename(main.parent / 'moved')
    assert only_problem(main, record).startswith(f'{path}: listed')


def test_stale_difference_fails_then_moves_to_shared(copies):
    main, _, kg, record, commit = copies
    write(main, 'jobs/adapted.py', 'kg-jobs\n')
    assert 'now the same as kg-jobs' in only_problem(main, record)
    updated, refused = drift.regenerate(main, record, kg, commit)
    assert not refused
    assert 'jobs/adapted.py' in updated['shared'] and not updated['differs']


def test_job_source_statements_are_compared_not_the_file_layout(copies):
    main, _, _, record, _ = copies
    write(main, 'sources.ttl', SOURCES + '# comment\nex:resource ex:name "Not a job source" .\n')
    assert drift.check(main, record) == []
    write(main, 'sources.ttl', SOURCES.replace('"Board"', '"Other"'))
    assert only_problem(main, record).startswith('sources.ttl: job source statements changed')


def test_record_refuses_content_that_is_not_in_kg_jobs(copies):
    main, _, kg, record, commit = copies
    write(main, 'jobs/shared.py', 'edited\n')
    _, refused = drift.regenerate(main, record, kg, commit)
    assert len(refused) == 1
    assert refused[0].startswith(
        f'jobs/shared.py (shared), compared with kg-jobs at {commit[:12]}: merge the same change')
    write(main, 'jobs/shared.py', 'same\n')
    write(main, 'sources.ttl', SOURCES.replace('"Board"', '"Other"'))
    _, refused = drift.regenerate(main, record, kg, commit)
    assert len(refused) == 1 and 'differs' not in refused[0]


@pytest.mark.parametrize('section, path', [
    ('shared', 'jobs/shared.py'), ('differs', 'jobs/adapted.py'),
    ('kg_jobs_only', 'jobs/loader.py'), (None, 'jobs/new.py')])
@pytest.mark.parametrize('here, there, advised', [
    (True, True, 'differs'), (True, False, 'main_only'), (False, True, 'kg_jobs_only')])
def test_the_advised_list_is_accepted(copies, section, path, here, there, advised):
    main, other, kg, record, _ = copies
    for repository, exists in ((main, here), (other, there)):
        if exists:
            write(repository, path, f'changed in {repository.name}\n')
        elif (repository / path).exists():
            (repository / path).rename(main.parent / f'moved-{repository.name}')
    git(other, 'commit', '--allow-empty', '-qm', 'start')
    later = publish_if_changed(other)
    _, refused = drift.regenerate(main, record, kg, later)
    if section == advised or (section is None and not here):
        assert not refused
        return
    assert len(refused) == 1 and f'under {advised} with a reason' in refused[0]
    if section:
        del record[section][path]
    record[advised][path] = 'why' if advised == 'main_only' else {'reason': 'why'}
    fixed, refused = drift.regenerate(main, record, kg, later)
    assert not refused
    assert drift.check(main, fixed) == [] and not drift.verify(main, fixed, kg)[0]


def test_record_keeps_the_older_commit_of_files_kg_jobs_has_since_changed(copies):
    main, other, kg, record, commit = copies
    write(other, 'jobs/shared.py', 'split\n')
    write(other, 'jobs/added.py', 'both\n')
    write(main, 'jobs/added.py', 'both\n')
    later = publish(other)
    updated, refused = drift.regenerate(main, record, kg, later)
    assert not refused
    assert updated['shared']['jobs/shared.py']['commit'] == commit
    assert updated['shared']['jobs/added.py']['commit'] == later
    problems, notes = drift.verify(main, updated, kg)
    assert not problems
    assert f'jobs/shared.py: kg-jobs has changed it since {commit[:12]}' in notes


def test_record_needs_a_commit_on_kg_jobs_main(copies):
    main, other, kg, record, _ = copies
    git(other, 'commit', '-qm', 'local only', '--allow-empty')
    with pytest.raises(ValueError, match='not on kg-jobs'):
        drift.regenerate(main, record, kg, 'HEAD')


def test_files_that_stay_here_can_change_freely(copies):
    main, other, kg, record, _ = copies
    write(other, 'jobs/registry.py', 'kg-jobs copy\n')
    later = publish(other)
    write(main, 'jobs/registry.py', 'edited\n')
    assert drift.check(main, record) == []
    assert drift.regenerate(main, record, kg, later) == (record, [])
    problems, notes = drift.verify(main, record, kg)
    assert not problems and not any('registry' in note for note in notes)


@pytest.mark.parametrize('section', ['differs', 'main_owned', 'main_only', 'kg_jobs_only'])
@pytest.mark.parametrize('reason', ['', ' ', None])
def test_exceptions_need_a_reason(copies, section, reason):
    main, _, _, record, _ = copies
    path, entry = next(iter(record[section].items()))
    record[section][path] = {**entry, 'reason': reason} if isinstance(entry, dict) else reason
    assert only_problem(main, record) == f'{path}: listed under {section} without a reason'


def test_job_sources_and_hashes_cannot_be_dropped_from_the_record(copies):
    main, _, kg, record, commit = copies
    del record['shared']['jobs/shared.py']['sha256']
    assert only_problem(main, record).startswith('jobs/shared.py: shared file changed')
    fixed, refused = drift.regenerate(main, record, kg, commit)
    assert not refused and drift.check(main, fixed) == []
    del fixed['shared_parts']['sources.ttl']
    assert only_problem(main, fixed).startswith('sources.ttl: missing from shared_parts')


@pytest.mark.parametrize('same', [True, False])
def test_the_advice_for_a_file_that_now_exists_here_works(copies, same):
    main, _, kg, record, commit = copies
    write(main, 'jobs/loader.py', 'kg-jobs\n' if same else 'other\n')
    assert 'Run "record"; if it stops, follow its advice' in only_problem(main, record)
    fixed, refused = drift.regenerate(main, record, kg, commit)
    if not same:
        assert len(refused) == 1 and 'only under differs with a reason; then run "record" again' in refused[0]
        entry = record['kg_jobs_only'].pop('jobs/loader.py')
        record['differs']['jobs/loader.py'] = entry
        fixed, refused = drift.regenerate(main, record, kg, commit)
    assert not refused and not drift.verify(main, fixed, kg)[0]


def test_the_advice_for_a_deliberate_difference_removed_here_works(copies):
    main, _, kg, record, commit = copies
    (main / 'jobs/adapted.py').rename(main.parent / 'moved')
    assert 'kg_jobs_only with a reason and run "record"' in only_problem(main, record)
    record['kg_jobs_only']['jobs/adapted.py'] = record['differs'].pop('jobs/adapted.py')
    fixed, refused = drift.regenerate(main, record, kg, commit)
    assert not refused and not drift.verify(main, fixed, kg)[0]


def test_a_missing_sources_file_is_not_sent_to_another_list(copies):
    main, other, kg, record, commit = copies
    (main / 'sources.ttl').rename(main.parent / 'moved')
    assert only_problem(main, record) == (
        'sources.ttl: missing here, so job sources are not compared; restore it')
    for name in (commit, drift.UPSTREAM):  # also when kg-jobs has lost it
        _, refused = drift.regenerate(main, record, kg, name)
        assert len(refused) == 1 and refused[0].endswith('restore it here')
        (other / 'sources.ttl').rename(main.parent / f'moved-{name[:6]}') if name == commit else None
        publish_if_changed(other)


def test_a_file_can_move_from_shared_to_differs_to_only_in_kg_jobs(copies):
    main, other, kg, record, _ = copies
    write(other, 'jobs/shared.py', 'later\n')
    later = publish(other)
    record['differs']['jobs/shared.py'] = {**record['shared'].pop('jobs/shared.py'), 'reason': 'why'}
    record, refused = drift.regenerate(main, record, kg, later)
    assert not refused and not drift.verify(main, record, kg)[0]
    (main / 'jobs/shared.py').rename(main.parent / 'moved')
    record['kg_jobs_only']['jobs/shared.py'] = record['differs'].pop('jobs/shared.py')
    record, refused = drift.regenerate(main, record, kg, later)
    assert not refused and not drift.verify(main, record, kg)[0]


@pytest.mark.parametrize('section, path', [
    ('differs', 'jobs/adapted.py'), ('kg_jobs_only', 'jobs/loader.py')])
def test_a_reason_alone_is_enough_to_record(copies, section, path):
    main, _, kg, record, commit = copies
    record[section][path] = 'why'
    assert only_problem(main, record) == f'{path}: not compared with kg-jobs yet; run "record"'
    assert len(drift.verify(main, record, kg)[0]) == 1
    fixed, refused = drift.regenerate(main, record, kg, commit)
    assert not refused and fixed[section][path]['reason'] == 'why'
    assert not drift.verify(main, fixed, kg)[0]


def test_record_restores_missing_job_sources(copies):
    main, _, kg, record, commit = copies
    del record['shared_parts']
    assert only_problem(main, record).endswith('run "record"')
    fixed, refused = drift.regenerate(main, record, kg, commit)
    assert not refused and not drift.verify(main, fixed, kg)[0]


@pytest.mark.parametrize('section, path', [
    ('shared', 'jobs/shared.py'), ('shared_parts', 'sources.ttl'),
    ('differs', 'jobs/adapted.py'), ('kg_jobs_only', 'jobs/loader.py')])
@pytest.mark.parametrize('wrong', ['0' * 40, 'empty', None])
def test_record_repairs_a_wrong_commit(copies, section, path, wrong):
    main, other, kg, record, _ = copies
    if wrong == 'empty':  # on kg-jobs main, but without this content
        for name in ('jobs/shared.py', 'jobs/adapted.py', 'jobs/loader.py', 'sources.ttl'):
            write(other, name, '# other\n')
        wrong = publish(other)
        git(other, 'revert', '--no-edit', 'HEAD')
        git(other, 'update-ref', 'refs/remotes/origin/main', 'HEAD')
    record[section][path]['commit'] = wrong
    if wrong is None:
        del record[section][path]['commit']
    problems, _ = drift.verify(main, record, kg)
    assert len(problems) == 1 and problems[0].startswith(f'{path}: ')
    if wrong == '0' * 40:
        same, refused = drift.regenerate(main, record, kg, drift.UPSTREAM)
        assert same == record and len(refused) == 1 and 'remove "commit" from the entry' in refused[0]
        del record[section][path]['commit']
    fixed, refused = drift.regenerate(main, record, kg, drift.UPSTREAM)
    assert not refused and not drift.verify(main, fixed, kg)[0]


def test_an_out_of_date_clone_cannot_roll_the_record_back(copies):
    main, other, kg, record, commit = copies
    write(other, 'jobs/adapted.py', 'kg-jobs later\n')
    write(other, 'jobs/loader.py', 'kg-jobs later\n')
    later = publish(other)
    for section, path in (('differs', 'jobs/adapted.py'), ('kg_jobs_only', 'jobs/loader.py')):
        record[section][path] = {'reason': 'why'}
    record, refused = drift.regenerate(main, record, kg, later)
    assert not refused
    git(other, 'update-ref', 'refs/remotes/origin/main', commit)
    same, refused = drift.regenerate(main, record, kg, drift.UPSTREAM)
    assert same == record and len(refused) == 2 and all('Fetch the clone' in line for line in refused)


def test_a_file_changed_to_an_older_kg_jobs_version_moves_to_shared(copies):
    main, other, kg, record, commit = copies
    write(other, 'jobs/adapted.py', 'kg-jobs later\n')
    later = publish(other)
    write(main, 'jobs/adapted.py', 'kg-jobs\n')
    assert 'Run "record" to move it to shared' in only_problem(main, record)
    fixed, refused = drift.regenerate(main, record, kg, later)
    assert not refused and not fixed['differs']
    assert fixed['shared']['jobs/adapted.py']['commit'] == commit
    problems, notes = drift.verify(main, fixed, kg)
    assert not problems and f'jobs/adapted.py: kg-jobs has changed it since {commit[:12]}' in notes
    (other / 'jobs/adapted.py').rename(main.parent / 'moved')
    _, refused = drift.regenerate(main, record, kg, publish(other))
    assert len(refused) == 1 and 'kg-jobs does not have it' in refused[0]


def test_an_entry_without_hashes_is_recorded_again(copies):
    main, _, kg, record, commit = copies
    record['shared']['jobs/shared.py'] = 'why'
    assert only_problem(main, record).startswith('jobs/shared.py: shared file changed')
    fixed, refused = drift.regenerate(main, record, kg, commit)
    assert not refused and not drift.verify(main, fixed, kg)[0]


def test_a_file_listed_twice_fails(copies):
    main, _, kg, record, commit = copies
    record['main_only']['jobs/shared.py'] = 'why'
    message = 'jobs/shared.py: listed in both shared and main_only; keep one'
    assert only_problem(main, record) == message
    assert drift.regenerate(main, record, kg, commit)[1] == [message]


def test_record_writes_nothing_while_something_is_left_to_resolve(copies, monkeypatch, capsys):
    main, other, _, record, _ = copies
    saved = main / drift.RECORD
    write(main, drift.RECORD, json.dumps(record))
    monkeypatch.setattr(drift, 'ROOT', main)
    before = saved.read_bytes()
    write(main, 'jobs/shared.py', 'edited\n')
    assert drift.main(['record', '--kg-jobs', str(other)]) == 1
    assert saved.read_bytes() == before and 'jobs/shared.py' in capsys.readouterr().err
    write(main, 'jobs/shared.py', 'same\n')
    assert drift.main(['record', '--kg-jobs', str(other)]) == 0
    assert drift.main(['verify', '--kg-jobs', str(other)]) == 0
