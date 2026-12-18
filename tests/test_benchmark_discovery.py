"""Execute the production queries against positive and negative RDF fixtures."""
import json
import sys
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import pytest
from rdflib import Graph

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import fetch_data as f
import semantic_config as sc


@pytest.fixture
def registry():
    return sc.load_source_mappings()


@pytest.fixture
def graph():
    return Graph().parse(data='''
      @prefix wd: <http://www.wikidata.org/entity/> .
      @prefix wdt: <http://www.wikidata.org/prop/direct/> .
      @prefix p: <http://www.wikidata.org/prop/> .
      @prefix ps: <http://www.wikidata.org/prop/statement/> .
      @prefix wikibase: <http://wikiba.se/ontology#> .
      wd:Q1 wdt:P31 wd:Q816747; wdt:P921 wd:Q54872, wd:Q54871 .
      wd:Q2 wdt:P31 wd:Q816747; wdt:P921 wd:Q33002955;
            wdt:P366 wd:Q17012245 .
      wd:Q3 wdt:P31 wd:Q816747; wdt:P921 wd:Q11660 .
      wd:Q4 wdt:P31 wd:Q816747; wdt:P2283 wd:Q54872 .
      wd:Q5 wdt:P31 wd:Q13442814; wdt:P921 wd:Q54872 .
      wd:Q6 wdt:P31 wd:Q43229; wdt:P366 wd:Q17012245 .
      wd:Q7 wdt:P31 wd:Q816747 .
      wd:Q8 wdt:P921 wd:Q54872; wdt:P366 wd:Q17012245 .
      wd:Q9 wdt:P31 wd:Q900; wdt:P921 wd:Q54872 .
      wd:Q900 wdt:P279 wd:Q816747 .
      wd:Q10 wdt:P31 wd:Q816747; wdt:P921 wd:Q901 .
      wd:Q901 wdt:P279 wd:Q54872 .
      wd:Q11 wdt:P31 wd:Q816747; wdt:P366 wd:Q17012245, wd:Q120971305 .
      wd:Q12 wdt:P31 wd:Q816747; wdt:P366 wd:Q11660 .
      wd:Q13 wdt:P31 wd:Q816747; wdt:P366 wd:Q54872 .
      # Deprecated/non-best statements do not appear in the truthy projection.
      wd:Q14 wdt:P31 wd:Q816747; p:P921 [ ps:P921 wd:Q54872;
                                      wikibase:rank wikibase:DeprecatedRank ] .
      wd:Q15 wdt:P31 wd:Q816747; wdt:P921 wd:Q11660;
            p:P921 [ ps:P921 wd:Q54872; wikibase:rank wikibase:NormalRank ] .
    ''', format='turtle')


def bindings(graph, query):
    return json.loads(graph.query(query).serialize(format='json'))['results']['bindings']


def test_auto_admission_and_projection(registry, graph):
    rows = bindings(graph, f.build_type_base_query('Q816747', registry))
    assert {f.binding_value(row, 'item').rsplit('/', 1)[-1] for row in rows} == {'Q1', 'Q2'}
    assert all(f.binding_value(row, 'admissionSubject') for row in rows)
    for row in rows:
        row['matchedTypeQid'] = {'value': 'Q816747'}
    labels = {row['item']['value']: 'Example' for row in rows}
    records, _, _ = f.parse_ontology_rows(rows, labels, {}, {},
                         registry.class_target_map(sc.ONTOLOGIES_DATASET))
    assert len(records) == 2  # Multiple subjects must not duplicate resources.
    assert all(r.types == {sc.OKG.Benchmark} for r in records.values())
    policy = registry.eligibility_policy_for(sc.ONTOLOGIES_DATASET)
    filtered, result = f.filter_ontology_rows(rows, replace(policy, exclusions={'Q1': None}))
    assert result.eligible_qids == {'Q2'}


def test_review_only_and_exclusions(registry, graph):
    def execute(session, query, label):
        return bindings(graph, query)
    with patch.object(f, 'run_wdqs_query', side_effect=execute):
        report = f.fetch_benchmark_review(None, registry, set())
        assert [item['qid'] for item in report['candidates']] == ['Q11']
        assert report['candidates'][0]['purposeIds'] == ['Q120971305', 'Q17012245']
        assert not f.fetch_benchmark_review(None, registry, {'Q11'})['candidates']
        policy = registry.eligibility_policy_for(sc.ONTOLOGIES_DATASET)
        excluded = replace(registry, eligibility_policies=tuple(
            replace(p, exclusions={'Q11': None}) if p == policy else p
            for p in registry.eligibility_policies))
        assert not f.fetch_benchmark_review(None, excluded, set())['candidates']


def test_failed_review_replaces_stale_report(registry, tmp_path, monkeypatch):
    path = tmp_path / 'review.json'
    path.write_text('{"status":"complete","candidates":[{"qid":"Q11"}]}')
    monkeypatch.setenv('OKG_BENCHMARK_REVIEW_PATH', str(path))
    with patch.object(f, 'run_wdqs_query', side_effect=f.WDQSError('offline')):
        f.write_benchmark_review(None, registry, set())
    report = json.loads(path.read_text())
    assert report['status'] == 'unavailable'
    assert not report['candidates']
    assert report['retrievedAt']


@pytest.mark.parametrize('change', ['empty', 'invalid', 'zero', 'software', 'subclasses', 'missing-property', 'review-property', 'mixed'])
def test_invalid_configuration_rejected(tmp_path, change):
    original = sc.SOURCES_PATH.read_text()
    prefix, rule = original.split('src:class-Q816747', 1)
    if change == 'empty':
        import re
        rule = re.sub(r'okg:requiredSubjectId[^;]+;', '', rule)
    elif change == 'invalid':
        rule = rule.replace('"Q54872"', '"not-a-qid"')
    elif change == 'zero':
        rule = rule.replace('"Q54872"', '"Q0"')
    elif change == 'missing-property':
        rule = rule.replace('okg:requiredSourcePropertyId "P921" ;', '')
    elif change == 'review-property':
        rule = rule.replace('okg:reviewSourcePropertyId "P366" ;', '')
    elif change == 'software':
        rule = rule.replace('/datasets/ontologies', '/datasets/software')
    elif change == 'subclasses':
        rule = rule.replace('includeSubclasses false', 'includeSubclasses true')
    else:
        rule = rule.replace('okg:sortOrder 125 ;', 'okg:sortOrder 125 ; okg:requiredPurposeId "Q120971305" ;')
    path = tmp_path / 'sources.ttl'
    path.write_text(prefix + 'src:class-Q816747' + rule)
    with pytest.raises(sc.SemanticConfigError):
        sc.load_source_mappings(path)


def test_rag_subject_admits_but_use_only_queues_review(registry):
    graph = Graph().parse(data='''
      @prefix wd: <http://www.wikidata.org/entity/> .
      @prefix wdt: <http://www.wikidata.org/prop/direct/> .
      wd:Q101 wdt:P31 wd:Q816747; wdt:P921 wd:Q121362277 .
      wd:Q102 wdt:P31 wd:Q816747; wdt:P366 wd:Q121362277 .
      wd:Q103 wdt:P31 wd:Q13442814; wdt:P921 wd:Q121362277 .
      wd:Q104 wdt:P31 wd:Q816747; wdt:P921 wd:Q11660 .
      wd:Q105 wdt:P31 wd:Q816747; wdt:P921 wd:Q816826 .
      wd:Q106 wdt:P31 wd:Q816747; wdt:P2283 wd:Q121362277 .
      wd:Q107 wdt:P31 wd:Q816747; wdt:P921 wd:Q121362277;
              wdt:P366 wd:Q121362277 .
    ''', format='turtle')
    rows = bindings(graph, f.build_type_base_query('Q816747', registry))
    assert {row['item']['value'].rsplit('/', 1)[-1] for row in rows} == {'Q101', 'Q107'}
    def execute(session, query, label):
        return bindings(graph, query)
    with patch.object(f, 'run_wdqs_query', side_effect=execute):
        report = f.fetch_benchmark_review(None, registry, set())
    assert [item['qid'] for item in report['candidates']] == ['Q102']
    assert report['candidates'][0]['purposeIds'] == ['Q121362277']


def test_ontology_alignment_benchmark_excludes_papers_and_subject_only_items(registry):
    graph = Graph().parse(data='''
      @prefix wd: <http://www.wikidata.org/entity/> .
      @prefix wdt: <http://www.wikidata.org/prop/direct/> .
      wd:Q201 wdt:P31 wd:Q816747; wdt:P921 wd:Q1224764 .
      wd:Q202 wdt:P31 wd:Q13442814; wdt:P921 wd:Q1224764 .
      wd:Q203 wdt:P921 wd:Q1224764 .
      wd:Q204 wdt:P31 wd:Q816747; wdt:P2283 wd:Q1224764 .
      wd:Q205 wdt:P31 wd:Q816747; wdt:P366 wd:Q1224764 .
    ''', format='turtle')
    rows = bindings(graph, f.build_type_base_query('Q816747', registry))
    assert {row['item']['value'].rsplit('/', 1)[-1] for row in rows} == {'Q201'}


def test_prepared_batch_has_source_bound_domain_reviews():
    import shared_tags as tags
    import classification_review as review
    from benchmark_capabilities import assignments
    root = Path(__file__).resolve().parents[1]
    registry = json.loads((root/'data/uri_registry.json').read_text())['resource']
    decisions = tags.load_overrides(root)
    bindings = review.correction_bindings(root, 'resource')
    terms = tags.load_vocabulary(root)[0]
    reviewed = set(assignments(root)[1])
    # These seven precede the recovered batch and retain their existing reviews.
    earlier = {'Q142647092', 'Q142647093', 'Q142647095', 'Q142647096',
               'Q142647098', 'Q142647099', 'Q142647100'}
    for qid in reviewed - earlier:
        owner = tags.BASE + 'resource/' + registry[qid] + '/'
        rows = [(key, value) for key, value in decisions.items()
                if key[0] == owner and key[1] in terms
                and terms[key[1]]['dimension'] == 'domains']
        assert len(rows) == 1, qid
        key, value = rows[0]
        binding = bindings[tags.digest([key, value])]
        assert binding['owner'] == owner
        assert binding['fieldHashes'][value['sourceField']] == tags.digest(
            tags.normalize_evidence(value['supportingText']))
    for qid, suffix in [('Q142747297', 'LifeSciences'), ('Q142742710', 'Geospatial')]:
        key = (tags.BASE + 'resource/' + registry[qid] + '/', str(tags.OKG) + suffix)
        assert key in decisions
