from pathlib import Path
import json
import sys
from tempfile import TemporaryDirectory
import unittest

from rdflib import Graph, URIRef, Literal, RDF
from pyshacl import validate

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import catalog_uses as uses
import use_roles
from catalog_section import section
from semantic_config import OKG


class RoleReplay(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root / 'curation/accepted-use-roles.json'
        self.path.parent.mkdir()
        self.entry = dict(subjectQid='Q1', targetQid='Q2', role='indexedUsing',
                          sourceUrl='https://example.org/fields', status='accepted',
                          evidence='Index field contains vocabulary terms.', scope='Index')
        self.graph = Graph()
        self.subject, self.target = [URIRef(uses.CATALOG[0] + name + '/') for name in ('a', 'b')]
        for i, (page, kind) in enumerate([(self.subject, OKG.Registry), (self.target, OKG.Thesaurus)], 1):
            self.graph.add((page, RDF.type, kind))
            self.graph.add((page, OKG.title, Literal(str(i))))
            self.graph.add((page, OKG.wikidataId, URIRef('https://www.wikidata.org/wiki/Q' + str(i))))
        self.entity = URIRef('http://www.wikidata.org/entity/Q2')

    def replay(self, rows):
        self.path.write_text(json.dumps(rows))
        uses.normalize_catalogs(self.root, {'resource': self.graph}, {})
        uses.validate(self.graph, uses.Identities(self.graph), {}, self.root)
        return uses.projection(self.graph, self.subject)

    def test_union_replay_retirement_and_shacl(self):
        self.graph.add((self.subject, OKG.uses, self.entity))
        rows = [self.entry, dict(self.entry, role='classifiedUsing')]
        edges = self.replay(rows)
        self.assertEqual(len(edges), 1)
        self.assertEqual(edges[0]['relationships'], ['classifiedUsing', 'indexedUsing'])
        self.assertEqual(len(edges[0]['sources']), 3)
        self.assertEqual(self.replay(rows), edges)
        schema = Graph().parse(ROOT / 'ontology.ttl')
        valid, _, report = validate(self.graph + schema, shacl_graph=schema, inference='none')
        self.assertTrue(valid, report)
        self.assertNotIn('relationships', self.replay([])[0])
        self.assertFalse(list(self.graph.subjects(RDF.type, OKG.UseRoleEvidence)))

    def test_no_promotion_to_wikidata(self):
        self.replay([self.entry])
        self.assertFalse(list(self.graph.objects(self.subject, OKG.sourceUses)))
        self.assertEqual(self.replay([]), [])

    def test_fail_closed(self):
        for overrides in (dict(status='supported'), dict(targetQid='Q1'), dict(role='mappedTo'),
                          dict(sourceUrl='file:///private/report.json'), dict(privateNotes='private')):
            with self.assertRaises(ValueError):
                self.replay([dict(self.entry, **overrides)])

    def test_placement(self):
        self.assertEqual(section({'types':['KnowledgeGraph']}), 'datasets')
        for concept in ('Ontology', 'Taxonomy', 'ControlledVocabulary'):
            item = {'types':['KnowledgeGraph', concept], 'uses':[{'id':'Q2'}]}
            self.assertEqual(section(item), 'resources')
            item['uses'][0]['relationships'] = ['indexedUsing']
            self.assertEqual(section(item), 'datasets')
