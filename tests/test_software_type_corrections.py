"""Exercise maintained software-type decisions through the publisher's tag runner."""
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from rdflib import Graph, URIRef, Literal
from rdflib.namespace import RDF
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import shared_tags as tags
import classification_review as review

class SoftwareTypeCorrections(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        shutil.copytree(ROOT/'vocabularies',self.root/'vocabularies')
        shutil.copy2(ROOT/'sources.ttl',self.root/'sources.ttl')
        (self.root/'curation').mkdir();(self.root/'curation/classifications.ttl').write_text('')
        self.owner=tags.BASE+'software/type-fixture/'
        self.target=str(tags.OKG.GraphDatabase)
        self.raw={'canonicalUrl':self.owner,'wikidataId':'https://www.wikidata.org/wiki/Q123',
                  'title':'Type fixture','description':'Stores RDF graphs in indexed files and queries them.'}
        self.write_raw(self.raw)
        tags.write_rdf(self.root/'data/ontologies.ttl',Graph())
        g=Graph();s=URIRef(self.owner)
        g.add((s,RDF.type,tags.OKG.Software));g.add((s,tags.OKG.title,Literal(self.raw['title'])))
        g.add((s,tags.OKG.wikidataId,URIRef(self.raw['wikidataId'])))
        tags.write_rdf(self.root/'data/software.ttl',g)
        tags.write_json(self.root/'data/uri_registry.json',{'software':{'Q123':'type-fixture'},'resource':{}})
        tags.write_json(self.root/'data/page_qids.json',{'software':{},'resource':{}})
        self.decision('reviewed')
    def write_raw(self,raw):tags.write_json(self.root/'data/software.json',{'items':[raw]})
    def decision(self,state,quote=None):
        g=Graph();node=URIRef(tags.BASE+'decisions/type-fixture')
        g.add((node,RDF.type,tags.OKG.TagDecision))
        for key,value in {'tagSubject':URIRef(self.owner),'tagTarget':URIRef(self.target),
            'tagDimension':Literal('softwareType'),'reviewState':Literal(state),
            'sourceField':Literal('description'),'supportingText':Literal(quote or self.raw['description'])}.items():
            g.add((node,tags.OKG[key],value))
        tags.write_rdf(self.root/'curation/tag-decisions.ttl',g)
    def run_projection(self):
        tags.run(self.root,only={'software'})
        return tags.read(self.root/'data/software.json')['items'][0]
    def test_type_survives_two_real_projection_passes_without_input_type(self):
        self.assertNotIn('softwareType',self.raw)
        for _ in range(2):
            row=self.run_projection();self.assertEqual(row['softwareType'],'Graph Database')
            for path in ['data/software.ttl','curation/classifications.ttl']:
                graph=Graph().parse(self.root/path)
                self.assertEqual(str(graph.value(URIRef(self.owner),tags.OKG.softwareType)),self.target)
    def test_explicit_alternate_evidence_is_bound_to_one_description(self):
        self.run_projection()
        p=self.root/'curation/correction-state/software.json'
        bindings=tags.read(p)
        older='Database for storing and querying graphs.'
        next(iter(bindings.values()))['alternateSoftwareEvidence']={tags.digest(older):older}
        tags.write_json(p,bindings)
        for description in (older,older,self.raw['description']):
            self.write_raw({**self.raw,'description':description})
            self.assertEqual(self.run_projection()['softwareType'],'Graph Database')
        self.write_raw({**self.raw,'description':older+' No longer supported.'})
        self.assertNotIn('softwareType',self.run_projection())
    def test_changed_evidence_does_not_revive_on_second_pass(self):
        self.run_projection()
        self.write_raw({**self.raw,'description':'Now a different tool.'})
        for _ in range(2):self.assertNotIn('softwareType',self.run_projection())
    def test_changed_type_meaning_invalidates_correction(self):
        self.run_projection()
        p=self.root/'vocabularies/software-types.ttl';g=Graph().parse(p)
        g.set((URIRef(self.target),tags.SKOS.definition,Literal('Changed meaning.')))
        tags.write_rdf(p,g)
        for _ in range(2):self.assertNotIn('softwareType',self.run_projection())
    def test_rejection_removes_previously_published_type(self):
        self.run_projection();self.decision('rejected')
        self.assertNotIn('softwareType',self.run_projection())
    def test_unsupported_quote_does_not_publish(self):
        self.decision('reviewed','Invented evidence')
        self.assertNotIn('softwareType',self.run_projection())
    def test_conflicting_primary_types_fail(self):
        p=self.root/'curation/tag-decisions.ttl';g=Graph().parse(p)
        old=URIRef(tags.BASE+'decisions/type-fixture');new=URIRef(str(old)+'-conflict')
        for _,predicate,value in list(g.triples((old,None,None))):g.add((new,predicate,value))
        g.set((new,tags.OKG.tagTarget,tags.OKG.DeveloperLibrary));tags.write_rdf(p,g)
        with self.assertRaisesRegex(ValueError,'Conflicting'):self.run_projection()
