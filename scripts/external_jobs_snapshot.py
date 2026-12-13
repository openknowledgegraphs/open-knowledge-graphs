#!/usr/bin/env python3
"""Stage an explicitly approved KG Jobs snapshot for normal OKG assembly.

This is an opt-in migration tool. No production workflow invokes it yet.
"""
import argparse
import json
from pathlib import Path
import shutil
import sys
from rdflib import Graph, Literal, URIRef
import tempfile

import dataset_snapshots as snapshots
import shared_tags as tags

ROOT = Path(__file__).resolve().parents[1]


def reconcile_catalog_links(root):
    """Rebuild derived links from source text and the consumer's verified page registry.

    The prepared staging registry is authoritative; producer mentions and tag
    links are never carried through merely because their snapshot is valid.
    """
    sys.path.insert(0, str(ROOT / 'jobs/scripts'))
    from catalog_mentions import build_match_index, load_policy, add_catalog_mentions
    from first_party_classifier import load_first_party_policy, job_specific_text_projection
    from job_normalization import add_job_tags
    from live_records import SCHEMA, KGJOBS

    catalogs = {kind: tags.read(root / ('data/' + stem + '.json'))
                for kind, stem in [('resource', 'ontologies'), ('software', 'software')]}
    pages = tags.read(root/'data/page_qids.json')
    index = build_match_index(catalogs['resource'], catalogs['software'], pages,
                              load_policy(root/'jobs/catalog-mention-policy.json'))
    qualification = load_first_party_policy(ROOT/'jobs/vocabularies/kg-jobs.ttl')
    records = tags.read(root/'data/jobs/jobs.json')
    # Match in original order even though the existing matcher sorts its result.
    matched = {row['id']: row for row in add_catalog_mentions(
        records, index, text_projection=lambda row: job_specific_text_projection(row, qualification))}
    enriched = add_job_tags([matched[row['id']] for row in records])
    eligible = set()
    for kind, catalog in catalogs.items():
        for item in catalog['items']:
            qid = str(item.get('wikidataId', '')).rstrip('/').rsplit('/', 1)[-1]
            slug = pages.get(kind, {}).get(qid)
            if isinstance(slug, str) and slug.strip('/'):
                eligible.add(tags.BASE + kind + '/' + slug.strip('/') + '/')
    graph = Graph().parse(root/'data/jobs/jobs.ttl', format='turtle')
    for before, row in zip(records, enriched, strict=True):
        for tag in row.get('jobTags', []):
            # Some descriptive tags have a legacy fixed related-page hint.
            # Keep the useful tag, but never link it to an ineligible page.
            if tag.get('relatedCatalogPage') not in eligible:
                tag.pop('relatedCatalogPage', None)
        protected = lambda value: {k: v for k, v in value.items() if k not in {'catalogMentions', 'jobTags'}}
        if protected(before) != protected(row):
            raise ValueError('Link reconciliation changed protected job fields')
        subject = URIRef(tags.subject(row, 'jobs'))
        for predicate in (SCHEMA.mentions, SCHEMA.keywords, KGJOBS.relatedCatalogPage):
            graph.remove((subject, predicate, None))
        for mention in row['catalogMentions']:
            graph.add((subject, SCHEMA.mentions, URIRef(mention['canonicalUrl'])))
        for tag in row.get('jobTags', []):
            graph.add((subject, SCHEMA.keywords, Literal(tag['label'])))
            if tag.get('relatedCatalogPage'):
                graph.add((subject, KGJOBS.relatedCatalogPage, URIRef(tag['relatedCatalogPage'])))
    tags.write_json(root/'data/jobs/jobs.json', enriched)
    tags.write_rdf(root/'data/jobs/jobs.ttl', graph)


def accept(request, root, pinned, *, fetch=None):
    from kg_jobs_contract import fetch_snapshot, verify
    root, pinned = Path(root).resolve(), Path(pinned).resolve()
    if root == ROOT.resolve() or (root/'.git').exists():
        raise ValueError('Use a disposable prepared staging directory, not a working checkout')
    selection = tags.read(pinned/'selection.json')
    prior_path = root/'data/dataset-provenance.json'
    prior = tags.read(prior_path).get('jobs', {}).get('externalProducer') if prior_path.exists() else None
    # Inputs are pinned by the reviewed request, not a notification payload.
    fetch = fetch or fetch_snapshot
    with tempfile.TemporaryDirectory() as tmp:
        bundle = Path(tmp)/'incoming'
        fetch(request, bundle, prior)
        manifest = verify(bundle, request)
        producer = {**request, 'createdAt': manifest['createdAt'],
                    'sourceRetrievedAt': manifest['sourceRetrievedAt']}
        # Verification completes before writing any candidate catalog data.
        # This directory is disposable: a projection failure must abort assembly.
        # No live tree or production snapshot ref is modified by this command.
        previous = root/'build/previous-data'
        previous.mkdir(parents=True, exist_ok=True)
        shutil.copy2(root/'data/jobs/jobs.ttl', previous/'jobs.ttl')
        shutil.copy2(root/'data/tag-vocabularies.json', previous/'jobs-vocabulary.json')
        snapshots.copy_dataset(bundle, root, 'jobs')
        tags.write_json(root/'data/jobs/external-producer.json', producer)
        # Classification ownership stays here. Reapply current reviewed evidence
        # and stale-evidence checks; do not trust producer-supplied tag decisions.
        reconcile_catalog_links(root)
        tags.run(root, only={'jobs'})
        projected = Path(tmp)/'projected'
        local_code = snapshots.git(ROOT, 'rev-parse', 'HEAD')
        converted = snapshots.bundle(root, 'jobs', projected, local_code)
        snapshots.verify(projected, 'jobs')
        jobs = pinned/'jobs'
        if jobs.exists(): shutil.rmtree(jobs)
        shutil.copytree(projected, jobs)
        selection['jobs'] = {'commit': request['commit'], 'snapshotId': converted['snapshotId'],
                             'createdAt': converted['createdAt'],
                             'sourceRetrievedAt': manifest['sourceRetrievedAt'],
                             'externalProducer': producer}
        tags.write_json(pinned/'selection.json', selection)
        return selection['jobs']


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--request', type=Path, required=True)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--pinned', type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(accept(tags.read(args.request), args.root, args.pinned), indent=2))


if __name__ == '__main__': main()
