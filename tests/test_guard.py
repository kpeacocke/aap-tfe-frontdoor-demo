from pathlib import Path
import sys
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'library'))
from demo_guard import owned, inspect


def test_same_name_is_not_ownership():
    with pytest.raises(ValueError): owned([dict(name='demo', description='other')], ['demo'], 'owner')

def test_duplicate_refused():
    item = dict(name='demo', description='owner')
    with pytest.raises(ValueError): owned([item, item], ['demo'], 'owner')

def test_foreign_child_refused():
    with pytest.raises(ValueError): owned([dict(name='foreign', description='owner')], ['demo'], 'owner')

def test_empty_remote_is_safe():
    result = inspect(dict(aap=dict(host='https://aap.test', api_prefix='/api/'),
                          tfe=dict(address='https://tfe.test', organisation='demo')), 'owner', 'demo',
                     lambda url: [], lambda url, **kwargs: [] if kwargs.get('many') else {})
    assert result['workspace'] == {}
    assert result['project'] == {}

def test_unowned_tfe_workspace_refused():
    def get(url, **kwargs):
        return [] if kwargs.get('many') else {'attributes': {'description': 'foreign'}}
    with pytest.raises(ValueError, match='ownership'):
        inspect(dict(aap=dict(host='https://aap.test', api_prefix='/api/'),
                     tfe=dict(address='https://tfe.test', organisation='demo')),
                'owner', 'demo', lambda url: [], get)

@pytest.mark.parametrize('status', ['planned', 'planning', 'applying', 'policy_checked'])
def test_pending_tfe_run_blocks_mutation(status):
    project = {'id': 'prj-demo', 'attributes': {'name': 'demo', 'description': 'owner'}}
    workspace = {'id': 'ws-demo', 'attributes': {'name': 'demo', 'description': 'owner', 'locked': False},
                 'relationships': {'project': {'data': {'id': 'prj-demo'}},
                                   'current-run': {'data': {'id': 'run-demo'}}}}
    def get(url, **kwargs):
        if '/projects?' in url: return [project]
        if '/runs/' in url: return {'attributes': {'status': status}}
        return workspace
    with pytest.raises(ValueError, match='outstanding run'):
        inspect(dict(aap=dict(host='https://aap.test', api_prefix='/api/'),
                     tfe=dict(address='https://tfe.test', organisation='demo')),
                'owner', 'demo', lambda url: [], get)


def test_case_variant_cannot_be_adopted():
    def get(url, **kwargs):
        if '/projects?' in url:
            return [{'id': 'prj-demo', 'attributes': {'name': 'DEMO', 'description': 'owner'}}]
        return {}
    with pytest.raises(ValueError, match='ownership'):
        inspect(dict(aap=dict(host='https://aap.test', api_prefix='/api/'),
                     tfe=dict(address='https://tfe.test', organisation='demo')),
                'owner', 'demo', lambda url: [], get)
