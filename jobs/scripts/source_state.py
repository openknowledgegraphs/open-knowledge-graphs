"""Validate retained source state without confusing recovery markers with sources."""
import json
from pathlib import Path

# PR78 reconciled saved records locally; this was never a source refresh.
# https://github.com/openknowledgegraphs/open-knowledge-graphs/commit/1a2810f77b19ba6c6af104eb8b6574d8c491a759
RECOVERY_MARKERS = {"retained-multi-source-recovery": "2026-09-17T08:21:53Z"}


def expected_sources(history):
    return {key for key, value in history.items() if RECOVERY_MARKERS.get(key) != value}


def has_last_good(runtime, key):
    path = Path(runtime)/"sources"/(key+".json")
    if not path.is_file() or path.is_symlink():
        return False
    try:
        rows = json.loads(path.read_text())
    except (ValueError, OSError):
        return False
    return isinstance(rows, list) and all(isinstance(row, dict) and row.get("id") for row in rows)


def missing_sources(runtime):
    path = Path(runtime)/"run.json"
    history = json.loads(path.read_text()).get("sourceRefreshes", {}) if path.exists() else {}
    return sorted(key for key in expected_sources(history) if not has_last_good(runtime, key))
