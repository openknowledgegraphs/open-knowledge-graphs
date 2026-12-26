"""Offline regressions for job-only classification and review precedence."""
import copy
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))

import classification_review as review
import job_tagging as jobs
import shared_tags as tags

NEO = tags.BASE + 'software/neo4j/'
AWS = tags.BASE + 'software/amazon-neptune/'
ONTOLOGY = tags.BASE + 'vocabularies/activities/ontology-engineering'


class JobTaggingTests(unittest.TestCase):
    def setUp(self):
        self.terms = {
            target: dict(id=target, label=name, dimension=dim, aliases=[], broader=[])
            for target, name, dim in [
                (NEO, 'Neo4j', 'tools'), (AWS, 'Amazon Neptune', 'tools'),
                (ONTOLOGY, 'Ontology engineering', 'activities')]
        }
        bindings = {term['label']: {'id': target, 'meaning': review.semantics(term)}
                    for target, term in self.terms.items()}
        batch = patch.object(jobs, 'review_batch', return_value={'jobs': {}, 'terms': bindings})
        batch.start()
        self.addCleanup(batch.stop)
        self.description = 'Experience with Neo4j or Amazon Neptune is preferred.'
        self.r = dict(kind='jobs', subject=tags.BASE + 'jobs/live/job/example',
                      raw=dict(id='example', active=True, classification='qualified'),
                      candidates=[NEO, AWS], fields={'description': self.description},
                      overrides={}, assessment_status='pending')
        self.batch = {'terms': {'Neo4j': {'id': NEO, 'meaning': review.semantics(self.terms[NEO])}},
                      'jobs': {'example': {'inputHash': tags.digest(self.r['fields']),
                                           'spans': {'Neo4j': ['description', 0, len(self.description)]},
                                           'outcome': 'complete'}}}

    def test_automatic_matches_are_provisional_and_keep_alternatives(self):
        rows = jobs.enrich(self.r, [], self.terms)
        self.assertEqual({a['target'] for a in rows}, {NEO, AWS})
        self.assertEqual(self.r['assessment_status'], 'pending')
        for row in rows:
            self.assertEqual(row['requirementGroup'], self.description)
            self.assertEqual(row['requirementStatus'], 'unspecified')
            self.assertEqual(row['method'], jobs.RULE_METHOD)
        self.assertEqual(jobs.enrich(self.r, rows, self.terms), rows)
        self.r['fields']['description'] = 'Experience with spreadsheets.'
        self.assertEqual(jobs.enrich(self.r, rows, self.terms), [])

    def test_examples_keep_the_requirement_context(self):
        self.r['fields']['description'] = (
            'Our company is hiring. • Experience with graph databases (e.g. Neo4j or Amazon Neptune).')
        rows = jobs.enrich(self.r, [], self.terms)
        self.assertEqual({a['target'] for a in rows}, {NEO, AWS})

    def test_conflicting_title_and_sales_context(self):
        self.r['fields'] = dict(title='Neo4j Engineer', description=(
            'Job Title: Sales Manager. Develop a territory plan for Neo4j.'))
        self.assertEqual(jobs.enrich(self.r, [], self.terms), [])

    def test_no_implicit_company_skills_or_ambiguous_aliases(self):
        for text in ['Our team uses Neo4j.', 'No Neo4j experience required.',
                     'At Neo4j, you will develop a product.', 'Neo4j® is a trademark.',
                     'We build software using Neo4j.', 'Experience with Neo4j-like tools.']:
            self.r['fields']['description'] = text
            self.assertEqual(jobs.enrich(self.r, [], self.terms), [], text)
        self.terms[AWS]['aliases'] = ['Neo4j']
        self.r['fields']['description'] = 'Experience with Neo4j.'
        self.assertEqual(jobs.enrich(self.r, [], self.terms), [])

    def test_same_name_different_meaning_is_not_automatic_evidence(self):
        self.terms[NEO]['definition'] = 'Changed meaning'
        self.r['candidates'] = [NEO]
        self.assertEqual(jobs.enrich(self.r, [], self.terms), [])

    def test_stale_review_cannot_fall_through_to_rules(self):
        stale = {'subject': self.r['subject'], 'reviewedAt': '2026-12-25',
                 'id': 'old', 'version': 'obsolete'}
        rows = review.prepare_record(ROOT, self.r, self.terms, {}, [stale], {})
        self.assertEqual(rows, [])

    def test_activity_is_independent_of_tool_candidates(self):
        self.r['fields']['title'] = 'Senior Ontology Engineer'
        self.r['candidates'] = []
        rows = jobs.enrich(self.r, [], self.terms)
        self.assertEqual([(a['target'], a['field']) for a in rows], [(ONTOLOGY, 'title')])

    def test_never_replace_prior_or_ineligible_assessments(self):
        for status in ('complete', 'reviewed-empty', 'deferred', 'excluded-not-match', 'excluded-inactive'):
            self.assertEqual(jobs.enrich(dict(self.r, assessment_status=status), [], self.terms), [])
        self.assertEqual(jobs.enrich(dict(self.r, kind='software'), [], self.terms), [])
        self.assertEqual(jobs.enrich(dict(self.r, overrides={'protected': 1}), [], self.terms), [])
        self.assertEqual(jobs.enrich(dict(self.r, applied_review='review'), [], self.terms), [])
        previous = [{'target': NEO, 'method': 'human-review'}]
        self.assertEqual(jobs.enrich(self.r, previous, self.terms), previous)

    def test_review_binds_identity_source_and_semantics(self):
        def match():
            return jobs.reviewed_rows(self.r, self.terms, self.batch, [])
        self.assertEqual(match()[0]['quote'], self.description)
        self.r['raw']['id'] = 'different'
        self.assertIsNone(match())
        self.r['raw']['id'] = 'example'
        self.r['fields']['title'] = 'Different'
        self.assertIsNone(match())
        del self.r['fields']['title']
        self.r['candidates'] = []
        self.assertIsNone(match())
        self.r['candidates'] = [NEO]
        self.terms[NEO]['definition'] = 'Changed meaning'
        self.assertIsNone(match())

    def test_prior_target_set_must_match_before_partial_review_completes(self):
        self.batch['jobs']['example']['retain'] = [AWS]
        previous = [{'target': AWS, 'method': 'human-review'}]
        with patch.object(jobs, 'review_batch', return_value=self.batch):
            rows = jobs.enrich(self.r, previous, self.terms)
            self.assertEqual(rows[0], previous[0])
            self.assertEqual(rows[1]['target'], NEO)
            self.assertEqual(self.r['assessment_status'], 'complete')
            self.assertIsNone(jobs.reviewed_rows(self.r, self.terms, self.batch, []))

    def test_review_and_reviewed_empty_precede_automatic_matches(self):
        for outcome in ('complete', 'reviewed-empty'):
            batch = copy.deepcopy(self.batch)
            batch['jobs']['example']['outcome'] = outcome
            if outcome == 'reviewed-empty':
                batch['jobs']['example']['spans'] = {}
            with patch.object(jobs, 'review_batch', return_value=batch):
                r = copy.deepcopy(self.r)
                rows = review.prepare_record(ROOT, r, self.terms, {}, [], {})
                self.assertEqual(r['assessment_status'], outcome)
                self.assertEqual(len(rows), int(outcome == 'complete'))

    def test_rejected_override_cannot_be_revived_by_automatic_tagging(self):
        key = (self.r['subject'], NEO)
        rows = review.prepare_record(ROOT, self.r, self.terms, {}, [], {
            key: {'reviewState': 'rejected', 'sourceField': 'description'}})
        self.assertEqual(rows, [])

    def test_production_rules_distinguish_the_graphrag_activity_from_software(self):
        batch = tags.read(jobs.REVIEW_PATH)
        concept = batch['terms']['GraphRAG']['id']
        self.assertEqual(concept, tags.BASE + 'vocabularies/activities/graphrag')
        terms = {t['id']: t for t in tags.read(ROOT / 'data/tag-vocabularies.json')['terms']}
        self.r['fields'] = {'description': 'Experience with GraphRAG and entity resolution.'}
        self.r['candidates'] = [tags.BASE + 'software/graphrag/']
        rows = jobs.automatic_rows(self.r, terms, batch['terms'])
        self.assertEqual({r['target'] for r in rows},
                         {concept, batch['terms']['Entity resolution']['id']})

    def test_portable_decisions_are_bounded_and_do_not_store_descriptions(self):
        batch = tags.read(jobs.REVIEW_PATH)
        for job in batch['jobs'].values():
            self.assertEqual(set(job) - {'retain'}, {'inputHash', 'outcome', 'spans'})
            self.assertRegex(job['inputHash'], r'^[0-9a-f]{64}$')
            self.assertEqual(job['outcome'], 'complete' if job['spans'] or job.get('retain')
                             else 'reviewed-empty')
            for label, (field, start, end) in job['spans'].items():
                self.assertIn(label, batch['terms'])
                self.assertIn(field, ('title', 'description', 'qualifications', 'responsibilities'))
                self.assertTrue(0 <= start < end)
