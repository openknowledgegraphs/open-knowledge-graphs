"""Guard the fast path's trust boundary and rename handling."""
import importlib.util
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('scope', ROOT / 'scripts/pr_validation_scope.py')
scope = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scope)


class ScopeTests(unittest.TestCase):
    def test_matcher_and_regressions_are_scoped(self):
        self.assertTrue(scope.mentions_only(scope.MENTION_PATHS))

    def test_unknown_empty_and_mixed_changes_require_full_validation(self):
        for extra in ('scripts/pr_validation_scope.py', '.github/workflows/validate.yml',
                      'sources.ttl', 'jobs/scripts/live_pipeline.py', 'data/jobs/jobs.json',
                      'requirements.txt', 'api/src/index.js', 'site/app.js'):
            self.assertFalse(scope.mentions_only(['jobs/scripts/catalog_mentions.py', extra]))
        self.assertFalse(scope.mentions_only([]))

    def test_rename_from_unreviewed_path_requires_full_validation(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            def git(*args):
                return subprocess.check_output(['git', '-C', temp, *args], stderr=subprocess.DEVNULL)
            git('init'); git('config', 'user.name', 'Test'); git('config', 'user.email', 'test@example.com')
            (root / 'unreviewed.py').write_text('test\n')
            git('add', '.'); git('commit', '-m', 'base')
            base = git('rev-parse', 'HEAD').decode().strip()
            destination = root / 'jobs/scripts/catalog_mentions.py'
            destination.parent.mkdir(parents=True)
            (root / 'unreviewed.py').rename(destination)
            git('add', '.'); git('commit', '-m', 'rename')
            paths = scope.changed_paths(root, base)
            self.assertIn('unreviewed.py', paths)
            self.assertFalse(scope.mentions_only(paths))

    def test_workflow_uses_base_policy_and_full_non_pr_runs(self):
        # Match the existing workflow contract tests without an optional YAML
        # parser: these assertions guard specific commands and conditions.
        workflow = (ROOT / '.github/workflows/validate.yml').read_text()
        triggers = workflow.split('\non:\n', 1)[1].split('\npermissions:', 1)[0]
        self.assertIn('  schedule:\n', triggers)
        self.assertIn('  workflow_dispatch:\n', triggers)
        self.assertIn('fetch-depth: 1', workflow)
        self.assertIn('git fetch --no-tags --depth=1 origin', workflow)
        self.assertIn('refs/tags/catalog-current:refs/tags/catalog-current', workflow)

        def step(name):
            return workflow.split('      - name: ' + name + '\n', 1)[1].split(
                '\n      - name:', 1
            )[0]

        classification = step('Classify catalog-mention changes using the base branch policy')
        self.assertIn('$BASE_SHA:scripts/pr_validation_scope.py', classification)
        self.assertIn('"$EVENT_NAME" = "pull_request"', classification)
        self.assertIn('mentions_only=false', classification)
        self.assertIn('        run: python -m pytest jobs/tests -q -n 4 --dist loadfile --durations=10',
                      step('Run complete jobs suite for catalog-mention changes'))
        route = step('Choose full or scoped validation')
        self.assertIn('MENTIONS_ONLY: ${{ steps.mention_scope.outputs.mentions_only }}', route)
        self.assertIn('"$MENTIONS_ONLY" = "true"', route)
        self.assertNotIn('        if:', step('Reject tracked private working records'))
        for name in ('Classify UI-only changes using the base branch policy',
                     'Classify dedicated homepage release changes'):
            self.assertIn("        if: github.event_name == 'pull_request'", step(name))


def job_blocks():
    """Split the workflow's jobs by indentation, without an optional YAML parser."""
    workflow = (ROOT / '.github/workflows/validate.yml').read_text()
    parts = re.split(r'(?m)^  ([\w-]+):\n', workflow.split('\njobs:\n', 1)[1])
    return dict(zip(parts[1::2], parts[2::2]))


def step_script(job, name):
    """Return the shell script of one multi-line `run` step."""
    body = job.split('      - name: ' + name + '\n', 1)[1].split('        run: |\n', 1)[1]
    lines = []
    for line in body.splitlines():
        if line.strip() and not line.startswith(' ' * 10):
            break
        lines.append(line[10:])
    return '\n'.join(lines)


class ParallelJobTests(unittest.TestCase):
    FULL_JOBS = ('inputs', 'candidate', 'regression', 'jobs-tests', 'catalog-checks')

    @classmethod
    def setUpClass(cls):
        cls.jobs = job_blocks()

    def bash(self, script, env):
        return subprocess.run(['bash', '-e', '-o', 'pipefail', '-c', script],
                              env={'PATH': os.environ['PATH'], **env}, capture_output=True, text=True)

    def test_every_job_feeds_the_final_result(self):
        gate = self.jobs['validate']
        needs = re.search(r'    needs: \[(.+)\]', gate).group(1).split(', ')
        self.assertEqual(set(needs), set(self.jobs) - {'validate'})
        self.assertIn('    if: always()\n', gate)
        self.assertNotIn('    name:', gate.split('    steps:', 1)[0])
        for name in needs:
            self.assertIn('${{ needs.%s.result }}' % name, gate)
        for name in self.FULL_JOBS:
            self.assertIn("    if: needs.scope.outputs.full == 'true'\n", self.jobs[name])
        self.assertIn("    if: needs.scope.outputs.full == 'false'\n", self.jobs['scoped'])
        self.assertNotIn('    if:', self.jobs['node-tests'].split('    steps:', 1)[0])
        self.assertNotIn('continue-on-error', ''.join(self.jobs.values()))

    def gate(self, full, results):
        gate = self.jobs['validate']
        env = {'FULL': full}
        for key in ('ALWAYS', 'FULL_ONLY', 'SCOPED_ONLY'):
            expression = re.search(r'          %s: (.+)' % key, gate).group(1)
            env[key] = re.sub(r'\$\{\{ needs\.([\w-]+)\.result \}\}',
                              lambda match: results[match.group(1)], expression)
        return self.bash(step_script(gate, 'Require every job this change needs'), env).returncode == 0

    def test_final_result_needs_every_expected_job_to_succeed(self):
        names = set(self.jobs) - {'validate'}
        full = {name: 'success' for name in names} | {'scoped': 'skipped'}
        scoped = {name: 'skipped' for name in names} | {
            name: 'success' for name in ('scope', 'node-tests', 'scoped')}
        self.assertTrue(self.gate('true', full))
        self.assertTrue(self.gate('false', scoped))
        for route, passing in (('true', full), ('false', scoped)):
            for name in names:
                for result in {'success', 'failure', 'cancelled', 'skipped', ''} - {passing[name]}:
                    with self.subTest(full=route, job=name, result=result):
                        self.assertFalse(self.gate(route, passing | {name: result}))
        for route in ('', 'True', 'unknown'):
            self.assertFalse(self.gate(route, full))
            self.assertFalse(self.gate(route, scoped))
        self.assertFalse(self.gate('true', scoped))
        self.assertFalse(self.gate('false', full))

    def route(self, **flags):
        script = step_script(self.jobs['scope'], 'Choose full or scoped validation')
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / 'output'
            env = {'UI_ONLY': '', 'HOMEPAGE_ONLY': '', 'MENTIONS_ONLY': '', **flags,
                   'GITHUB_OUTPUT': str(output)}
            result = self.bash('git() { echo pinned; }\n' + script, env)
            self.assertEqual(result.returncode, 0, result.stderr)
            return dict(line.split('=', 1) for line in output.read_text().splitlines())

    def test_only_an_explicit_scoped_classification_skips_the_rebuild(self):
        self.assertEqual(self.route(), {'published_sha': 'pinned', 'full': 'true'})
        for flag in ('UI_ONLY', 'HOMEPAGE_ONLY', 'MENTIONS_ONLY'):
            self.assertEqual(self.route(**{flag: 'true'})['full'], 'false')
            for value in ('false', '', 'True', 'error'):
                self.assertEqual(self.route(**{flag: value})['full'], 'true')

    def test_deferred_candidate_checks_still_run(self):
        self.assertIn('--defer-checks', self.jobs['candidate'])
        self.assertIn('scripts/ci_catalog.py check-inputs', self.jobs['inputs'])
        for command in ('scripts/validate_catalog.py --baseline-ref "$BASE_SHA"',
                        'scripts/validate_shared_tags.py', 'scripts/catalog_snapshot.py verify --root .'):
            self.assertIn(command, self.jobs['catalog-checks'])
        for name in ('regression', 'jobs-tests', 'catalog-checks'):
            self.assertIn('needs: [scope, candidate]', self.jobs[name])
            self.assertIn('uses: ./.github/actions/restore-ci-candidate', self.jobs[name])
            self.assertIn('archive-sha256: ${{ needs.candidate.outputs.archive_sha256 }}', self.jobs[name])
        for name in ('regression', 'jobs-tests'):
            self.assertIn('Confirm the tests left the candidate unchanged', self.jobs[name])

    def test_jobs_that_run_node_pin_its_version(self):
        # The catalog build, regression tests and UI staging call Node indirectly.
        node_commands = re.compile(r'\b(?:node --test|npm )|ci_catalog\.py prepare|pytest tests |ui_release\.py stage')
        users = {name for name, job in self.jobs.items() if node_commands.search(job)}
        self.assertEqual(users, {'node-tests', 'candidate', 'regression', 'scoped'})
        for name in users:
            self.assertRegex(self.jobs[name], r'uses: actions/setup-node@v4\n        with:\n          node-version: "22"')
