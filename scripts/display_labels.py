"""Reviewed presentation names; upstream titles remain classification evidence."""
import json
from pathlib import Path
from rdflib import Literal
from rdflib.namespace import RDFS
from semantic_config import OKG

ROOT = Path(__file__).resolve().parents[1]


def title(graph, subject):
    return str(graph.value(subject, OKG.displayTitle) or graph.value(subject, OKG.title)
               or graph.value(subject, RDFS.label) or '')


def apply(graph, root=ROOT):
    path = Path(root) / 'curation/display-labels.json'
    rules = json.loads(path.read_text()) if path.exists() else {}
    # This is derived presentation metadata; removal of a review must revert it.
    graph.remove((None, OKG.displayTitle, None))
    for subject, identity in graph.subject_objects(OKG.wikidataId):
        rule = rules.get(str(identity).rsplit('/', 1)[-1])
        if not rule:
            continue
        if not all(isinstance(rule.get(k), str) and rule[k].strip()
                   for k in ('sourceTitle', 'displayTitle', 'source')):
            raise ValueError(f'Invalid reviewed display label: {identity}')
        # An upstream rename requires re-review, never a silently stale suffix.
        source = graph.value(subject, OKG.title) or graph.value(subject, RDFS.label)
        if str(source) == rule['sourceTitle']:
            graph.add((subject, OKG.displayTitle, Literal(rule['displayTitle'])))
