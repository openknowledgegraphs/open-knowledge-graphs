"""Capabilities survive retained snapshots and explain recommendations without admission."""
import json
import shutil
import sys
from pathlib import Path

from rdflib import Graph, Literal, URIRef
from rdflib.namespace import RDF, DCTERMS, SKOS
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'scripts'))
import benchmark_capabilities as caps
import fetch_data
import related_resources as related
import generate_pages

O = caps.OKG


def record(g, qid, slug, kind='resource'):
    s = URIRef(f'https://openknowledgegraphs.com/{kind}/{slug}/')
    for p, value in [(RDF.type, O.Benchmark if kind == 'resource' else O.Software), (O.wikidataId, URIRef('http://www.wikidata.org/entity/'+qid)), (O.title, Literal(slug)), (O.description, Literal('Fixture with enough documentation for a benchmark page.')), (O.homepage, URIRef('https://example.org/'+slug))]:
        g.add((s,p,value))
    return s


def test_complete_curated_scope_and_reuse():
    vocab, rows = caps.assignments()
    assert len(rows) == 59
    assert not {'Q142743660', 'Q140706026'} & rows.keys()  # evaluation software
    activities = Graph().parse(ROOT/'vocabularies/activities.ttl')
    for term in vocab.subjects(RDF.type, O.BenchmarkCapability):
        if '/activities/' in str(term):
            assert (term, RDF.type, O.Activity) in activities


def test_reprojection_is_idempotent_and_never_admits_records(tmp_path):
    for directory in ['curation','vocabularies']:
        (tmp_path/directory).mkdir()
        shutil.copy(ROOT/directory/'benchmark-capabilities.ttl', tmp_path/directory/'benchmark-capabilities.ttl')
    (tmp_path/'data').mkdir()
    g=Graph();s=record(g,'Q140706027','krown');untagged=record(g,'Q123','other')
    before=set(g.subjects(O.wikidataId,None))
    g.serialize(tmp_path/'data/ontologies.ttl',format='turtle')
    payload={'generatedAt':'2026-12-17T00:00:00Z','items':[{'canonicalUrl':str(s)},{'canonicalUrl':str(untagged),'evaluatesCapabilities':[{'id':'obsolete'}]}]}
    (tmp_path/'data/ontologies.json').write_text(json.dumps(payload))
    caps.refresh(tmp_path)
    once=json.loads((tmp_path/'data/ontologies.json').read_text())
    caps.refresh(tmp_path)
    assert once == json.loads((tmp_path/'data/ontologies.json').read_text())
    rebuilt=Graph().parse(tmp_path/'data/ontologies.ttl')
    # Reviews have their own identity; only catalog record subjects count.
    assert {x for x in rebuilt.subjects(O.wikidataId,None) if '/resource/' in str(x)} == before
    assert once['items'][0]['evaluatesCapabilities']
    assert 'evaluatesCapabilities' not in once['items'][1]
    assert not list(rebuilt.objects(s,O.hasActivity))
    # Removing a decision clears stale published capabilities on next assembly.
    c=Graph().parse(tmp_path/'curation/benchmark-capabilities.ttl')
    node=caps.assignments(tmp_path)[1]['Q140706027'][0];c.remove((node,None,None))
    c.serialize(tmp_path/'curation/benchmark-capabilities.ttl',format='turtle')
    caps.refresh(tmp_path)
    assert 'evaluatesCapabilities' not in json.loads((tmp_path/'data/ontologies.json').read_text())['items'][0]


def test_shared_capability_recommendation_has_graph_evidence_and_page():
    g=Graph();left=record(g,'Q142744996','anatomy');right=record(g,'Q142745001','multifarm');different=record(g,'Q142747293','wikikg')
    software=record(g,'Q140706026','iguana','software')
    caps.apply(g)
    assert not list(g.objects(software,O.evaluatesCapability))
    related.add_related_resources(g,'resource',eligible_urls={str(left),str(right),str(different),str(software)})
    entries=related.project_recommendations(g,left)
    assert entries[0]['canonicalUrl']==str(right)
    assert entries[0]['reason']['code']=='shared_capability'
    assert entries[0]['reason']['text']=='Tests the same capability: Ontology alignment'
    assert all(p['predicate']==str(O.evaluatesCapability) for p in entries[0]['reason']['path'])
    related.validate_recommendations(g)
    items=fetch_data.extract_items_from_graph(g,{O.Benchmark},False,{O.Benchmark:'Benchmark'})
    item=next(x for x in items if x['canonicalUrl']==str(left))
    assert item['evaluatesCapabilities'][0]['id']=='alignment'
    html=generate_pages.make_page(item,'resource','anatomy')
    assert '>Evaluates</h2>' in html
    assert '>Tests the same capability</span>' in html
    assert '>Ontology alignment</span>' in html
    assert 'capability=alignment' in html
    assert str(O.evaluatesCapability) in html


def test_missing_evidence_rejected(tmp_path):
    for directory in ['curation','vocabularies']:
        (tmp_path/directory).mkdir()
        shutil.copy(ROOT/directory/'benchmark-capabilities.ttl',tmp_path/directory/'benchmark-capabilities.ttl')
    p=tmp_path/'curation/benchmark-capabilities.ttl';g=Graph().parse(p)
    node=next(g.subjects(RDF.type,O.BenchmarkCapabilityReview));g.remove((node,DCTERMS.source,None));g.serialize(p,format='turtle')
    with pytest.raises(ValueError, match='evidence'):
        caps.assignments(tmp_path)


def test_full_batch_projection_and_schema_contract():
    import validate_catalog
    g=Graph()
    rows=caps.assignments()[1]
    for qid in rows:
        record(g,qid,qid.lower())
    caps.apply(g)
    caps.validate_graph(g)
    assert not list(g.triples((None, SKOS.definition, None)))
    assert not list(g.triples((None, SKOS.inScheme, None)))
    report=validate_catalog.ValidationReport()
    validate_catalog.validate_declared_schema_terms(Graph().parse(ROOT/'ontology.ttl'),[g],report)
    assert not report.errors
    items=fetch_data.extract_items_from_graph(g,{O.Benchmark},False,{O.Benchmark:'Benchmark'})
    assert len(items)==59
    assert all(item['evaluatesCapabilities'] for item in items)
    # QA and completion remain distinct, even within one editorial collection.
    by_qid={item['wikidataId'].rsplit('/',1)[-1]:item for item in items}
    assert by_qid['Q142747293']['evaluatesCapabilities'] != by_qid['Q142742147']['evaluatesCapabilities']
    for item in items:
        page=generate_pages.make_page(item,'resource',item['wikidataId'].rsplit('/',1)[-1].lower())
        assert '>Evaluates</h2>' in page


def test_no_topic_only_or_software_capability_match():
    g=Graph();left=record(g,'Q142744996','anatomy');right=record(g,'Q142747293','wikikg');software=record(g,'Q140706026','iguana','software')
    caps.apply(g)
    # Even an accidental software triple cannot produce an evaluates explanation.
    term=next(g.objects(left,O.evaluatesCapability));g.add((software,O.evaluatesCapability,term))
    for target in [right,software]:
        result=related.score_pair(related.features_for_resource(g,left),related.features_for_resource(g,target))
        assert 'shared_capability' not in result.qualifying_reasons
    with pytest.raises(ValueError,match='projection'):
        caps.validate_graph(g)


def test_generated_recommendations_conform_to_published_shacl():
    from pyshacl import validate
    g=Graph()
    left=record(g,'Q142744996','anatomy')
    right=record(g,'Q142745001','multifarm')
    caps.apply(g)
    related.add_related_resources(g,'resource',eligible_urls={str(left),str(right)})
    assert set(g.objects(None,O.reasonCode)) == {Literal('shared_capability')}
    # Validate generated recommendation nodes with the real published shape.
    schema=Graph().parse(ROOT/'ontology.ttl')
    conforms, _, report = validate(g, shacl_graph=schema,
                                  use_shapes=[str(O.RecommendationShape)])
    assert conforms, report
    # Unknown reason codes must still fail the allowlist.
    node=next(g.subjects(RDF.type,O.Recommendation))
    g.set((node,O.reasonCode,Literal('unrecognized_reason')))
    conforms, _, _ = validate(g, shacl_graph=schema,
                             use_shapes=[str(O.RecommendationShape)])
    assert not conforms
