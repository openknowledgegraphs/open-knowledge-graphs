"""CI must reject bad inputs before regeneration or manifest sealing."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import ci_catalog
import catalog_snapshot


class CICatalogTests(unittest.TestCase):
    def test_corrupt_published_snapshot_stops_before_worktree_creation(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with patch.object(catalog_snapshot, 'verify_all_manifests',
                              side_effect=catalog_snapshot.SnapshotError('tampered snapshot')):
                with patch.object(ci_catalog, 'run') as run:
                    with self.assertRaisesRegex(catalog_snapshot.SnapshotError, 'tampered'):
                        ci_catalog.prepare(root / 'source', root / 'candidate', root / 'published', 'HEAD')
                    run.assert_not_called()

    def test_candidate_cannot_replace_or_live_inside_source_checkout(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for target in (root, root / 'candidate'):
                with self.subTest(target=target), patch.object(catalog_snapshot, 'verify_all_manifests') as verify:
                    with self.assertRaisesRegex(ValueError, 'outside'):
                        ci_catalog.prepare(root, target, root / 'published', 'HEAD')
                    verify.assert_not_called()

    def test_existing_destination_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            target = root / 'candidate'
            target.mkdir()
            sentinel = target / 'keep.txt'
            sentinel.write_text('keep')
            with self.assertRaisesRegex(ValueError, 'already exist'):
                ci_catalog.prepare(root / 'source', target, root / 'published', 'HEAD')
            self.assertEqual(sentinel.read_text(), 'keep')

    def test_mismatched_source_json_is_not_silently_regenerated(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'data').mkdir()
            (root / 'sources.ttl').write_bytes((ROOT / 'sources.ttl').read_bytes())
            for stem in ('ontologies', 'software'):
                (root / f'data/{stem}.ttl').write_text('')
                (root / f'data/{stem}.json').write_text(json.dumps({
                    'generatedAt': '2026-12-06T00:00:00Z',
                    'items': [{'wikidataId': 'https://www.wikidata.org/wiki/Q123',
                               'title': 'Record absent from RDF'}]
                }))
            with self.assertRaisesRegex(ValueError, 'projection mismatch'):
                ci_catalog.validate_inputs(root)

    def make_candidate(self, root):
        """A source repository and a rebuilt worktree with one change of each kind."""
        source, candidate = root / 'source', root / 'candidate'
        def git(*args, cwd=source):
            return subprocess.check_output(['git', *args], cwd=cwd, text=True, stderr=subprocess.DEVNULL)
        source.mkdir()
        git('init', '-q')
        git('config', 'user.name', 'Test')
        git('config', 'user.email', 'test@example.com')
        for name in ('changed.json', 'deleted.html', 'same.txt'):
            (source / name).write_text('before')
        (source / '.gitignore').write_text('/build/\n')
        git('add', '.')
        git('commit', '-qm', 'base')
        git('worktree', 'add', '--detach', str(candidate), 'HEAD')
        (candidate / 'changed.json').write_text('after')
        (candidate / 'deleted.html').unlink()
        (candidate / 'added.html').write_text('new')
        (candidate / 'build').mkdir()
        (candidate / 'build/diagnostics.json').write_text('{}')
        return source, candidate, git

    def test_restored_candidate_matches_the_packed_one(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            source, candidate, git = self.make_candidate(root)
            archive, restored = root / 'out/candidate.tar.gz', root / 'restored'
            ci_catalog.pack(candidate, archive)
            ci_catalog.restore(source, archive, restored)
            self.assertEqual(git('status', '--porcelain', cwd=restored),
                             git('status', '--porcelain', cwd=candidate))
            self.assertEqual(ci_catalog.fingerprint(restored), ci_catalog.fingerprint(candidate))
            self.assertFalse((restored / 'deleted.html').exists())
            self.assertTrue((restored / 'build/diagnostics.json').exists())
            with self.assertRaisesRegex(ValueError, 'already exist'):
                ci_catalog.restore(source, archive, restored)

    def test_candidate_from_another_revision_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            source, candidate, git = self.make_candidate(root)
            ci_catalog.pack(candidate, root / 'candidate.tar.gz')
            git('commit', '--allow-empty', '-qm', 'next')
            with self.assertRaisesRegex(ValueError, 'different source revision'):
                ci_catalog.restore(source, root / 'candidate.tar.gz', root / 'restored')
            self.assertFalse((root / 'restored').exists())

    def test_fingerprint_detects_changed_added_and_removed_files(self):
        with tempfile.TemporaryDirectory() as temp:
            _, candidate, _ = self.make_candidate(Path(temp).resolve())
            before = ci_catalog.fingerprint(candidate)
            for name, content in (('same.txt', 'edited'), ('added.html', 'edited'), ('extra.txt', 'x')):
                path = candidate / name
                original = path.read_text() if path.exists() else None
                path.write_text(content)
                self.assertNotEqual(ci_catalog.fingerprint(candidate), before, name)
                path.unlink() if original is None else path.write_text(original)
                self.assertEqual(ci_catalog.fingerprint(candidate), before)
            (candidate / 'same.txt').unlink()
            self.assertNotEqual(ci_catalog.fingerprint(candidate), before)

    def test_checks_are_deferred_only_when_requested(self):
        for defer in (False, True):
            with self.subTest(defer=defer), tempfile.TemporaryDirectory() as temp:
                root = Path(temp).resolve()
                with patch.object(catalog_snapshot, 'verify_all_manifests') as verify, \
                        patch.object(ci_catalog, 'run') as run:
                    ci_catalog.prepare(root / 'source', root / 'candidate', root / 'published', 'HEAD', defer)
                verify.assert_called_once_with(root / 'published')
                self.assertEqual('--defer-checks' in run.call_args.args, defer)


if __name__ == '__main__':
    unittest.main()
