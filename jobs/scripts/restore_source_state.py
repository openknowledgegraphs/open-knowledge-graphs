#!/usr/bin/env python3
"""Restore only missing source state from a reviewed, checksummed artifact."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
from source_state import missing_sources


def restore(runtime, backup, receipt):
    runtime, backup = Path(runtime), Path(backup)
    manifest = json.loads(Path(receipt).read_text())
    history = json.loads((runtime/'run.json').read_text()).get('sourceRefreshes', {})
    pending = missing_sources(runtime)
    copies = []
    for key in pending:
        if history[key] != manifest['sourceRefreshes'].get(key):
            raise ValueError(f'No matching approved recovery state for {key}')
        for folder in ('sources', 'raw'):
            relative = folder+'/'+key+'.json'
            source, target = backup/relative, runtime/relative
            if (source.is_symlink() or not source.is_file() or
                    hashlib.sha256(source.read_bytes()).hexdigest() != manifest['files'].get(relative)):
                raise ValueError(f'Recovery checksum mismatch: {relative}')
            if target.exists():
                # Never replace even a corrupt existing file without explicit repair.
                if folder == 'sources':
                    raise ValueError(f'Existing source file needs explicit repair: {key}')
                continue
            copies.append((source, target))
    # Check every required input before mutating the disposable runtime.
    for source, target in copies:
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    remaining = missing_sources(runtime)
    if remaining:
        raise ValueError('Incomplete recovered state: '+', '.join(remaining))
    return pending


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--runtime', type=Path, required=True)
    parser.add_argument('--backup', type=Path)
    parser.add_argument('--receipt', type=Path)
    parser.add_argument('--github-output', type=Path)
    args = parser.parse_args()
    if args.backup:
        if not args.receipt: parser.error('--receipt required with --backup')
        print(json.dumps({'recovered':restore(args.runtime,args.backup,args.receipt)}))
    else:
        missing = missing_sources(args.runtime)
        if args.github_output:
            with args.github_output.open('a') as f:f.write('needed='+str(bool(missing)).lower()+'\n')
        print(json.dumps({'missingSourceSnapshots':missing}))
