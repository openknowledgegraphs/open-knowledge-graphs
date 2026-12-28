"""Reviewed editions keep independent identities without admitting all editions."""
import json
import sys
from pathlib import Path
from rdflib import Graph, Namespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import fetch_data
import semantic_config
import uri_migrations
import historical_resources
import test_page_membership as membership

EDITIONS = {
    'Q112111570': 'Q980345', 'Q137714138': 'Q980345',
    'Q115570007': 'Q100231013', 'Q115569976': 'Q100231013',
    'Q26698591': 'Q100231013', 'Q131323408': 'Q131323055',
    'Q141440669': 'Q141440605', 'Q44955004': 'Q55806952',
    'Q5969475': 'Q45127',
}


def test_edition_only_discovery_preserves_identity_and_reserved_slug():
    mappings = semantic_config.load_source_mappings(ROOT / 'sources.ttl')
    targets = mappings.inclusion_target_map(semantic_config.ONTOLOGIES_DATASET)
    wd = Namespace('http://www.wikidata.org/entity/')
    wdt = Namespace('http://www.wikidata.org/prop/direct/')
    graph = Graph()
    for qid, parent in {**EDITIONS, 'Q999999999': 'Q980345'}.items():
        graph.add((wd[qid], wdt.P31, wd.Q3331189))
        graph.add((wd[qid], wdt.P629, wd[parent]))
    query = fetch_data.build_inclusion_base_query(tuple(targets), mappings)
    selected = {str(row.item) for row in graph.query(query)}
    # VALUES-driven discovery also returns other configured inclusions; only
    # these fixture editions are relevant to this regression.
    assert all(str(wd[q]) in selected for q in EDITIONS)
    assert str(wd.Q999999999) not in selected
    rows = [{'item': {'value': str(wd[q])}, 'matchedTypeQid': {'value': q}} for q in EDITIONS]
    records, _, _ = fetch_data.parse_ontology_rows(rows, {}, {}, {}, targets)
    registry = {'resource': {q: 'reserved-' + q.lower() for q in EDITIONS}}
    before = dict(registry['resource'])
    fetch_data.assign_slugs(records, 'resource', registry)
    assert registry['resource'] == before
    assert set(records) == {str(wd[q]) for q in EDITIONS}
    assert all(record.types == {targets[q]} for q, record in
               ((q, records[str(wd[q])]) for q in EDITIONS))
    assert not any(row.get('fromQid') in EDITIONS for row in uri_migrations.load_migrations(ROOT))


def test_confirmed_merges_generate_historical_destinations_before_redirects():
    rows = [r for r in uri_migrations.load_migrations(ROOT)
            if r.get('fromQid') in {'Q114677909', 'Q138362418', 'Q138494914', 'Q138495137'}]
    assert len(rows) == 4
    fixture = membership.PageMembershipBaselineTests()
    fixture.setUp()
    try:
        registry = {'resource': {}, 'software': {}}
        items = {}
        for row in rows:
            registry['resource'][row['fromQid']] = row['from']
            registry['resource'][row['qid']] = row['to']
            policy = historical_resources.POLICY.get(row['qid'])
            items[row['qid']] = membership.item(row['qid'], row['to'],
                policy['homepage'] if policy else 'https://purl.uniprot.org/core/')
        membership.write_json(fixture.candidate / 'validation/uri-migrations.json', rows)
        membership.write_json(fixture.candidate / 'data/uri_registry.json', registry)
        fixture.write_candidate(list(items.values()))
        fixture.run_generator(good_urls=['https://purl.uniprot.org/core/'])
        assert set(fixture.page_registry()['resource']) == set(items)
        for row in rows:
            old = (fixture.candidate / 'site/resource' / row['from'] / 'index.html').read_text()
            new = (fixture.candidate / 'site/resource' / row['to'] / 'index.html').read_text()
            assert 'http-equiv="refresh"' in old
            assert f'/resource/{row["to"]}/' in old
            assert 'http-equiv="refresh"' not in new
            if row['qid'] in historical_resources.POLICY:
                assert 'Historical resource</h2>' in new
                assert 'data-link-type="homepage"' not in new
        assert json.loads((fixture.candidate / 'data/uri_registry.json').read_text()) == registry
    finally:
        fixture.tearDown()
