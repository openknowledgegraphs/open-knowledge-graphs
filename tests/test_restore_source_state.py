import hashlib,json,sys
from pathlib import Path
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'jobs/scripts'))
from restore_source_state import restore

@pytest.mark.parametrize('fault',[None,'checksum','freshness','unapproved'])
def test_recovery_is_reviewed_and_preserves_existing_state(tmp_path,fault):
    runtime=tmp_path/'runtime';backup=tmp_path/'backup';runtime.mkdir()
    (runtime/'run.json').write_text(json.dumps({'sourceRefreshes':{'one':'date'}}))
    (runtime/'sentinel').write_text('unchanged')
    receipt={'sourceRefreshes':{'one':'date'},'files':{}}
    for folder in ('sources','raw'):
        p=backup/folder/'one.json';p.parent.mkdir(parents=True);p.write_text('[]')
        receipt['files'][folder+'/one.json']=hashlib.sha256(p.read_bytes()).hexdigest()
    if fault=='checksum':(backup/'raw/one.json').write_text('{}')
    if fault=='freshness':receipt['sourceRefreshes']['one']='different'
    if fault=='unapproved':receipt['sourceRefreshes']={}
    r=tmp_path/'receipt.json';r.write_text(json.dumps(receipt))
    if fault:
        with pytest.raises(ValueError):restore(runtime,backup,r)
        assert not (runtime/'sources').exists()
    else:
        assert restore(runtime,backup,r)==['one']
        assert restore(runtime,backup,r)==[]
    assert (runtime/'sentinel').read_text()=='unchanged'
