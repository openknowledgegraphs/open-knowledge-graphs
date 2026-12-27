"""Offline job enrichment for the shared classification pipeline.

Reviewed spans refer to normalized source fields, never to a mutable copy of
the posting. Automatic matches are partial evidence, not completed reviews.
"""
import re
from functools import lru_cache

import shared_tags as tags

RULE_METHOD = 'job-explicit-evidence-v1'
REVIEW_METHOD = 'codex-job-review-v1'
REVIEW_PATH = tags.ROOT / 'jobs/curation/reviewed-job-tags.json'

# Only unambiguous technology names in role-specific contexts. The existing
# candidate policy must also admit the exact entity. Don't expand acronyms
# via the entire catalog (e.g. "time" or "one").
TOOL_NAMES = {
    'Python', 'Java', 'JavaScript', 'TypeScript', 'SQL', 'SPARQL', 'SHACL',
    'SKOS', 'Neo4j', 'Amazon Neptune', 'RDFLib', 'pySHACL', 'R2RML', 'RDFS',
    'RDF', 'OWL', 'Stardog', 'Apache Jena', 'LangChain', 'LangGraph',
    'TensorFlow', 'PyTorch', 'JanusGraph', 'OpenMetadata', 'LinkML',
    'Cypher', 'Gremlin', 'Protégé', 'Ontotext GraphDB',
}
ACTIVITIES = {
    'Ontology engineering': r'ontology (?:engineering|engineers?|development|design)|ontologists?|(?:design|build|maintain|develop) (?:enterprise |domain-specific )?ontologies',
    'Knowledge graph construction': (
        r'knowledge graph (?:construction|development)|'
        r'(?:(?:build|construct|develop|implement)(?:ing)?|populat(?:e|ing)) '
        r'(?:an? |the )?(?:enterprise |large-scale )?knowledge graphs?'
    ),
    'Knowledge modeling': r'knowledge modell?ing|semantic (?:data )?modell?ing|ontology modell?ing',
    'Entity resolution': r'entity resolution',
    'Graph analytics': r'graph analytics',
    'Semantic search': r'semantic search',
    'GraphRAG': r'graph[ -]?rag',
    'Retrieval-augmented generation': r'retrieval[ -]augmented generation',
    'RDF data mapping': r'RDF (?:data )?mapping',
    'Data governance': r'(?<!master )data governance',
    'Provenance and lineage': r'data lineage',
}
CLAUSES = re.compile(
    r'(?<=[!?;])\s+|(?<!e\.g\.)(?<!i\.e\.)(?<=\.)\s+|\s+[•●-]\s+|\s+(?=\d+\+? years )', re.I)
ROLE = re.compile(
    r"\b(?:you will|you[’']ll|responsibilities|qualifications|requirements?|"
    r'required|preferred|proficiency in|proficient in|experience (?:using|with|in)|'
    r'hands-on|skills?|expertise in|knowledge of|using|must have|'
    r'fluency in|our stack|programming languages?|querying languages?|'
    r'experience (?:building|designing|developing|coding)|'
    r'build|design|implement|maintain|develop|write|construct|populate)\b', re.I)
EXCLUDE = re.compile(
    r'\b(?:no|never|not|without|unnecessary|unrelated|previously|'
    r'our (?:team|company|clients?|customers?|organization|platform)|'
    r'(?:the|this) (?:company|organization|department|team)|'
    r'about us|equal opportunity|trademarks?|copyright|benefits|'
    r'customer environments|reseller partnership|territory plan|join (?:our|a) team|'
    r'we (?:are|use|build|provide|offer)|at neo4j)\b|[®™]|https?://', re.I)


def assignment(target, dimension, field, quote, method):
    relation = {'domains': 'subject-domain', 'activities': 'performs',
                'tools': 'requested-skill'}[dimension]
    alternatives = re.search(r'\bor\b|\bone of\b|\bsuch as\b|e\.g\.', quote, re.I)
    return dict(target=target, field=field, quote=quote, relation=relation,
                requirementGroup=quote if alternatives else '',
                requirementStatus='unspecified', method=method, state='accepted')


def reviewed_rows(record, terms, batch, retained):
    """None means no applicable review. [] is an explicit empty assessment."""
    review = batch['jobs'].get(record['raw'].get('id'))
    if not review or review['inputHash'] != tags.digest(record['fields']):
        return None
    if sorted(row['target'] for row in retained) != review.get('retain', []):
        return None
    result = list(retained)
    for label, (field, start, end) in review['spans'].items():
        binding = batch['terms'][label]
        target = binding['id']
        if target not in terms or tags.digest(tags.term_semantics(terms[target])) != binding['meaning']:
            return None
        term = terms[target]
        if term['dimension'] == 'tools' and target not in record['candidates']:
            return None
        source = record['fields'][field]
        if not 0 <= start < end <= len(source):
            raise ValueError('Invalid job evidence span')
        row = assignment(target, term['dimension'], field, source[start:end], REVIEW_METHOD)
        row['state'] = 'reviewed'
        result.append(row)
    if review['outcome'] != ('complete' if result else 'reviewed-empty'):
        raise ValueError('Inconsistent reviewed job outcome')
    return result


def automatic_rows(record, terms, bindings):
    # Only re-use reviewed term identities with the same semantics. In
    # particular the GraphRAG activity and software share a display label.
    approved = {binding['id']: binding['meaning'] for binding in bindings.values()}

    patterns = {}
    for target in record['candidates']:
        term = terms[target]
        for name in [term['label'], *term.get('aliases', [])]:
            if name in TOOL_NAMES:
                patterns.setdefault(name, set()).add(target)
    matchers = [(next(iter(ids)), re.compile(r'(?<![\w-])' + re.escape(name) + r'(?![\w-])'))
                for name, ids in patterns.items() if len(ids) == 1]
    for label, expression in ACTIVITIES.items():
        target = bindings.get(label, {}).get('id')
        if target in terms and terms[target]['dimension'] == 'activities':
            matchers.append((target, re.compile(r'\b(?:' + expression + r')\b', re.I)))
    matchers = [(target, pattern) for target, pattern in matchers
                if target in approved and approved[target] == tags.digest(tags.term_semantics(terms[target]))]
    found = {}
    for field, source in record['fields'].items():
        for clause in CLAUSES.split(source):
            if not clause or len(clause) > 450 or EXCLUDE.search(clause):
                continue
            for target, pattern in matchers:
                match = pattern.search(clause)
                if not match or target in found:
                    continue
                if field == 'description' and not ROLE.search(clause):
                    continue
                # Titles and descriptions can contradict each other in aggregator feeds.
                if field == 'title' and re.search(r'job title\s*:', record['fields'].get('description', ''), re.I):
                    continue
                found[target] = assignment(target, terms[target]['dimension'], field, clause, RULE_METHOD)
    return list(found.values())


@lru_cache(maxsize=1)
def review_batch(path):
    return tags.read(path)


def enrich(record, rows, terms):
    # Keep corrections, explicit reviews (including empty), and exclusions.
    if (record['kind'] != 'jobs' or record['assessment_status'] != 'pending'
            or record['overrides'] or record.get('applied_review')
            or record['raw'].get('classification') not in ('qualified', 'review')
            or record['raw'].get('active') is False):
        return rows
    retained = [a for a in rows if a.get('method') != RULE_METHOD]
    batch = review_batch(REVIEW_PATH)
    reviewed = reviewed_rows(record, terms, batch, retained)
    if reviewed is not None:
        record['method'] = REVIEW_METHOD
        record['assessment_status'] = 'complete' if reviewed else 'reviewed-empty'
        return reviewed
    if retained:
        return retained
    proposed = automatic_rows(record, terms, batch["terms"])
    if proposed:
        record['method'] = RULE_METHOD
    tags.validate_response(proposed, record, terms)
    bounded = tags.evidence_boundaries(record, proposed, terms)
    return [a for a in bounded if a['state'] == 'accepted']
