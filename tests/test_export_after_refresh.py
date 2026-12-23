"""How the jobs state export follows the refresh. Offline: only file contents are read."""
import importlib.util
from pathlib import Path
import re
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / '.github/workflows'
EXPORT = (WORKFLOWS / 'export-jobs-state.yml').read_text()
PUBLISH = (WORKFLOWS / 'update-data.yml').read_text()
REPOSITORY = 'example/repository'


def block(text, key):
    """Return one top-level or trigger block with its indented lines."""
    return re.search(rf'^( *){key}:.*\n(?:\1 +.*\n)*', text, re.M).group(0)


def job_runs(event='workflow_run', *, ref='refs/heads/main', conclusion='success',
             branch='main', repository=REPOSITORY):
    """Evaluate the job's own condition for one event."""
    condition = re.search(r'^    if: (.+)$', EXPORT, re.M).group(1)
    upstream = SimpleNamespace(conclusion=conclusion, head_branch=branch,
                               head_repository=SimpleNamespace(full_name=repository))
    github = SimpleNamespace(ref=ref, event_name=event, repository=REPOSITORY,
                             event=SimpleNamespace(workflow_run=upstream if event == 'workflow_run' else None))
    return eval(condition.replace('&&', ' and ').replace('||', ' or '), {'__builtins__': {}}, {'github': github})


def test_a_successful_refresh_on_main_starts_the_export():
    assert job_runs()


@pytest.mark.parametrize('change', [
    {'conclusion': 'failure'}, {'conclusion': 'cancelled'}, {'conclusion': 'skipped'},
    {'conclusion': 'timed_out'}, {'conclusion': None}, {'branch': 'feature'},
    {'repository': 'someone/fork'}, {'ref': 'refs/heads/feature'}])
def test_any_other_refresh_does_not(change):
    assert not job_runs(**change)


@pytest.mark.parametrize('event', ['schedule', 'workflow_dispatch'])
def test_daily_and_manual_runs_still_work_from_main_only(event):
    assert job_runs(event)
    assert not job_runs(event, ref='refs/heads/feature')


def test_the_export_follows_the_refresh_as_publication_does():
    trigger = block(EXPORT, 'workflow_run')
    assert trigger == block(PUBLISH, 'workflow_run')
    name = re.search(r'^name: (.+)$', (WORKFLOWS / 'refresh-catalog-data.yml').read_text(), re.M).group(1)
    assert f'workflows: ["{name}"]' in trigger
    assert 'cron: "47 9 * * *"' in block(EXPORT, 'schedule')


def test_code_comes_from_main_and_nothing_from_the_triggering_run_is_used():
    # For workflow_run, the default checkout is the default branch's own commit.
    checkout = EXPORT.split('uses: actions/checkout@v4\n')
    assert len(checkout) == 2
    options = checkout[1].split('\n\n')[0]
    assert 'ref:' not in options and 'repository:' not in options
    condition = re.search(r'^    if: .+$', EXPORT, re.M).group(0)
    assert 'github.event.' not in EXPORT.replace(condition, '')


def test_the_export_does_not_clash_with_publication():
    spec = importlib.util.spec_from_file_location(
        'refresh_wait', WORKFLOWS / 'scripts/wait_for_catalog_refreshes.py')
    wait = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(wait)
    assert 'export-jobs-state.yml' not in wait.WORKFLOWS
    groups = {re.search(r'group: (.+)', path.read_text()).group(1): path.name
              for path in WORKFLOWS.glob('*.yml')
              if path.name != 'export-jobs-state.yml' and 'group: ' in path.read_text()}
    assert 'repository-publication' in groups
    assert 'group: export-jobs-state\n' in block(EXPORT, 'concurrency')
    assert 'export-jobs-state' not in groups
    assert block(EXPORT, 'permissions') == 'permissions:\n  contents: read\n  actions: read\n'
