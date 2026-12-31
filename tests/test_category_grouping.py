"""Internal parent categories must remain queryable, never directly assigned."""
import copy
import sys
import unittest
from pathlib import Path
from rdflib import URIRef
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import shared_tags as tags
import semantic_config as config
import classification_review as review

class GroupingCategories(unittest.TestCase):
 def setUp(self):
  self.parent=str(tags.OKG.LifeSciencesHealthcare)
  self.terms={self.parent:{'id':self.parent,'label':'Life Sciences & Healthcare','dimension':'domains','broader':[],'groupingOnly':True}}
  self.record={'subject':'https://example.com/resource','kind':'resource','fields':{'description':'biomedical research'},'key':'test'}
 def test_legacy_and_human_parent_assignments_cannot_reappear(self):
  a={'target':self.parent,'field':'description','quote':'biomedical research','relation':'subject-domain','state':'reviewed'}
  d={'reviewState':'reviewed','sourceField':'description','supportingText':'biomedical research','decisionReason':'legacy'}
  for kind in ('resource','software','jobs'):
   r=dict(self.record,kind=kind)
   g,p=tags.assessment_graph(r,[a],self.terms,{(r['subject'],self.parent):d})
   self.assertFalse(p['domains']);self.assertFalse(list(g.triples((None,tags.OKG.category,None))))
 def test_new_reviews_reject_grouping_target(self):
  with self.assertRaisesRegex(ValueError,'Grouping'):
   tags.validate_response([{'target':self.parent}],self.record,self.terms)
 def test_vocabulary_keeps_identity_but_not_classifier_choice(self):
  c=config.load_controlled_vocabulary(ROOT/'vocabularies/categories.ttl')
  self.assertIn(URIRef(self.parent),c.by_iri)
  self.assertNotIn('Life Sciences & Healthcare',c.labels)
  self.assertIn('Life sciences',c.labels)
  projected=config.controlled_vocabulary_projection(c,config.load_controlled_vocabulary(ROOT/'vocabularies/software-types.ttl'))
  parent=next(t for t in projected['categories']if t['iri']==self.parent)
  self.assertTrue(parent['groupingOnly'])

if __name__=='__main__':unittest.main()
