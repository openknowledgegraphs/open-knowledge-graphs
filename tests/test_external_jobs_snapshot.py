"""External collection stays behind verification and OKG-owned projections."""
import copy
import json
from pathlib import Path
import shutil
import sys

import pytest
from rdflib import Graph, Literal, URIRef
from rdflib.namespace import RDF
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from test_dataset_snapshots import fixture
import dataset_snapshots as snapshots
import external_jobs_snapshot as external
import shared_tags as tags
import kg_jobs_contract as contract


def incoming(tmp_path):
    runtime=tmp_path/'runtime';runtime.mkdir()
    row={'id':'fixture','title':'Engineer','description':'Python expertise required.', 'active': True,
         'firstSeenAt':'2020-01-01T00:00:00Z'}
    contract.write(runtime/'jobs.json',[row]);g=Graph();owner=URIRef(tags.subject(row,'jobs'))
    g.add((owner,RDF.type,contract.SCHEMA.JobPosting))
    for field,pred in [('id',contract.SCHEMA.identifier),('title',contract.SCHEMA.title),('description',contract.SCHEMA.description)]:
        g.add((owner,pred,Literal(row[field])))
    g.serialize(runtime/'jobs.ttl',format='turtle')
    contract.write(runtime/'run.json',{'runId':'fixture-run','retrievedAt':'2026-12-01T00:00:00Z','sourceRefreshes':{'fixture':'2026-12-01T00:00:00Z'}})
    contract.write(runtime/'nightly-run.json',{'sourceResults':[{'sourceKey':'fixture','status':'retained-last-good'}]})
    contract.write(runtime/'identity-history.json',{'schemaVersion':1,'records':{'fixture':{'firstSeenAt':row['firstSeenAt']}}})
    contract.write(runtime/'input-provenance.json',{'schemaVersion':'2','producerRepository':contract.INPUT_PRODUCER,
        'producerCommit':'a'*40,'generationId':'fixture-generation','files':{}})
    bundle=tmp_path/'incoming';m=contract.seal(runtime,bundle,'b'*40)
    pin={k:m[k] for k in ['producerRepository','code','snapshotId','inputCatalog']}
    pin.update(commit='c'*40,ref=contract.REF)
    return bundle,pin


def test_collected_snapshot_becomes_normal_pinned_input(tmp_path):
    root=tmp_path/'staging';fixture(root)
    for name in ('activities.ttl','supplementary-entities.ttl'):
        shutil.copy2(external.ROOT/'vocabularies'/name,root/'vocabularies'/name)
    tags.write_json(root/'data/page_qids.json',{'resource':{},'software':{}})
    tags.write_json(root/'jobs/catalog-mention-policy.json',LINK_POLICY)
    pinned=tmp_path/'pinned';pinned.mkdir()
    selection={k:{'bootstrap':True,'commit':'d'*40} for k in snapshots.KINDS}
    tags.write_json(pinned/'selection.json',selection)
    bundle,pin=incoming(tmp_path)
    def fetch(request,dest,prior):
        assert request==pin and prior is None
        shutil.copytree(bundle,dest)
    result=external.accept(pin,root,pinned,fetch=fetch)
    assert snapshots.verify(pinned/'jobs','jobs')['schemaVersion']==2
    assert result['externalProducer']['inputCatalog']==pin['inputCatalog']
    assert result['sourceRetrievedAt']=='2026-12-01T00:00:00Z'
    assert tags.read(pinned/'selection.json')['resource']==selection['resource']
    rows=tags.read(pinned/'jobs/data/jobs/jobs.json')
    assert rows[0]['id']=='fixture' and rows[0]['firstSeenAt']=='2020-01-01T00:00:00Z'
    assert 'sharedTags' in rows[0]
    assert not (pinned/'jobs/data/jobs/raw').exists()
    assert tags.read(root/'data/jobs/identity-history.json')['records']['fixture']['firstSeenAt']==rows[0]['firstSeenAt']


def test_bad_input_cannot_mutate_staging(tmp_path):
    root=tmp_path/'staging';fixture(root);pinned=tmp_path/'pinned'
    tags.write_json(pinned/'selection.json',{'jobs':{'bootstrap':True}})
    before=(root/'data/jobs/jobs.json').read_bytes()
    bundle,pin=incoming(tmp_path)
    (bundle/'data/jobs/jobs.json').write_text('[]')
    with pytest.raises(ValueError):
        external.accept(pin,root,pinned,fetch=lambda req,dest,prior:shutil.copytree(bundle,dest))
    assert (root/'data/jobs/jobs.json').read_bytes()==before
    assert tags.read(pinned/'selection.json')=={'jobs':{'bootstrap':True}}


def test_no_checkout_mutation():
    with pytest.raises(ValueError,match='staging'):
        external.accept({},external.ROOT,external.ROOT)


LINK_POLICY = {'schemaVersion':1, 'shortAcronymAllowlist':['RDF'],
               'denylist':[], 'reviewedAliases':{}, 'disambiguationOverrides':{},
               'pageGatedAliases':{}}


@pytest.mark.parametrize('case', ['removed', 'moved', 'stale', 'valid', 'related-valid'])
def test_consumer_rebuilds_json_and_rdf_links_from_current_catalog(tmp_path, case):
    root=tmp_path/'stage';fixture(root)
    tags.write_json(root/'jobs/catalog-mention-policy.json',LINK_POLICY)
    old=tags.BASE+'resource/rdf/'
    new=tags.BASE+'resource/resource-description-framework/'
    description='Use RDF, SPARQL and Cypher to build knowledge graphs.' if case!='stale' else 'Build storage systems.'
    row={'id':'fixture','title':'Engineer','description':description,'active':True,
         'firstSeenAt':'2020-01-01T00:00:00Z','classification':'qualified',
         'catalogMentions':[{'qid':'Q54872','title':'RDF','canonicalUrl':old}],
         'jobTags':[{'label':'Obsolete','relatedCatalogPage':old}],
         'sharedTags':{'reviewed-sentinel':True}}
    tags.write_json(root/'data/jobs/jobs.json',[row])
    resource={'title':'Resource Description Framework','aliases':['RDF'],'wikidataId':'https://www.wikidata.org/wiki/Q54872'}
    tags.write_json(root/'data/ontologies.json',{'items':[resource]})
    tags.write_json(root/'data/software.json',{'items':[{'title':'Neo4j','wikidataId':'https://www.wikidata.org/wiki/Q1628290'}] if case=='related-valid' else []})
    slug='resource-description-framework' if case=='moved' else 'rdf'
    tags.write_json(root/'data/page_qids.json',{'resource':{} if case=='removed' else {'Q54872':slug},'software':{'Q1628290':'neo4j'} if case=='related-valid' else {}})
    graph=Graph();subject=URIRef(tags.subject(row,'jobs'))
    schema=contract.SCHEMA
    graph.add((subject,RDF.type,schema.JobPosting))
    graph.add((subject,schema.description,Literal(description)))
    graph.add((subject,schema.mentions,URIRef(old)))
    related=URIRef(tags.BASE+'jobs/ontology#relatedCatalogPage')
    graph.add((subject,related,URIRef(tags.BASE+'software/neo4j/')))
    graph.add((subject,schema.keywords,Literal('Obsolete')))
    tags.write_rdf(root/'data/jobs/jobs.ttl',graph)
    external.reconcile_catalog_links(root)
    result=tags.read(root/'data/jobs/jobs.json')[0]
    expected=[] if case in {'removed','stale'} else [new if case=='moved' else old]
    assert [m['canonicalUrl'] for m in result['catalogMentions']]==expected
    rebuilt=Graph().parse(root/'data/jobs/jobs.ttl')
    assert sorted(map(str,rebuilt.objects(subject,schema.mentions)))==expected
    assert list(rebuilt.objects(subject,related))==([URIRef(tags.BASE+'software/neo4j/')] if case=='related-valid' else [])
    assert Literal('Obsolete') not in rebuilt.objects(subject,schema.keywords)
    assert rebuilt.value(subject,schema.description)==Literal(description)
    for key in ['id','firstSeenAt','classification','sharedTags']:
        assert result[key]==row[key]
    if case!='stale':
        cypher=next(t for t in result['jobTags'] if t['label']=='Cypher')
        assert cypher.get('relatedCatalogPage')==(tags.BASE+'software/neo4j/' if case=='related-valid' else None)
    external.reconcile_catalog_links(root)
    assert tags.read(root/'data/jobs/jobs.json')[0]==result
