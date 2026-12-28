"""Catalog role hierarchy and public evidence contract."""
from pathlib import Path
import unittest

from pyshacl import validate
from rdflib import Graph, Namespace, OWL, RDF, RDFS

OKG = Namespace("https://openknowledgegraphs.com/ontology#")
ROLES = {
    "indexedUsing": ("Registry", "Thesaurus"),
    "classifiedUsing": ("Database", "Taxonomy"),
    "schematizedUsing": ("KnowledgeGraph", "Schema"),
    "formulatedIn": ("Ontology", "OntologyLanguage"),
    "importsOntology": ("Ontology", "Ontology"),
    "serializedUsing": ("Dataset", "Standard"),
    "validatedUsing": ("BenchmarkDataset", "Software"),
}


def pair(role, subject, target):
    return f"""
        @prefix o: <{OKG}> .
        @prefix dc: <http://purl.org/dc/terms/> .
        <urn:s> a o:{subject} ; o:title "Subject" ; o:wikidataId <urn:q1> ;
            o:uses <urn:t> ; o:{role} <urn:t> ;
            o:useAssertion [ a o:UseAssertion ; o:useTarget <urn:t> ; o:useEvidence "[]" ;
              o:roleEvidence [ a o:UseRoleEvidence ; o:useRole o:{role} ;
                dc:source <urn:source> ; dc:description "Example field" ] ] .
        <urn:t> a o:{target} ; o:title "Target" ; o:wikidataId <urn:q2> .
    """


class UseRoles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.schema = Graph().parse(Path(__file__).resolve().parents[1] / "ontology.ttl")

    def check(self, ttl, expected, meta=False):
        data = Graph().parse(data=ttl, format="turtle")
        valid, _, report = validate(data + self.schema, shacl_graph=self.schema,
                                    inference="none", meta_shacl=meta, advanced=True)
        self.assertEqual(valid, expected, report)

    def test_hierarchy(self):
        for child, parent in [
            ("BenchmarkDataset", "Dataset"), ("BenchmarkSuite", "Specification"),
            ("BenchmarkTool", "Software"), ("OntologyLanguage", "FormalLanguage"),
            ("KnowledgeGraph", "StructuredKnowledgeSource"), ("CodeList", "ControlledVocabulary"),
            ("Ontology", "ConceptualStructure"), ("Taxonomy", "ConceptualStructure"),
        ]:
            self.assertIn(OKG[parent], self.schema.transitive_objects(OKG[child], RDFS.subClassOf))

    def test_roles(self):
        self.assertEqual(set(self.schema.subjects(RDFS.subPropertyOf, OKG.uses)),
                         {OKG[r] for r in ROLES})
        for role, ends in ROLES.items():
            with self.subTest(role=role):
                self.assertIn((OKG[role], RDF.type, OWL.ObjectProperty), self.schema)
                self.check(pair(role, *ends), True, meta=role == "indexedUsing")

    def test_general_use_alone_is_valid(self):
        self.check(f'@prefix o: <{OKG}> . <urn:s> o:uses <urn:t> .', True)

    def test_invalid_edges(self):
        ttl = pair("indexedUsing", "Registry", "Thesaurus")
        for old, new in [
            ("o:uses <urn:t> ;", ""), ("o:Registry", "o:Software"),
            ("o:Thesaurus", "o:Software"), ("dc:source <urn:source> ;", ""),
            ("o:useRole o:indexedUsing", "o:useRole o:classifiedUsing"),
            ("o:useTarget <urn:t>", "o:useTarget <urn:other>"),
            ("urn:t", "urn:s"),
        ]:
            with self.subTest(old=old):
                self.check(ttl.replace(old, new), False)
