import json
import sys
from pathlib import Path
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from source_state import has_last_good, missing_sources, RECOVERY_MARKERS


def test_timestamp_alone_is_not_retained_state(tmp_path):
    (tmp_path/'run.json').write_text(json.dumps({'sourceRefreshes':{'one':'2026-01-01'}}))
    assert missing_sources(tmp_path)==['one']
    assert not has_last_good(tmp_path,'one')
    (tmp_path/'sources').mkdir();p=tmp_path/'sources/one.json'
    p.write_text('[]')
    assert has_last_good(tmp_path,'one')
    assert missing_sources(tmp_path)==[]
    p.write_text('{}')
    assert not has_last_good(tmp_path,'one')


def test_only_proven_marker_is_exempt(tmp_path):
    (tmp_path/'run.json').write_text(json.dumps({'sourceRefreshes':RECOVERY_MARKERS}))
    assert missing_sources(tmp_path)==[]
    (tmp_path/'run.json').write_text(json.dumps({'sourceRefreshes':{'retained-multi-source-recovery':'2026-12-13'}}))
    assert missing_sources(tmp_path)==['retained-multi-source-recovery']


def test_symlink_is_not_retained_state(tmp_path):
    (tmp_path/'sources').mkdir();p=tmp_path/'data';p.write_text('[]')
    (tmp_path/'sources/one.json').symlink_to(p)
    assert not has_last_good(tmp_path,'one')
