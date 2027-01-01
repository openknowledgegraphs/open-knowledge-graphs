import json
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import uri_migrations as migrations
import validate_catalog

ROW = {'dataset':'resource','qid':'Q123','from':'old-name','to':'new-name'}


class UriMigrationTests(unittest.TestCase):
    def test_migration_is_idempotent_and_rejects_collisions(self):
        registry={'resource':{'Q123':'old-name'}}
        migrations.apply_migrations(registry,[ROW])
        migrations.apply_migrations(registry,[ROW])
        self.assertEqual(registry['resource']['Q123'],'new-name')
        for slug in ['old-name','new-name']:
            with self.assertRaises(ValueError):
                migrations.apply_migrations({'resource':{'Q123':'old-name','Q456':slug}},[ROW])
        with self.assertRaises(ValueError):
            migrations.apply_migrations({'resource':{'Q123':'unexpected'}},[ROW])

    def test_unapproved_changes_still_fail_registry_validation(self):
        baseline={'resource':{'Q123':'old-name'},'software':{}}
        current={'resource':{'Q123':'new-name'},'software':{}}
        payloads={'resource':{'items':[{'wikidataId':'https://www.wikidata.org/wiki/Q123','canonicalUrl':'https://openknowledgegraphs.com/resource/new-name/'}]},'software':{'items':[]}}
        report=validate_catalog.ValidationReport()
        validate_catalog.validate_registry(current,baseline,payloads,report)
        self.assertTrue(any(e.code=='uri-stability' for e in report.errors))
        report=validate_catalog.ValidationReport()
        validate_catalog.validate_registry(current,baseline,payloads,report,[ROW])
        self.assertFalse(report.errors)
        self.assertFalse(migrations.permits([ROW],'resource','Q456','old-name','new-name'))
        self.assertFalse(migrations.permits([ROW],'resource','Q123','new-name','old-name'))

    def test_redirect_requires_verified_destination_and_is_not_a_second_item(self):
        registry={'resource':{'Q123':'new-name'}}
        with self.assertRaises(ValueError):migrations.active_redirects([ROW],registry,{'resource':{}})
        pages={'resource':{'Q123':'new-name'}}
        rows=migrations.active_redirects([ROW],registry,pages)
        with tempfile.TemporaryDirectory() as directory:
            migrations.write_redirects(directory,rows)
            html=(Path(directory)/'resource/old-name/index.html').read_text()
            self.assertIn('http-equiv="refresh"',html)
            self.assertIn('rel="canonical" href="https://openknowledgegraphs.com/resource/new-name/"',html)
            self.assertIn('content="noindex"',html)
        self.assertEqual(pages,{'resource':{'Q123':'new-name'}})
        self.assertEqual(migrations.active_redirects([ROW],{'resource':{'Q123':'old-name'}},{}),[])

    def test_invalid_paths_and_chains_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);(root/'validation').mkdir()
            for rows in [[{**ROW,'from':'../escape'}], [ROW,{**ROW,'qid':'Q456','from':'new-name','to':'next'}], [ROW,ROW]]:
                (root/'validation/uri-migrations.json').write_text(json.dumps(rows))
                with self.assertRaises(ValueError):migrations.load_migrations(root)

class MergedIdentityRedirectTests(unittest.TestCase):
    def setUp(self):
        self.row = {**ROW, 'fromQid': 'Q456'}
        self.registry = {'resource': {'Q123': 'new-name', 'Q456': 'old-name'}}

    def test_merge_preserves_both_reservations_and_waits_for_refresh(self):
        self.assertFalse(migrations.permits([self.row], "resource", "Q123", "old-name", "new-name"))
        original = json.loads(json.dumps(self.registry))
        migrations.apply_migrations(self.registry, [self.row])
        self.assertEqual(self.registry, original)
        pages = {'resource': {'Q123': 'new-name', 'Q456': 'old-name'}}
        catalog = {'resource': {'Q123', 'Q456'}}
        self.assertEqual(migrations.active_redirects([self.row], self.registry, pages, catalog), [])
        # Missing source page alone is insufficient: the catalog must stop containing it.
        pages['resource'].pop('Q456')
        self.assertEqual(migrations.active_redirects([self.row], self.registry, pages, catalog), [])
        self.assertEqual(migrations.active_redirects([self.row], self.registry, pages), [])
        self.assertEqual(migrations.active_redirects([self.row], self.registry, pages,
                         {'resource': {'Q123'}}), [self.row])

    def test_merge_rejects_stale_pages_missing_target_and_registry_mismatch(self):
        catalog = {'resource': {'Q123'}}
        with self.assertRaises(ValueError):
            migrations.active_redirects([self.row], self.registry,
                {'resource': {'Q123': 'new-name', 'Q456': 'old-name'}}, catalog)
        with self.assertRaises(ValueError):
            migrations.active_redirects([self.row], self.registry, {'resource': {}}, catalog)
        for bad in [{'Q123':'new-name'}, {'Q123':'new-name','Q456':'different'},
                    {'Q123':'new-name','Q456':'old-name','Q789':'old-name'}]:
            with self.assertRaises(ValueError):
                migrations.apply_migrations({'resource': bad}, [self.row])

    def test_merge_redirect_document_and_identity_validation(self):
        pages = {'resource': {'Q123': 'new-name'}}
        rows = migrations.active_redirects([self.row], self.registry, pages, {'resource': {'Q123'}})
        with tempfile.TemporaryDirectory() as directory:
            migrations.write_redirects(directory, rows)
            html = (Path(directory)/'resource/old-name/index.html').read_text()
            self.assertIn('content="noindex"', html)
            self.assertIn('https://openknowledgegraphs.com/resource/new-name/', html)
            root=Path(directory);(root/'validation').mkdir()
            for source in ['Q123','invalid','../Q456']:
                (root/'validation/uri-migrations.json').write_text(json.dumps([{**self.row,'fromQid':source}]))
                with self.assertRaises(ValueError): migrations.load_migrations(root)


class MultipleMergedIdentityTests(unittest.TestCase):
    def test_two_sources_to_one_target_preserve_history_and_gate_independently(self):
        rows = [{**ROW, 'fromQid':'Q456'},
                {**ROW, 'fromQid':'Q789', 'from':'other-old-name'}]
        registry = {'resource':{'Q123':'new-name','Q456':'old-name','Q789':'other-old-name'}}
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory); (root/'validation').mkdir()
            path=root/'validation/uri-migrations.json'; path.write_text(json.dumps(rows))
            self.assertEqual(migrations.load_migrations(root),rows)
            migrations.apply_migrations(registry,rows)
            self.assertEqual(len(registry['resource']),3)
            pages={'resource':{'Q123':'new-name'}}
            self.assertEqual(migrations.active_redirects(rows,registry,pages,
                             {'resource':{'Q123','Q789'}}),rows[:1])
            active=migrations.active_redirects(rows,registry,pages,{'resource':{'Q123'}})
            self.assertEqual(active,rows)
            migrations.write_redirects(root,active)
            for row in rows:
                self.assertIn('/resource/new-name/',(root/'resource'/row['from']/'index.html').read_text())
            # Shared targets are only allowed for merges into the same identity.
            for bad in [rows+[rows[0]], [rows[0],{**rows[1],'qid':'Q999'}],
                        [ROW,rows[1]], [rows[0],{**rows[1],'to':'another-target'}]]:
                path.write_text(json.dumps(bad))
                with self.assertRaises(ValueError): migrations.load_migrations(root)


class CatalogSectionRedirectTests(unittest.TestCase):
    def setUp(self):
        self.row = dict(ROW, toDataset="software", to="old-name")
        self.registry = {kind: {"Q123": "old-name"} for kind in ("resource", "software")}
        self.pages = {"resource": {}, "software": {"Q123": "old-name"}}
        self.catalog = {"resource": set(), "software": {"Q123"}}

    def test_wait_for_retirement_and_preserve_reservations(self):
        rows = [self.row]
        before = json.loads(json.dumps(self.registry))
        self.assertEqual(migrations.active_redirects(rows, self.registry, self.pages), [])
        self.assertEqual(migrations.active_redirects(rows, self.registry, self.registry, self.registry), [])
        active = migrations.active_redirects(rows, self.registry, self.pages, self.catalog)
        self.assertEqual(self.registry, before)
        with tempfile.TemporaryDirectory() as directory:
            migrations.write_redirects(directory, active)
            document = (Path(directory) / "resource/old-name/index.html").read_text()
            self.assertEqual(document, migrations.redirect_document(
                "https://openknowledgegraphs.com/software/old-name/"))

    def test_reject_missing_destination_and_conflicting_ownership(self):
        for registry, pages in [
            (self.registry, {}),
            ({**self.registry, "software": {"Q456": "old-name"}}, self.pages),
            (self.registry, {**self.pages, "resource": {"Q456": "old-name"}}),
        ]:
            with self.assertRaises(ValueError):
                migrations.active_redirects([self.row], registry, pages, self.catalog)

    def test_only_resource_to_software_allowed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "validation").mkdir()
            for target in ("resource", "../other", "software"):
                row = dict(self.row, toDataset=target)
                (root / "validation/uri-migrations.json").write_text(json.dumps([row]))
                if target == "software":
                    self.assertEqual(migrations.load_migrations(root), [row])
                else:
                    with self.assertRaises(ValueError):
                        migrations.load_migrations(root)
