#!/usr/bin/env python3
"""Keep the collector copy here in step with openknowledgegraphs/kg-jobs.

Until collection moves, every tracked file under jobs/, and the job source
statements in sources.ttl, are listed in tests/kg_jobs_drift.json:

  shared        same content as the kg-jobs commit recorded for that file
  shared_parts  same job source statements as kg-jobs sources.ttl
  differs       in both repositories, different on purpose
  main_owned    may be in both; stays here after the split, so it is not compared
  main_only     only here
  kg_jobs_only  only in kg-jobs

``check`` works offline. ``verify`` and ``record`` read a local kg-jobs clone
through git objects (never its working files) and accept only commits that are
on its origin/main. ``record`` writes nothing if anything is left to resolve.
Entries whose file has not changed here keep their commit, so a file can stay
compared with an older kg-jobs commit after kg-jobs moves on.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
from pathlib import Path
import subprocess
import sys

from rdflib import BNode, Graph, URIRef

ROOT = Path(__file__).resolve().parents[1]
RECORD = 'tests/kg_jobs_drift.json'
COVERED = 'jobs/'
PART = 'sources.ttl'
SOURCE_NAMESPACE = 'https://openknowledgegraphs.com/jobs/source/'
UPSTREAM = 'origin/main'
FILE_SECTIONS = ('shared', 'differs', 'main_owned', 'main_only', 'kg_jobs_only')
COMPARED = ('differs', 'kg_jobs_only')  # these entries hold a reason and hashes
UPDATE = ('make the matching change in kg-jobs, then run '
          '"python scripts/kg_jobs_drift.py record --kg-jobs <clone>" '
          '(see CONTRIBUTING.md)')


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def statements_sha256(turtle: bytes) -> str:
    """Hash the job source statements, ignoring layout and blank node labels."""
    graph = Graph().parse(data=turtle, format='turtle')

    def term(value):
        if not isinstance(value, BNode):
            return value.n3()
        return '[%s]' % ' ; '.join(sorted(
            f'{p.n3()} {term(o)}' for p, o in graph.predicate_objects(value)))

    lines = sorted(
        f'{s.n3()} {p.n3()} {term(o)}'
        for s, p, o in graph
        if isinstance(s, URIRef) and str(s).startswith(SOURCE_NAMESPACE))
    return sha256('\n'.join(lines).encode())


def digest(path: str, data: bytes) -> str:
    return statements_sha256(data) if path == PART else sha256(data)


def covered_files(root: Path) -> set[str]:
    """Tracked and not-yet-added files; ignored runtime output is left out."""
    raw = subprocess.check_output([
        'git', '-C', str(root), 'ls-files', '-z', '--cached', '--others',
        '--exclude-standard', '--', COVERED])
    return {p for p in raw.decode().split('\0') if p and (root / p).is_file()}


def local_digest(root: Path, path: str) -> str | None:
    file = root / path
    return digest(path, file.read_bytes()) if file.is_file() else None


def check(root: Path, record: dict) -> list[str]:
    """Return one message per problem; needs no kg-jobs clone."""
    problems = []
    listed: dict[str, str] = {}
    for section in FILE_SECTIONS:
        for path in record.get(section, {}):
            if path in listed:
                problems.append(f'{path}: listed in both {listed[path]} and {section}; keep one')
            listed[path] = section
            if section != 'shared':
                entry = record[section][path]
                reason = entry.get('reason') if isinstance(entry, dict) else entry
                if not isinstance(reason, str) or not reason.strip():
                    problems.append(f'{path}: listed under {section} without a reason')
                elif section in COMPARED and not isinstance(entry, dict):
                    problems.append(f'{path}: not compared with kg-jobs yet; run "record"')
    if PART not in record.get('shared_parts', {}):
        problems.append(f'{PART}: missing from shared_parts, so job sources are not compared; run "record"')

    for path in sorted(covered_files(root) - set(listed)):
        problems.append(f'{path}: not listed in {RECORD}. If kg-jobs has the same file, {UPDATE}. '
                        'Otherwise add it with a reason: under main_only if kg-jobs has no such '
                        'file, or under differs if its copy is different on purpose. Then run "record"')

    for section in ('shared', 'shared_parts'):
        for path, entry in record.get(section, {}).items():
            current = local_digest(root, path)
            if current is None and section == 'shared_parts':
                problems.append(f'{path}: missing here, so job sources are not compared; restore it')
            elif current is None:
                problems.append(f'{path}: listed as shared but missing here. If the collector no longer needs '
                                f'it, {UPDATE}. Otherwise move the entry to kg_jobs_only with a reason and run "record"')
            elif not isinstance(entry, dict) or current != entry.get('sha256'):
                what = 'job source statements' if section == 'shared_parts' else 'shared file'
                problems.append(f'{path}: {what} changed. To keep both copies the same, {UPDATE}')

    for path, entry in record.get('differs', {}).items():
        if not isinstance(entry, dict):
            continue
        current = local_digest(root, path)
        if current is None:
            problems.append(f'{path}: listed under differs but missing here. Move the entry to '
                            'kg_jobs_only with a reason and run "record", or remove it if '
                            'kg-jobs has no such file')
        elif current == entry.get('kg_jobs_sha256'):
            problems.append(f'{path}: listed under differs but now the same as kg-jobs. '
                            'Run "record" to move it to shared; if it stops, follow its advice')
        elif current != entry.get('main_sha256'):
            problems.append(f'{path}: differs from kg-jobs on purpose, but changed since it was '
                            f'last compared. If the change belongs in the collector, {UPDATE}. '
                            'If it belongs only here, just run "record"')

    for section in ('main_owned', 'main_only'):
        for path in record.get(section, {}):
            if not (root / path).is_file():
                problems.append(f'{path}: listed under {section} but missing; remove the entry')

    for path in record.get('kg_jobs_only', {}):
        if (root / path).is_file():
            problems.append(f'{path}: listed as only in kg-jobs but exists here. '
                            'Run "record"; if it stops, follow its advice')
    return problems


class KgJobs:
    """Committed content of a local kg-jobs clone."""

    def __init__(self, path: Path):
        self.path = path

    def git(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(['git', '-C', str(self.path), *args], capture_output=True)

    def commit(self, name: str) -> str:
        found = self.git('rev-parse', '--verify', '--quiet', f'{name}^{{commit}}')
        if found.returncode:
            raise ValueError(f'kg-jobs has no commit {name}; fetch the clone first')
        commit = found.stdout.decode().strip()
        if self.git('merge-base', '--is-ancestor', commit, UPSTREAM).returncode:
            raise ValueError(f'{name} is not on kg-jobs {UPSTREAM}; merge it there first')
        return commit

    def digest(self, commit: str, path: str) -> str | None:
        found = self.git('cat-file', 'blob', f'{commit}:{path}')
        return None if found.returncode else digest(path, found.stdout)

    def holds(self, entry: dict, path: str, key: str = 'sha256') -> bool:
        """Say whether an entry's recorded commit really has the recorded content."""
        try:
            return key in entry and self.digest(self.commit(entry['commit']), path) == entry[key]
        except (KeyError, ValueError):
            return False

    def unreachable(self, record: dict) -> list[str]:
        """Entries whose commit this clone lacks: it is out of date, or the commit is wrong."""
        found: dict[str, list[str]] = {}
        for section in ('shared', 'shared_parts', *COMPARED):
            for path, entry in record.get(section, {}).items():
                if isinstance(entry, dict) and 'commit' in entry:
                    found.setdefault(str(entry['commit']), []).append(path)
        messages = []
        for name, paths in sorted(found.items()):
            try:
                self.commit(name)
            except ValueError:
                messages += [f'{path}: its recorded commit {name[:12]} is not on {UPSTREAM} of this clone. '
                             'Fetch the clone and try again. If it is still missing, remove "commit" '
                             'from the entry and run "record" again' for path in sorted(paths)]
        return messages

    def files(self, commit: str) -> set[str]:
        raw = self.git('ls-tree', '-r', '-z', '--name-only', commit, '--', COVERED)
        return {p for p in raw.stdout.decode().split('\0') if p}


def placement(here: bool, there: bool) -> str:
    """Say which list fits a file whose copies are not the same. A file has one entry."""
    if here and there:
        return ('merge the same change in kg-jobs and fetch the clone, or list it only '
                'under differs with a reason; then run "record" again')
    if here:
        return ('kg-jobs does not have it; port it, or list it only under '
                'main_only with a reason; then run "record" again')
    if there:
        return ('only kg-jobs has it; remove it there and fetch the clone, or list it only '
                'under kg_jobs_only with a reason; then run "record" again')
    return 'neither repository has it; remove the entry'


def regenerate(root: Path, record: dict, kg: KgJobs, name: str) -> tuple[dict, list[str]]:
    """Return the updated record and what still has to be resolved by hand."""
    commit = kg.commit(name)
    short = commit[:12]
    unreachable = kg.unreachable(record)
    if unreachable:
        return record, unreachable
    new = copy.deepcopy(record)
    for section in (*FILE_SECTIONS, 'shared_parts'):
        new.setdefault(section, {})
    new['shared_parts'].setdefault(PART, {})
    for section in ('shared', 'shared_parts'):
        new[section] = {path: entry if isinstance(entry, dict) else {}
                        for path, entry in new[section].items()}
    for section in COMPARED:
        new[section] = {path: entry if isinstance(entry, dict) else {'reason': entry}
                        for path, entry in new[section].items()}
    refused = []

    def refuse(path, section):
        here, there = (root / path).is_file(), kg.digest(commit, path) is not None
        advice = placement(here, there)
        if path == PART:
            advice = 'merge the same change in kg-jobs and fetch the clone' if here else 'restore it here'
        refused.append(f'{path} ({section}), compared with kg-jobs at {short}: {advice}')

    def stamp(path):
        return {'commit': commit, 'sha256': kg.digest(commit, path)}

    for section in ('shared', 'shared_parts'):
        for path, entry in list(new[section].items()):
            current = local_digest(root, path)
            if current == entry.get('sha256') and kg.holds(entry, path):
                continue
            if current == kg.digest(commit, path) and (current is not None or section == 'shared'):
                if current is None:
                    del new[section][path]
                else:
                    new[section][path] = stamp(path)
            else:
                refuse(path, section)

    for path, entry in list(new['differs'].items()):
        current = local_digest(root, path)
        if (current is not None and current == entry.get('main_sha256') != entry.get('kg_jobs_sha256')
                and kg.holds(entry, path, 'kg_jobs_sha256')):
            continue
        theirs = kg.digest(commit, path)
        if current is not None and current == theirs:
            del new['differs'][path]
            new['shared'][path] = stamp(path)
        elif (None not in (current, theirs) and current == entry.get('kg_jobs_sha256')
              and kg.holds(entry, path, 'kg_jobs_sha256')):
            # The same as the version it was compared with, though kg-jobs has moved on.
            del new['differs'][path]
            new['shared'][path] = {'commit': entry['commit'], 'sha256': current}
        elif current is None or theirs is None:
            refuse(path, 'differs')
        else:
            new['differs'][path] = {'reason': entry.get('reason'), 'commit': commit,
                                    'main_sha256': current, 'kg_jobs_sha256': theirs}

    for section in ('main_owned', 'main_only'):
        for path in list(new[section]):
            if not (root / path).is_file():
                del new[section][path]

    for path, entry in list(new['kg_jobs_only'].items()):
        current = local_digest(root, path)
        if current is not None:
            if current == kg.digest(commit, path):
                del new['kg_jobs_only'][path]
                new['shared'][path] = stamp(path)
            else:
                refuse(path, 'kg_jobs_only')
        elif not kg.holds(entry, path):
            if kg.digest(commit, path) is None:
                refuse(path, 'kg_jobs_only')
            else:
                new['kg_jobs_only'][path] = {'reason': entry.get('reason'), **stamp(path)}

    listed = {p for section in FILE_SECTIONS for p in new[section]}
    for path in sorted(covered_files(root) - listed):
        if local_digest(root, path) == kg.digest(commit, path):
            new['shared'][path] = stamp(path)
        else:
            refuse(path, 'not listed')

    for section in (*FILE_SECTIONS, 'shared_parts'):
        new[section] = dict(sorted(new[section].items()))
    return new, refused or check(root, new)


def verify(root: Path, record: dict, kg: KgJobs) -> tuple[list[str], list[str]]:
    """Problems with the record, and notes about later kg-jobs changes."""
    problems = check(root, record)
    notes = []
    head = kg.commit(UPSTREAM)
    for section, key in (('shared', 'sha256'), ('shared_parts', 'sha256'),
                         ('differs', 'kg_jobs_sha256'), ('kg_jobs_only', 'sha256')):
        for path, entry in record.get(section, {}).items():
            if not isinstance(entry, dict):
                continue  # check() has reported it
            try:
                commit = kg.commit(entry['commit'])
            except (KeyError, ValueError) as error:
                problems.append(f'{path}: unusable recorded commit ({error})')
                continue
            if kg.digest(commit, path) != entry.get(key):
                problems.append(f'{path}: recorded hash does not match kg-jobs at {commit[:12]}')
            elif kg.digest(head, path) != entry[key]:
                notes.append(f'{path}: kg-jobs has changed it since {commit[:12]}')
    listed = {p for section in FILE_SECTIONS for p in record.get(section, {})}
    theirs = kg.files(head)
    notes += [f'{path}: new in kg-jobs' for path in sorted(theirs - listed)]
    notes += [f'{path}: under main_only, but kg-jobs now has it'
              for path in sorted(theirs & set(record.get('main_only', {})))]
    return problems, notes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('command', choices=('check', 'verify', 'record'))
    parser.add_argument('--kg-jobs', type=Path, help='local kg-jobs clone (verify, record)')
    parser.add_argument('--commit', default=UPSTREAM,
                        help='kg-jobs commit to record changed files against (record)')
    args = parser.parse_args(argv)
    if args.command != 'check' and args.kg_jobs is None:
        parser.error(f'{args.command} needs --kg-jobs')
    record_path = ROOT / RECORD
    record = json.loads(record_path.read_text(encoding='utf-8'))
    notes: list[str] = []
    try:
        if args.command == 'check':
            problems = check(ROOT, record)
        elif args.command == 'verify':
            problems, notes = verify(ROOT, record, KgJobs(args.kg_jobs))
        else:
            updated, problems = regenerate(ROOT, record, KgJobs(args.kg_jobs), args.commit)
            if not problems:
                record_path.write_text(json.dumps(updated, indent=2) + '\n', encoding='utf-8')
    except ValueError as error:
        problems = [str(error)]
    for note in notes:
        print(f'note: {note}')
    for problem in problems:
        print(problem, file=sys.stderr)
    if not problems:
        print(f'{args.command}: ok')
    return 1 if problems else 0


if __name__ == '__main__':
    raise SystemExit(main())
