"""Public, reviewed evidence only. Never read a worker workspace at build time."""
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

from rdflib import Literal, URIRef, RDF, DCTERMS
from semantic_config import OKG

ROLES = ('indexedUsing', 'classifiedUsing', 'schematizedUsing', 'formulatedIn',
         'importsOntology', 'serializedUsing', 'validatedUsing')
FIELDS = {'subjectQid', 'targetQid', 'role', 'status', 'sourceUrl', 'evidence', 'scope'}


def load(root):
    path = Path(root) / 'curation/accepted-use-roles.json'
    if not path.exists():
        return {}
    rows = json.loads(path.read_text())
    if not isinstance(rows, list):
        raise ValueError('Expected a public use role list')
    result = {}
    for row in rows:
        if not isinstance(row, dict) or set(row) != FIELDS or not all(
                isinstance(v, str) and v.strip() for v in row.values()):
            raise ValueError('Incomplete or unexpected use role fields')
        if row['status'] != 'accepted' or row['role'] not in ROLES:
            raise ValueError('Expected an accepted specific role')
        a, b = row['subjectQid'], row['targetQid']
        if a == b or not all(re.fullmatch('Q[1-9][0-9]*', q) for q in (a, b)):
            raise ValueError('Expected two distinct QIDs')
        url = urlsplit(row['sourceUrl'])
        if url.scheme != 'https' or not url.hostname or url.username or url.password:
            raise ValueError('Expected public HTTPS evidence')
        entries = result.setdefault('http://www.wikidata.org/entity/' + a, [])
        if row in entries:
            raise ValueError('Duplicate use role evidence')
        entries.append(row)
    return result


def clear(graph):
    for role in ROLES:
        graph.remove((None, OKG[role], None))
    graph.remove((None, OKG.roleEntity, None))
    for node in list(graph.objects(None, OKG.roleEvidence)):
        graph.remove((node, None, None))
    graph.remove((None, OKG.roleEvidence, None))


def enrich(entries, supports, identities):
    for row in entries:
        target = 'http://www.wikidata.org/entity/' + row['targetQid']
        if identities.canonical(target) != target:
            raise ValueError('Conflicting reviewed target identity')
        source = dict(kind='reviewedRole', role=row['role'], source=row['sourceUrl'],
                      quote=row['evidence'], scope=row['scope'])
        supports.setdefault(target, []).append(source)


def emit(graph, owner, assertion, target, source):
    predicate = OKG[source['role']]
    graph.add((owner, predicate, target))
    key = hashlib.sha256(json.dumps(source, sort_keys=True).encode()).hexdigest()[:20]
    node = URIRef(f'{assertion}-role-{key}')
    graph.add((assertion, OKG.roleEvidence, node))
    graph.add((node, RDF.type, OKG.UseRoleEvidence))
    graph.add((node, OKG.useRole, predicate))
    graph.add((node, DCTERMS.source, URIRef(source['source'])))
    graph.add((node, DCTERMS.description, Literal(source['quote'])))
    graph.add((node, DCTERMS.coverage, Literal(source['scope'])))


def bind_targets(graphs, identities, roles):
    # The general edge points to a Wikidata entity, whereas catalog types
    # live on the catalog page. Bridge only explicit, unambiguous identities.
    targets = {'http://www.wikidata.org/entity/' + row['targetQid']
               for entries in roles.values() for row in entries}
    for graph in graphs:
        for page, identity in graph.subject_objects(OKG.wikidataId):
            if str(page).startswith(('https://openknowledgegraphs.com/resource/',
                                     'https://openknowledgegraphs.com/software/')):
                entity = identities.canonical(identity)
                if entity in targets and identities.canonical(page) == entity:
                    graph.add((page, OKG.roleEntity, URIRef(entity)))
