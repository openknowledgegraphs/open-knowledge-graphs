"""Reviewed display names survive replay without changing source evidence/identity."""
import json
import sys
from pathlib import Path
from unittest.mock import patch

from rdflib import Graph, Literal, URIRef
from rdflib.namespace import RDF

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import display_labels as labels
import fetch_data as fetch
import shared_tags
import related_resources as related
import generate_pages
from semantic_config import OKG

ROOT = Path(__file__).resolve().parents[1]
ROWS = [('Q142647092', 'graphrag-bench', 'Xiang'),
        ('Q142647093', 'graphrag-bench-q142647093', 'Xiao')]


def fixture():
    graph = Graph()
    for qid, slug, author in ROWS:
        subject = URIRef('https://openknowledgegraphs.com/resource/' + slug + '/')
        graph.add((subject, RDF.type, OKG.Benchmark))
        graph.add((subject, OKG.title, Literal('GraphRAG-Bench')))
        graph.add((subject, OKG.wikidataId, URIRef('http://www.wikidata.org/entity/' + qid)))
        graph.add((subject, OKG.homepage, URIRef('https://example.org/' + qid)))
        graph.add((subject, OKG.description, Literal('A graph retrieval benchmark.')))
    return graph


def project(graph):
    return fetch.extract_items_from_graph(graph, {OKG.Benchmark}, False, {OKG.Benchmark: 'Benchmark'})


def test_replay_preserves_identity_evidence_and_page_titles():
    original = fixture()
    before = {r['wikidataId']: r for r in project(original)}
    for _ in range(2):
        graph = Graph().parse(data=original.serialize(format='turtle'), format='turtle')
        labels.apply(graph)
        labels.apply(graph)  # publication replay is idempotent
        after = {r['wikidataId']: r for r in project(graph)}
        for qid, slug, author in ROWS:
            key = 'http://www.wikidata.org/entity/' + qid
            row = after[key]
            assert row['title'] == f'GraphRAG-Bench ({author} et al.)'
            assert row['sourceTitle'] == 'GraphRAG-Bench'
            assert 'GraphRAG-Bench' in row['aliases']
            assert row['canonicalUrl'] == before[key]['canonicalUrl']
            assert shared_tags.fields(row, 'resource') == shared_tags.fields(before[key], 'resource')
            assert graph.value(URIRef(row['canonicalUrl']), OKG.title) == Literal('GraphRAG-Bench')
            html = generate_pages.make_page(row, 'resource', slug)
            assert f'<h1 class="detail-title">{row["title"]}</h1>' in html
            assert f'<title>{row["title"]} - Open Knowledge Graphs</title>' in html
        assert set(graph) - set(original) == set(graph.triples((None, OKG.displayTitle, None)))


def test_old_snapshot_and_upstream_rename_are_not_overridden():
    graph = fixture()
    assert all(row['title'] == 'GraphRAG-Bench' for row in project(graph))
    labels.apply(graph)
    subject = next(graph.subjects(OKG.displayTitle, None))
    graph.set((subject, OKG.title, Literal('Official new name')))
    labels.apply(graph)
    assert labels.title(graph, subject) == 'Official new name'
    assert not list(graph.objects(subject, OKG.displayTitle))


def test_removed_review_reverts_display(tmp_path):
    graph = fixture()
    labels.apply(graph)
    labels.apply(graph, tmp_path)
    assert not list(graph.triples((None, OKG.displayTitle, None)))


def test_related_card_keeps_distinct_name_and_stored_evidence():
    graph = fixture()
    labels.apply(graph)
    first, second = [URIRef('https://openknowledgegraphs.com/resource/' + slug + '/') for _,slug,_ in ROWS]
    from types import SimpleNamespace
    reason = {'code': 'same_type', 'direction': 'symmetric', 'text': 'Same resource type: Benchmark', 'path': []}
    with patch.object(related, 'primary_reason', return_value=reason), patch.object(related.organizations, 'support', return_value=[]):
        related.write_recommendation(graph, graph, SimpleNamespace(subject=str(first), candidate=str(second)), 1)
    graph.add((first, OKG.relatedTo, second))
    entry = related.project_recommendations(graph, first)[0]
    assert entry['title'] == 'GraphRAG-Bench (Xiao et al.)'
    assert entry['canonicalUrl'] == str(second)
    assert entry['reason'] == reason


def test_display_change_does_not_create_catalog_events(tmp_path):
    import catalog_events
    (tmp_path / 'data').mkdir()
    graph = fixture()
    path = tmp_path / 'data/ontologies.json'
    path.write_text(json.dumps({'items': project(graph)}))
    catalog_events.synchronize(tmp_path, '2026-12-18T00:00:00Z')
    old = catalog_events.load(tmp_path)
    identities = set(old.subjects(RDF.type, OKG.CatalogIdentity))
    events = set(old.subjects(RDF.type, OKG.CatalogEvent))
    labels.apply(graph)
    path.write_text(json.dumps({'items': project(graph)}))
    catalog_events.synchronize(tmp_path, '2026-12-18T01:00:00Z')
    new = catalog_events.load(tmp_path)
    assert set(new.subjects(RDF.type, OKG.CatalogIdentity)) == identities
    assert set(new.subjects(RDF.type, OKG.CatalogEvent)) == events


def test_stored_benchmark_classification_input_is_unchanged():
    data = json.loads((ROOT / 'data/ontologies.json').read_text())
    graph = Graph().parse(ROOT / 'data/ontologies.ttl')
    original = {row['wikidataId'].rsplit('/', 1)[-1]: row for row in data['items']}
    labels.apply(graph)
    projected = {row['wikidataId'].rsplit('/', 1)[-1]: row for row in project(graph)}
    for qid, slug, _ in ROWS:
        key = qid
        assert shared_tags.fields(projected[key], 'resource') == shared_tags.fields(original[key], 'resource')
        assert projected[key]['canonicalUrl'] == original[key]['canonicalUrl']
        assert projected[key].get('category') == original[key].get('category')
        assert projected[key].get('evaluatesCapabilities') == original[key].get('evaluatesCapabilities')


def test_emitted_display_property_passes_catalog_schema_validation():
    from validate_catalog import ValidationReport, validate_declared_schema_terms
    graph = fixture()
    labels.apply(graph)
    # Isolate the new predicate; the fixture uses a simplified benchmark class.
    emitted = Graph()
    for triple in graph.triples((None, OKG.displayTitle, None)):
        emitted.add(triple)
    report = ValidationReport()
    validate_declared_schema_terms(Graph().parse(ROOT / 'ontology.ttl'), [emitted], report)
    assert not report.errors
