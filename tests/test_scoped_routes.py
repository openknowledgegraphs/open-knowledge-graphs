"""Changes to validation routing must always get the full run."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import textwrap
import unittest

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = '.github/workflows/validate.yml'
# Every file that holds a routing rule, and every test that guards one.
ROUTING_FILES = (
    WORKFLOW,
    'scripts/pr_validation_scope.py',
    'scripts/ui_release.py',
    'tests/test_pr_validation_scope.py',
    'tests/test_scoped_routes.py',
    'tests/test_task22_workflows.py',
    'tests/test_ui_release.py',
)
# One change that each shorter route accepts on its own.
SCOPED_CHANGES = {
    'site/index.html': {'ui_only', 'homepage_only', 'homepage_command'},
    'scripts/homepage_release.py': {'homepage_only'},
    'site/analytics.js': {'ui_only'},
    'jobs/scripts/catalog_mentions.py': {'mentions_only'},
}


def homepage_rule():
    """Return the Python the workflow runs, so the test covers the real rule."""
    step = (ROOT / WORKFLOW).read_text().split(
        '      - name: Classify dedicated homepage release changes\n', 1)[1].split('\n      - name:', 1)[0]
    return textwrap.dedent(step.split("<<'PYTHON'\n", 1)[1].split('          PYTHON', 1)[0])


class ScopedRouteTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name) / 'repo'
        self.repo.mkdir()
        self.output = Path(temp.name) / 'output'
        self.git('init', '-q')
        self.git('config', 'user.name', 'Test')
        self.git('config', 'user.email', 'test@example.com')
        for path in (*ROUTING_FILES, *SCOPED_CHANGES, 'docs/homepage-publishing.md', 'unlisted.py'):
            self.write(path, f'base content of {path}\n' * 5)
        self.base = self.commit()

    def git(self, *args):
        return subprocess.check_output(['git', '-C', str(self.repo), *args], text=True).strip()

    def write(self, path, text):
        (self.repo / path).parent.mkdir(parents=True, exist_ok=True)
        (self.repo / path).write_text(text)

    def commit(self):
        self.git('add', '-A')
        self.git('commit', '-qm', 'change')
        return self.git('rev-parse', 'HEAD')

    def routes(self):
        """Run every classifier on the last commit; return the shorter routes chosen."""
        def run(*command):
            self.output.write_text('')
            subprocess.run([sys.executable, *command], cwd=self.repo, check=True, stdout=subprocess.DEVNULL,
                           env={**os.environ, 'BASE_SHA': self.base, 'GITHUB_OUTPUT': str(self.output)})
            return {line.split('=')[0] for line in self.output.read_text().splitlines() if line.endswith('=true')}

        options = ('--base', self.base, '--output-file', str(self.output))
        chosen = run('-c', homepage_rule())
        chosen |= run(str(ROOT / 'scripts/ui_release.py'), 'classify', '--repository', '.', *options)
        chosen |= run(str(ROOT / 'scripts/pr_validation_scope.py'), '--repository', '.', *options)
        if run(str(ROOT / 'scripts/homepage_release.py'), 'classify', '--source', '.', *options):
            chosen.add('homepage_command')
        return chosen

    def change(self, *paths):
        self.git('reset', '-q', '--hard', self.base)
        for path in paths:
            self.write(path, 'changed\n')
        self.commit()
        return self.routes()

    def test_scoped_changes_keep_their_shorter_route(self):
        for path, expected in SCOPED_CHANGES.items():
            with self.subTest(path=path):
                self.assertEqual(self.change(path), expected)
        self.assertIn('homepage_only', self.change('site/index.html', 'docs/homepage-publishing.md'))

    def test_routing_changes_always_get_the_full_run(self):
        for routing_file in ROUTING_FILES:
            for path in SCOPED_CHANGES:
                with self.subTest(routing_file=routing_file, with_change=path):
                    self.assertEqual(self.change(path, routing_file), set())

    def test_moving_an_unlisted_file_onto_a_homepage_path_gets_the_full_run(self):
        self.git('rm', '-q', 'site/index.html')
        self.base = self.commit()
        self.git('mv', 'unlisted.py', 'site/index.html')
        self.commit()
        self.assertEqual(self.routes(), set())


if __name__ == '__main__':
    unittest.main()
