"""Reviewed benchmark artifacts import without opening global benchmark discovery."""
import sys
from pathlib import Path

from rdflib import Graph, Literal, Namespace, URIRef
from rdflib.namespace import RDF, XSD
from pyshacl import validate

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import fetch_data
import generate_pages
import semantic_config
import validate_catalog

OKG = Namespace('https://openknowledgegraphs.com/ontology#')
QIDS = {'Q142647092', 'Q142647093', 'Q142647095', 'Q142647096',
        'Q142647098', 'Q142647099', 'Q142647100'}


def test_existing_reviewed_benchmarks_remain_selected():
    mappings = semantic_config.load_source_mappings()
    inclusions = mappings.inclusion_target_map(semantic_config.ONTOLOGIES_DATASET)
    assert all(inclusions[qid] == OKG.Benchmark for qid in QIDS)
    assert next(m for m in mappings.class_mappings if m.source_class_id == 'Q816747').required_subject_ids
    wd = Namespace('http://www.wikidata.org/entity/')
    wdt = Namespace('http://www.wikidata.org/prop/direct/')
    graph = Graph()
    for qid in QIDS | {'Q999999999'}:
        graph.add((wd[qid], wdt.P31, wd.Q816747))
    query = fetch_data.build_inclusion_base_query(tuple(QIDS), mappings)
    assert {str(row.item) for row in graph.query(query)} == {str(wd[q]) for q in QIDS}


def test_benchmark_identity_survives_import_and_duplicate_labels():
    mappings = semantic_config.load_source_mappings()
    rows = [{'item': {'value': 'http://www.wikidata.org/entity/' + q},
             'matchedTypeQid': {'value': q}} for q in sorted(QIDS)]
    labels = {row['item']['value']: 'GraphRAG-Bench' for row in rows}
    records, _, _ = fetch_data.parse_ontology_rows(
        rows, labels, {}, {}, mappings.inclusion_target_map(semantic_config.ONTOLOGIES_DATASET))
    assert len(records) == 7
    assert all(r.types == {OKG.Benchmark} for r in records.values())
    registry = {'resource': {}, 'software': {}}
    fetch_data.assign_slugs(records, 'resource', registry)
    assert len(set(registry['resource'].values())) == 7


def test_benchmark_requires_resource_identity():
    ontology = Graph().parse(ROOT / 'ontology.ttl')
    graph = Graph()
    subject = URIRef('https://openknowledgegraphs.com/resource/example-benchmark/')
    graph.add((subject, RDF.type, OKG.Benchmark))
    graph.add((subject, OKG.title, Literal('Example benchmark', datatype=XSD.string)))
    graph.add((subject, OKG.wikidataId, URIRef('https://www.wikidata.org/wiki/Q142647092')))
    assert validate(graph, shacl_graph=ontology)[0]
    for predicate in (OKG.title, OKG.wikidataId):
        broken = Graph()
        for triple in graph:
            if triple[1] != predicate:
                broken.add(triple)
        assert not validate(broken, shacl_graph=ontology)[0]
    assert OKG.Benchmark in validate_catalog.DATASET_SPECS['resource']['allowed_types']


def test_benchmark_detail_page_exposes_its_type_and_access_link():
    item = {'title': 'Example graph benchmark', 'description': 'Evaluates graph systems',
            'types': ['Benchmark'], 'homepage': 'https://example.org/benchmark/',
            'canonicalUrl': 'https://openknowledgegraphs.com/resource/example-benchmark/',
            'wikidataId': 'https://www.wikidata.org/wiki/Q142647092'}
    page = generate_pages.make_page(item, 'resource', 'example-benchmark')
    assert '>Benchmark<' in page
    assert item['homepage'] in page
    assert item['canonicalUrl'] in page


def test_reviewed_ir_benchmarks_import_without_false_graph_subjects():
    mappings = semantic_config.load_source_mappings()
    inclusions = mappings.inclusion_target_map(semantic_config.ONTOLOGIES_DATASET)
    qids = {'Q142741756', 'Q142741760'}
    assert all(inclusions[q] == OKG.Benchmark for q in qids)
    wd = Namespace('http://www.wikidata.org/entity/')
    wdt = Namespace('http://www.wikidata.org/prop/direct/')
    graph = Graph()
    for q in qids | {'Q999999999'}:
        graph.add((wd[q], wdt.P31, wd.Q816747))
        graph.add((wd[q], wdt.P921, wd.Q816826))
    graph.add((wd.Q120759105, wdt.P31, wd.Q29642950))
    query = fetch_data.build_inclusion_base_query(tuple(qids), mappings)
    assert {str(row.item) for row in graph.query(query)} == {str(wd[q]) for q in qids}
    rows = [{'item': {'value': str(wd[q])}, 'matchedTypeQid': {'value': q}} for q in qids]
    records, _, _ = fetch_data.parse_ontology_rows(rows, {str(wd[q]): q for q in qids}, {}, {}, inclusions)
    assert len(records) == 2
    assert all(r.types == {OKG.Benchmark} for r in records.values())
    # Domain review is maintained as source-bound decisions, not the generated
    # classifications projection (which may use an older published snapshot).
    import shared_tags
    decisions = shared_tags.load_overrides(ROOT)
    for slug in ('bright-q142741756', 'beir-benchmark-suite'):
        key = ('https://openknowledgegraphs.com/resource/' + slug + '/', str(OKG.TechnologyWeb))
        assert key in decisions



def test_bergen_remains_software_not_a_benchmark():
    mappings = semantic_config.load_source_mappings()
    software = mappings.inclusion_target_map(semantic_config.SOFTWARE_DATASET)
    resources = mappings.inclusion_target_map(semantic_config.ONTOLOGIES_DATASET)
    assert software['Q142743660'] == OKG.Software
    assert 'Q142743660' not in resources
    wd = Namespace('http://www.wikidata.org/entity/')
    wdt = Namespace('http://www.wikidata.org/prop/direct/')
    graph = Graph()
    for qid in ('Q142743660', 'Q999999999'):
        graph.add((wd[qid], wdt.P31, wd.Q188860))
        graph.add((wd[qid], wdt.P366, wd.Q121362277))
    query = fetch_data.build_inclusion_base_query(('Q142743660',), mappings)
    assert {str(row.item) for row in graph.query(query)} == {str(wd.Q142743660)}
    assert not list(graph.query(fetch_data.build_type_base_query('Q816747', mappings)))


def test_memory_benchmark_exception_does_not_admit_generic_benchmarks():
    mappings = semantic_config.load_source_mappings()
    resources = mappings.inclusion_target_map(semantic_config.ONTOLOGIES_DATASET)
    assert resources['Q142745008'] == OKG.Benchmark
    wd = Namespace('http://www.wikidata.org/entity/')
    wdt = Namespace('http://www.wikidata.org/prop/direct/')
    graph = Graph()
    for qid in ('Q142745008', 'Q999999999'):
        graph.add((wd[qid], wdt.P31, wd.Q816747))
    assert not list(graph.query(fetch_data.build_type_base_query('Q816747', mappings)))
    query = fetch_data.build_inclusion_base_query(('Q142745008',), mappings)
    assert {str(row.item) for row in graph.query(query)} == {str(wd.Q142745008)}


def test_iguana_software_does_not_become_benchmark_resource_from_uses():
    mappings = semantic_config.load_source_mappings()
    wd = Namespace('http://www.wikidata.org/entity/')
    wdt = Namespace('http://www.wikidata.org/prop/direct/')
    graph = Graph()
    graph.add((wd.Q140706026, wdt.P31, wd.Q124653107))
    graph.add((wd.Q140706026, wdt.P31, wd.Q816747))
    graph.add((wd.Q140706026, wdt.P2283, wd.Q54871))
    graph.add((wd.Q140706026, wdt.P2283, wd.Q54872))
    query = fetch_data.build_software_class_query('Q124653107', mappings)
    assert {str(row.item) for row in graph.query(query)} == {str(wd.Q140706026)}
    assert not list(graph.query(fetch_data.build_type_base_query('Q816747', mappings)))
