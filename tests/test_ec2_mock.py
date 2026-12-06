"""Negative contract tests complement the real Ansible/Terraform scenario runner."""
import importlib.util
import json
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('ec2_mock', ROOT/'library/ec2_mock.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

def req(name='REQ-A', owner='alice', cpu=2):
    return dict(id=name, owner=owner, project='Finance', hostname='fin-web-01', vcpu=cpu, approved=True)

def call(base, request, action='submit', **kw):
    return m.execute(base, ROOT/'terraform/ec2-mock', request, action, **kw)

def test_denied_form_has_no_side_effects(tmp_path):
    r=req();r['approved']=False
    with pytest.raises(ValueError, match='approval fixture denied'):call(tmp_path,r)
    assert not (tmp_path/'ledger.json').exists()

def test_path_traversal_rejected(tmp_path):
    with pytest.raises(ValueError, match='Invalid request ID'):call(tmp_path,req('../other'))
    assert not (tmp_path/'ledger.json').exists()

def test_immutable_request_id(tmp_path):
    call(tmp_path,req())
    with pytest.raises(ValueError, match='different input'):call(tmp_path,req(cpu=3))
    assert json.loads((tmp_path/'ledger.json').read_text())['requests']['REQ-A']['request']['vcpu']==2

def test_atomic_user_reservations(tmp_path):
    def reserve(i):
        try:call(tmp_path,req('REQ-'+str(i),cpu=4));return True
        except ValueError:return False
    with ThreadPoolExecutor(max_workers=4) as pool:
        assert sum(pool.map(reserve,range(4)))==1
    ledger=json.loads((tmp_path/'ledger.json').read_text())
    assert len(ledger['requests'])==1

def test_project_limit(tmp_path):
    call(tmp_path,req(cpu=4));call(tmp_path,req('REQ-B',owner='bob',cpu=4))
    with pytest.raises(ValueError, match='Project quota'):call(tmp_path,req('REQ-C',cpu=1))

def test_wrong_run_refused_before_terraform(tmp_path):
    call(tmp_path,req())
    with pytest.raises(ValueError, match='Wrong approved'):call(tmp_path,req(),'apply',run_id='FOREIGN')
    assert not (tmp_path/'REQ-A').exists()

def test_cleanup_cannot_delete_foreign_object(tmp_path):
    call(tmp_path,req())
    path=tmp_path/'ledger.json'; data=json.loads(path.read_text())
    data['resources']['REQ-A:dns']={'request_id':'OTHER','kind':'dns'}
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match='Foreign resource'):call(tmp_path,req(),'cleanup_integrations')
    data=json.loads(path.read_text())
    assert data['resources']['REQ-A:dns']['request_id']=='OTHER'
    assert data['requests']['REQ-A']['quota']=='reserved'

def test_incomplete_work_cannot_send_success(tmp_path):
    call(tmp_path,req())
    with pytest.raises(ValueError, match='Incomplete integration'):call(tmp_path,req(),'complete')
    assert not json.loads((tmp_path/'ledger.json').read_text())['notifications']
