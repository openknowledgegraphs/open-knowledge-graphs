"""Compare a staged catalog with a baseline without consulting private reviews."""
from collections import Counter
from pathlib import Path
import argparse
import json
from catalog_section import SOURCE_TYPES, CONCEPT_TYPES, section


def records(root, name):
    payload = json.loads((root / f'data/{name}.json').read_text())
    return {r['wikidataId'].split('/')[-1]: r for r in payload['items']}


def report(root, baseline):
    resources = records(root, 'ontologies')
    software = records(root, 'software')
    old = records(baseline, 'ontologies')
    pages = json.loads((root / 'data/page_qids.json').read_text())
    previous = json.loads((baseline / 'data/page_qids.json').read_text())
    sections = Counter(section(r) for r in resources.values())
    conflicts = [q for q,r in resources.items() if set(r['types']) & SOURCE_TYPES
                 and set(r['types']) & CONCEPT_TYPES]
    rows = list(resources.values()) + list(software.values())
    edges = [e for r in rows for e in r.get('uses', [])]
    specialized = [e for e in edges if e.get('relationships')]
    return {
        'sections': {**sections, 'software': len(software), 'all': len(resources.keys() | software.keys())},
        'overlapAcrossCatalogs': len(resources.keys() & software.keys()),
        'importedTypes': Counter(t for r in resources.values() for t in r['types']),
        'addedResourceIds': sorted(resources.keys() - old.keys()),
        'removedResourceIds': sorted(old.keys() - resources.keys()),
        'removedOrMovedPages': {k: sorted(q for q,slug in previous[k].items() if pages[k].get(q) != slug)
                                for k in ('resource','software')},
        'overlapIds': sorted(conflicts),
        'overlapPlacement': Counter(section(resources[q]) for q in conflicts),
        'generalUseEdges': len(edges),
        'datasetsWithUses': sum(bool(r.get('uses')) for r in resources.values() if section(r)=='datasets'),
        'specificRoles': Counter(role for e in specialized for role in e['relationships']),
        'specificEdgesWithEvidence': sum(any(s.get('kind') == 'reviewedRole' and s.get('source')
                                             for s in e['sources']) for e in specialized),
    }


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('candidate', type=Path)
    parser.add_argument('baseline', type=Path)
    args = parser.parse_args()
    print(json.dumps(report(args.candidate, args.baseline), indent=2))
