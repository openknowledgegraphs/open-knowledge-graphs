"""Reviewed benchmark capabilities; independent of admission and global job tags."""
from pathlib import Path
import re
from datetime import date
from rdflib import Graph, URIRef, Literal, Namespace
from rdflib.namespace import RDF, RDFS, SKOS, DCTERMS, XSD

OKG = Namespace('https://openknowledgegraphs.com/ontology#')
ROOT = Path(__file__).resolve().parents[1]
PROV = Namespace('http://www.w3.org/ns/prov#')


def vocabulary(root=ROOT):
    root = Path(root)
    path = root/'vocabularies/benchmark-capabilities.ttl'
    if not path.exists():
        return Graph(), {}
    graph = Graph().parse(path)
    entries = {}
    slugs = set()
    for term in graph.subjects(RDF.type, OKG.BenchmarkCapability):
        label = graph.value(term, SKOS.prefLabel)
        slug = graph.value(term, OKG.urlSlug)
        definition = graph.value(term, SKOS.definition)
        if not isinstance(term, URIRef) or not label or not definition or not re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*', str(slug)) or str(slug) in slugs:
            raise ValueError(f'Invalid benchmark capability: {term}')
        slugs.add(str(slug))
        entries[term] = dict(id=str(slug), iri=str(term), label=str(label), definition=str(definition))
    return graph, entries


def options(root=ROOT):
    return sorted(vocabulary(root)[1].values(), key=lambda e: e['label'].casefold())


def assignments(root=ROOT):
    vocab, terms = vocabulary(root)
    path = Path(root)/'curation/benchmark-capabilities.ttl'
    if not path.exists():
        return vocab, {}
    graph = Graph().parse(path)
    result = {}
    for node in graph.subjects(RDF.type, OKG.BenchmarkCapabilityReview):
        qids = list(graph.objects(node, OKG.wikidataId))
        if len(qids) != 1 or not re.fullmatch(r'https?://www.wikidata.org/(?:wiki/|entity/)Q[1-9][0-9]*', str(qids[0])):
            raise ValueError(f'Invalid reviewed identity: {node}')
        qid = str(qids[0]).rsplit('/', 1)[-1]
        targets = set(graph.objects(node, OKG.evaluatesCapability))
        sources = list(graph.objects(node, DCTERMS.source))
        if not targets or not targets <= terms.keys() or not sources or not all(isinstance(s, URIRef) and str(s).startswith('https://') for s in sources):
            raise ValueError(f'Invalid capability/evidence: {node}')
        if not graph.value(node, DCTERMS.description) or not graph.value(node, PROV.wasAttributedTo) or not graph.value(node, DCTERMS.date):
            raise ValueError(f'Missing review provenance: {node}')
        date.fromisoformat(str(graph.value(node, DCTERMS.date)))
        if not isinstance(graph.value(node, PROV.wasAttributedTo), URIRef):
            raise ValueError(f'Invalid reviewer identity: {node}')
        if qid in result:
            raise ValueError(f'Duplicate capability review: {qid}')
        result[qid] = (node, targets, list(graph.triples((node, None, None))))
    return vocab, result


def apply(graph, root=ROOT):
    """Reapply current reviews to imported resources only; never create records."""
    vocab, reviews = assignments(root)
    for subject in set(graph.subjects(OKG.wikidataId, None)):
        if not str(subject).startswith('https://openknowledgegraphs.com/resource/'):
            continue
        graph.remove((subject, OKG.evaluatesCapability, None))
        for old in list(graph.objects(subject, OKG.capabilityReview)):
            graph.remove((subject, OKG.capabilityReview, old))
            graph.remove((old, None, None))
        qids = {str(q).rsplit('/', 1)[-1] for q in graph.objects(subject, OKG.wikidataId)}
        for qid in sorted(qids & reviews.keys()):
            if (subject, RDF.type, OKG.Benchmark) not in graph:
                raise ValueError(f'Reviewed capability target is not a benchmark: {subject}')
            node, targets, evidence = reviews[qid]
            graph.add((subject, OKG.capabilityReview, node))
            for triple in evidence:
                graph.add(triple)
            for target in targets:
                graph.add((subject, OKG.evaluatesCapability, target))
                # Instance graphs carry only projection fields. SKOS definitions
                # and collection memberships remain in the vocabulary layer.
                graph.add((target, RDF.type, OKG.BenchmarkCapability))
                graph.set((target, OKG.urlSlug, vocab.value(target, OKG.urlSlug)))
                graph.set((target, RDFS.label, vocab.value(target, SKOS.prefLabel)))
    return graph


def projection(graph, subject):
    values = []
    for target in set(graph.objects(subject, OKG.evaluatesCapability)):
        label = graph.value(target, RDFS.label)
        slug = graph.value(target, OKG.urlSlug)
        if not label or not slug:
            raise ValueError(f'Capability missing public label/slug: {target}')
        values.append(dict(id=str(slug), iri=str(target), label=str(label)))
    return sorted(values, key=lambda e: e['label'].casefold())


def refresh(root=ROOT):
    """Update derived RDF/JSON from current curation, even for retained snapshots."""
    import json
    root = Path(root)
    ttl = root/'data/ontologies.ttl'
    data = root/'data/ontologies.json'
    if not ttl.exists() or not data.exists():
        return
    graph = apply(Graph().parse(ttl), root)
    payload = json.loads(data.read_text())
    for item in payload['items']:
        values = projection(graph, URIRef(item['canonicalUrl']))
        if values:
            item['evaluatesCapabilities'] = values
        else:
            item.pop('evaluatesCapabilities', None)
    graph.serialize(ttl, format='turtle')
    data.write_text(json.dumps(payload, ensure_ascii=False, indent=2)+'\n')


def validate_graph(graph):
    """Every public capability must have a matching, sourced review."""
    for subject, target in graph.subject_objects(OKG.evaluatesCapability):
        if (subject, RDF.type, OKG.BenchmarkCapabilityReview) in graph:
            continue
        if not str(subject).startswith('https://openknowledgegraphs.com/resource/') or (subject, RDF.type, OKG.Benchmark) not in graph or (target, RDF.type, OKG.BenchmarkCapability) not in graph:
            raise ValueError(f'Invalid benchmark capability projection: {subject}')
        evidence = [node for node in graph.objects(subject, OKG.capabilityReview)
                    if (node, OKG.evaluatesCapability, target) in graph
                    and graph.value(node, DCTERMS.source)
                    and graph.value(node, DCTERMS.description)
                    and graph.value(node, DCTERMS.date)
                    and graph.value(node, PROV.wasAttributedTo)]
        if not evidence:
            raise ValueError(f'Capability lacks review evidence: {subject} {target}')
