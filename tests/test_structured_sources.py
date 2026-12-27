import sys
from pathlib import Path
import unittest
from rdflib import Graph

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import fetch_data as f
import semantic_config as sc


class SourceDiscovery(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.maps = sc.load_source_mappings()

    def test_direct_dataset_routes(self):
        routes = {m.source_class_id for m in self.maps.class_mappings_for(f.ONTOLOGIES_DATASET)
                  if m.target_class == sc.OKG.Dataset and not m.include_subclasses}
        self.assertEqual(routes, {'Q7251500', 'Q5191437', 'Q124842935', 'Q2788747', 'Q122096037', 'Q124423623'})
        for key in routes:
            self.assertIn(f'?item wdt:P31 wd:{key} .', f.build_type_base_query(key, self.maps))

    def test_family_exclusion_only_applies_to_elevation_route(self):
        graph = Graph().parse(format='turtle', data="""
            @prefix wd: <http://www.wikidata.org/entity/> .
            @prefix wdt: <http://www.wikidata.org/prop/direct/> .
            wd:Q2788747 wdt:P279 wd:Q640492 .
            wd:Q1 wdt:P31 wd:Q2788747 .
            wd:Q2 wdt:P31 wd:Q2788747 .
            wd:Q3 wdt:P31 wd:Q2 .
        """)
        def matches(key):
            return {str(r.item).split('/')[-1] for r in graph.query(f.build_type_base_query(key, self.maps))}
        self.assertEqual(matches('Q640492'), {'Q1'})
        self.assertEqual(matches('Q2788747'), {'Q1', 'Q2'})
        self.assertIn('wdt:P31/wdt:P279* wd:Q33002955', f.build_type_base_query('Q33002955', self.maps))
