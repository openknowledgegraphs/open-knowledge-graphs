"""Excluded subclass branches stay out of class queries; cohort jumps fail fast (#666)."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import fetch_data as f
import semantic_config as sc
import wikidata_classification_audit as audit

CONTROLLED_VOCABULARY = 'Q1469824'
SUBJECT_HEADING = 'Q1128340'


class SubclassExclusion(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mappings = sc.load_source_mappings()

    def mapping(self, qid):
        return next(m for m in self.mappings.class_mappings if m.source_class_id == qid)

    def test_controlled_vocabulary_excludes_subject_heading_branch(self):
        self.assertEqual(self.mapping(CONTROLLED_VOCABULARY).excluded_subclass_ids, (SUBJECT_HEADING,))

    def test_excluded_branch_is_cut_at_the_direct_type(self):
        query = f.build_type_base_query(CONTROLLED_VOCABULARY, self.mappings)
        self.assertIn(f'?sourceMemberType wdt:P279* wd:{CONTROLLED_VOCABULARY} .', query)
        self.assertIn('FILTER NOT EXISTS', query)
        self.assertIn(f'wd:{SUBJECT_HEADING}', query)
        self.assertNotIn('?sourceMemberType', query.split('WHERE', 1)[0])

    def test_audit_query_uses_the_same_membership(self):
        query = audit.build_audit_query(CONTROLLED_VOCABULARY, self.mappings)
        self.assertIn(f'wd:{SUBJECT_HEADING}', query)

    def test_classes_without_exclusions_keep_the_path_query(self):
        for mapping in self.mappings.class_mappings_for(f.ONTOLOGIES_DATASET):
            if mapping.excluded_subclass_ids:
                continue
            with self.subTest(qid=mapping.source_class_id):
                query = f.build_type_base_query(mapping.source_class_id, self.mappings)
                path = f.wikidata_class_path(self.mappings, f.ONTOLOGIES_DATASET, mapping.source_class_id)
                self.assertIn(f'?item {path} wd:{mapping.source_class_id} .', query)
                self.assertEqual('FILTER NOT EXISTS' in query, mapping.exclude_class_items)

    def test_invalid_exclusions_rejected(self):
        exclusion = f'okg:excludedSubclassId "{SUBJECT_HEADING}" ;'
        changes = [
            f'okg:excludedSubclassId "invalid" ;',
            f'okg:excludedSubclassId "{CONTROLLED_VOCABULARY}" ;',
            exclusion + '\n    okg:includeSubclasses false ;',
        ]
        text = sc.SOURCES_PATH.read_text()
        self.assertEqual(text.count(exclusion), 1)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'sources.ttl'
            for new in changes:
                with self.subTest(new=new):
                    path.write_text(text.replace(exclusion, new))
                    with self.assertRaises(sc.SemanticConfigError):
                        sc.load_source_mappings(path)


class CohortGrowthGuard(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.baseline = Path(self.directory.name) / 'ontologies.json'
        self.baseline.write_text(json.dumps({'items': [{} for _ in range(100)]}))

    def tearDown(self):
        self.directory.cleanup()

    def test_growth_within_limit_passes(self):
        f.check_cohort_growth('Resource', 200, self.baseline, {})

    def test_jump_fails_and_names_largest_classes(self):
        with self.assertRaisesRegex(f.WDQSError, r'grew from 100 to 39000.*Q1469824=38900'):
            f.check_cohort_growth('Resource', 39000, self.baseline, {'Q1469824': 38900, 'Q324254': 100})

    def test_missing_baseline_skips(self):
        f.check_cohort_growth('Resource', 39000, self.baseline.with_name('absent.json'), {})

    def test_zero_limit_disables(self):
        with patch.object(f, 'COHORT_GROWTH_LIMIT', 0.0):
            f.check_cohort_growth('Resource', 39000, self.baseline, {})


if __name__ == '__main__':
    unittest.main()
