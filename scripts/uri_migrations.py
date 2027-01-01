"""Reviewed canonical URL migrations with permanent reservations for old slugs."""
import html
import json
import re
from pathlib import Path

BASE_URL = "https://openknowledgegraphs.com"


def load_migrations(root):
    path = Path(root) / "validation/uri-migrations.json"
    if not path.exists():
        return []
    rows = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(rows, list):
        raise ValueError("URI migrations must be a list")
    identities, sources, targets = {}, set(), {}
    for row in rows:
        if (not isinstance(row, dict) or row.get("dataset") not in {"resource", "software"}
                or not re.fullmatch(r"Q[1-9][0-9]*", row.get("qid", ""))
                or not all(re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", row.get(k, ""))
                           for k in ("from", "to"))
                or ("toDataset" in row and (row["dataset"] != "resource"
                    or row["toDataset"] != "software" or "fromQid" in row))
                or ("toDataset" not in row and row["from"] == row["to"])
                or ("fromQid" in row and (not re.fullmatch(r"Q[1-9][0-9]*", row["fromQid"])
                                          or row["fromQid"] == row["qid"]))):
            raise ValueError("Invalid URI migration")
        identity = (row["dataset"], row["qid"])
        source = (row["dataset"], row["from"])
        target = (row.get("toDataset", row["dataset"]), row["to"])
        previous = identities.get(identity)
        if (source in sources
                or (previous is not None and not (
                    "fromQid" in previous and "fromQid" in row
                    and previous["to"] == row["to"]))
                or (target in targets and targets[target] != identity)):
            raise ValueError("Duplicate or conflicting URI migration")
        identities[identity] = row
        sources.add(source)
        targets[target] = identity
    if sources & targets.keys():
        raise ValueError("Chained or cyclic URI migrations are not supported")
    return rows


def permits(rows, dataset, qid, old, new):
    return any("fromQid" not in r and "toDataset" not in r and r["dataset"] == dataset and r["qid"] == qid
               and r["from"] == old and r["to"] == new for r in rows)


def apply_migrations(registry, rows):
    for row in rows:
        entries = registry.setdefault(row["dataset"], {})
        if "toDataset" in row:
            # A change of catalog section never reassigns either reserved URL.
            for kind, slug in ((row["dataset"], row["from"]), (row["toDataset"], row["to"])):
                owners = {q for q, name in registry.get(kind, {}).items() if name == slug}
                if owners != {row["qid"]}:
                    raise ValueError("Cross-catalog redirect requires both reserved URLs")
            continue
        if "fromQid" in row:
            # Native item merges keep both historical slug reservations intact.
            if (entries.get(row["fromQid"]) != row["from"]
                    or entries.get(row["qid"]) != row["to"]):
                raise ValueError("Merged identity redirect does not match reserved slugs")
            if any(qid not in {row["qid"], row["fromQid"]}
                   and slug in {row["from"], row["to"]} for qid, slug in entries.items()):
                raise ValueError("Merged identity redirect conflicts with another identity")
            continue
        for qid, slug in entries.items():
            if qid != row["qid"] and slug in {row["from"], row["to"]}:
                raise ValueError("URI migration conflicts with another identity")
        current = entries.get(row["qid"])
        if current is not None and current not in {row["from"], row["to"]}:
            raise ValueError("URI migration does not match the reserved identity")
        entries[row["qid"]] = row["to"]
    return registry


def redirect_document(target):
    url = html.escape(target, quote=True)
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
            f'<title>Resource moved</title><meta name="robots" content="noindex">'
            f'<link rel="canonical" href="{url}">'
            f'<meta http-equiv="refresh" content="0; url={url}"></head>'
            f'<body><p>This resource has moved. <a href="{url}">Continue to its page</a>.</p>'
            f'</body></html>\n')


def active_redirects(rows, registry, page_qids, catalog_qids=None):
    active = []
    for row in rows:
        if "toDataset" in row:
            if catalog_qids is None or row["qid"] in catalog_qids[row["dataset"]]:
                continue
            apply_migrations(registry, [row])
            if row["from"] in page_qids.get(row["dataset"], {}).values():
                raise ValueError("Redirect would overwrite a live resource page")
        if "fromQid" in row:
            # A code-only publication with pre-merge snapshots must retain both pages.
            if catalog_qids is None or row["fromQid"] in catalog_qids.get(row["dataset"], set()):
                continue
            apply_migrations(registry, [row])
            if row["fromQid"] in page_qids.get(row["dataset"], {}):
                raise ValueError("Merged source still has a catalog page")
        # A migration is pending until a normal catalog fetch changes the registry.
        destination = row.get("toDataset", row["dataset"])
        if registry.get(destination, {}).get(row["qid"]) != row["to"]:
            continue
        if page_qids.get(destination, {}).get(row["qid"]) != row["to"]:
            raise ValueError("Migrated resource must have a verified destination page")
        active.append(row)
    return active


def redirect_target(row):
    return f'{BASE_URL}/{row.get("toDataset", row["dataset"])}/{row["to"]}/'


def write_redirects(site, rows):
    for row in rows:
        page = Path(site) / row["dataset"] / row["from"] / "index.html"
        page.parent.mkdir(parents=True, exist_ok=True)
        page.write_text(redirect_document(redirect_target(row)), encoding="utf-8")
