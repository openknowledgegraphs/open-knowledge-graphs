#!/usr/bin/env python3
"""Stage an explicitly approved KG Jobs snapshot for normal OKG assembly.

This is an opt-in migration tool. No production workflow invokes it yet.
"""
import argparse
import json
from pathlib import Path
import shutil
import tempfile

import dataset_snapshots as snapshots
import shared_tags as tags

ROOT = Path(__file__).resolve().parents[1]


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
