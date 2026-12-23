#!/usr/bin/env python3
"""Rehearse publication offline in a disposable PR worktree.

The PR checkout is source, not a sealed release. Never rewrite its manifest to
make it look published. Verify the pinned published tree first, then assemble
checked-in datasets with current review decisions and render a separate candidate.
No acquisition, classifier API, deployment, commits, or ref updates are performed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import posixpath
import subprocess
import sys
import tarfile
import tempfile


def run(root, *args):
    subprocess.run(args, cwd=root, check=True)


def validate_inputs(root):
    """Do not let regeneration silently repair corrupt RDF/JSON source pairs."""
    from rdflib import Graph
    import semantic_config
    import validate_catalog
    import validate_shared_tags

    report = validate_catalog.ValidationReport()
    graphs = {
        f"data/{stem}.ttl": Graph().parse(root / f"data/{stem}.ttl")
        for stem in ("ontologies", "software")
    }
    payloads = {
        kind: json.loads((root / f"data/{stem}.json").read_text())
        for kind, stem in (("resource", "ontologies"), ("software", "software"))
    }
    validate_catalog.validate_json_contract_and_projection(
        graphs, payloads, semantic_config.load_source_mappings(root / "sources.ttl"), report
    )
    if report.errors:
        raise ValueError(validate_catalog.render_report(report))
    validate_shared_tags.validate(root)


def assemble(root, published, baseline_ref, defer_checks=False):
    import catalog_snapshot as catalog
    import dataset_snapshots as datasets
    import shared_tags as tags

    # Deferred checks are not optional: the caller must run `check-inputs` on the
    # source checkout, and the catalog, shared-tag and manifest validators on the
    # finished candidate. Pull-request CI runs them in parallel jobs.
    if not defer_checks:
        validate_inputs(root)
    started = catalog.utc_now()
    # Bootstrap means use precisely the datasets checked into this PR. Do not
    # pull moving snapshot branches or contact upstream sites during CI.
    with tempfile.TemporaryDirectory(prefix="okg-ci-inputs-") as directory:
        pinned = Path(directory)
        tags.write_json(pinned / "selection.json", {
            kind: {"bootstrap": True, "commit": datasets.git(root, "rev-parse", "HEAD")}
            for kind in datasets.KINDS
        })
        datasets.assemble(root, root, pinned)
        run(root, sys.executable, "scripts/generate_pages.py", "--skip-link-check",
            "--membership-baseline", str(published), "--refresh-shared-projections",
            "--reuse-assembled-projections")
        datasets.record_inputs(root, root)
        if not defer_checks:
            run(root, sys.executable, "scripts/validate_catalog.py", "--baseline-ref", baseline_ref)
            run(root, sys.executable, "scripts/validate_shared_tags.py")
        for command in ("finalize-jobs", "finalize"):
            run(root, sys.executable, "scripts/dataset_snapshots.py", command,
                "--directory", str(pinned), "--started-at", started)
        if not defer_checks:
            catalog.verify_all_manifests(root)


def prepare(repository, destination, published, baseline_ref, defer_checks=False):
    import catalog_snapshot as catalog

    repository, destination, published = (p.resolve() for p in (repository, destination, published))
    if destination == repository or repository in destination.parents:
        raise ValueError("CI candidate must be outside the source checkout")
    if destination.exists():
        raise ValueError("CI candidate destination must not already exist")
    # Check before creating/rebuilding anything. A corrupt published snapshot
    # must never be blessed by generating a replacement manifest.
    catalog.verify_all_manifests(published)
    run(repository, "git", "worktree", "add", "--detach", str(destination), "HEAD")
    # Run the worker from the candidate so module-level repository paths, review
    # stores, and subprocesses all resolve to the same source revision.
    run(destination, sys.executable, "scripts/ci_catalog.py", "assemble",
        "--published", str(published), "--baseline-ref", baseline_ref,
        *(["--defer-checks"] if defer_checks else []))


def pack(candidate, archive):
    """Archive a candidate and return the archive's SHA-256.

    Private working records and the worktree's machine-local Git pointer stay out.
    """
    from publication_privacy import is_private_path

    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=candidate, text=True).strip()
    archive.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive, "w:gz", compresslevel=1, pax_headers={"comment": head}) as bundle:
        for path in sorted(candidate.iterdir()):
            if path.name != ".git":
                bundle.add(path, arcname=path.name,
                           filter=lambda member: None if is_private_path(member.name) else member)
    return file_sha256(archive)


def file_sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def restore(repository, archive, destination, expected_sha256):
    """Recreate a packed candidate as a worktree of the same source revision."""
    from publication_privacy import is_private_path

    if destination.exists():
        raise ValueError("CI candidate destination must not already exist")
    if file_sha256(archive) != expected_sha256:
        raise ValueError("CI candidate archive does not match its recorded SHA-256")
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repository, text=True).strip()
    with tarfile.open(archive, "r:gz") as bundle:
        if bundle.pax_headers.get("comment") != head:
            raise ValueError("CI candidate was built from a different source revision")
        if any(is_private_path(posixpath.normpath(name)) for name in bundle.getnames()):
            raise ValueError("CI candidate contains private working records")
        # Without a checkout, files the rebuild deleted stay deleted.
        run(repository, "git", "worktree", "add", "--detach", "--no-checkout", str(destination), "HEAD")
        bundle.extractall(destination, filter="data")
    run(destination, "git", "reset", "--quiet")


def fingerprint(root):
    """Digest every difference from HEAD, including untracked files not ignored by Git."""
    digest = hashlib.sha256(subprocess.check_output(
        ["git", "diff", "--no-ext-diff", "--binary", "HEAD"], cwd=root))
    untracked = subprocess.check_output(
        ["git", "ls-files", "--others", "--exclude-standard", "-z"], cwd=root)
    for name in sorted(filter(None, untracked.split(b"\0"))):
        path = root / name.decode("utf-8")
        content = str(path.readlink()).encode() if path.is_symlink() else path.read_bytes()
        digest.update(name + b"\0" + hashlib.sha256(content).digest())
    return digest.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    source = Path(__file__).resolve().parents[1]

    def command(name, help_text, *paths):
        sub = commands.add_parser(name, help=help_text)
        sub.add_argument("--repository", type=Path, default=source)
        for path in paths:
            sub.add_argument(path, type=Path, required=True)
        return sub

    builders = (
        command("prepare", "build a candidate in a new worktree", "--destination", "--published"),
        command("assemble", "rebuild this worktree in place (used by prepare)", "--published"),
    )
    for sub in builders:
        sub.add_argument("--baseline-ref", required=True)
        sub.add_argument("--defer-checks", action="store_true",
                         help="skip input and output validation that the caller runs separately")
    command("check-inputs", "validate the checked-in datasets before any rebuild")
    command("pack", "archive a finished candidate and print its SHA-256", "--candidate", "--archive")
    restorer = command("restore", "unpack a candidate into a new worktree", "--archive", "--destination")
    restorer.add_argument("--sha256", required=True, help="digest printed by pack")
    command("fingerprint", "print a digest of a candidate's changes", "--candidate")
    args = parser.parse_args()
    repository = args.repository.resolve()
    if args.command == "prepare":
        prepare(repository, args.destination, args.published, args.baseline_ref, args.defer_checks)
    elif args.command == "assemble":
        assemble(repository, args.published.resolve(), args.baseline_ref, args.defer_checks)
    elif args.command == "check-inputs":
        validate_inputs(repository)
    elif args.command == "pack":
        print(pack(args.candidate.resolve(), args.archive.resolve()))
    elif args.command == "restore":
        restore(repository, args.archive.resolve(), args.destination.resolve(), args.sha256)
    else:
        print(fingerprint(args.candidate.resolve()))


if __name__ == "__main__":
    main()
