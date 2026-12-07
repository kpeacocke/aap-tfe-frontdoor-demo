from typing import Any
import pytest
from demo_guard import owned, inspect


def test_same_name_is_not_ownership() -> None:
    with pytest.raises(ValueError):
        owned([{'name': 'demo', 'description': 'other'}], ['demo'], 'owner')


def test_duplicate_refused() -> None:
    item = {'name': 'demo', 'description': 'owner'}
    with pytest.raises(ValueError):
        owned([item, item], ['demo'], 'owner')


def test_foreign_child_refused() -> None:
    with pytest.raises(ValueError):
        owned([{'name': 'foreign', 'description': 'owner'}], ['demo'], 'owner')


def test_empty_remote_is_safe() -> None:
    def get(url: str, **kwargs: bool) -> dict[str, Any] | list[dict[str, Any]]:
        return [] if kwargs.get('many') else {}

    result = inspect(
        {
            'aap': {'host': 'https://aap.test', 'api_prefix': '/api/'},
            'tfe': {'address': 'https://tfe.test', 'organisation': 'demo'},
        },
        'owner',
        'demo',
        lambda url: [],
        get,
    )
    assert result['workspace'] == {}
    assert result['project'] == {}


def test_unowned_tfe_workspace_refused() -> None:
    def get(url: str, **kwargs: bool) -> dict[str, Any] | list[dict[str, Any]]:
        return (
            []
            if kwargs.get('many')
            else {'attributes': {'description': 'foreign'}}
        )

    with pytest.raises(ValueError, match='ownership'):
        inspect(
            {
                'aap': {'host': 'https://aap.test', 'api_prefix': '/api/'},
                'tfe': {'address': 'https://tfe.test', 'organisation': 'demo'},
            },
            'owner',
            'demo',
            lambda url: [],
            get,
        )


@pytest.mark.parametrize(
    'status', ['planned', 'planning', 'applying', 'policy_checked']
)
def test_pending_tfe_run_blocks_mutation(status: str) -> None:
    project: dict[str, Any] = {
        'id': 'prj-demo',
        'attributes': {'name': 'demo', 'description': 'owner'},
    }
    workspace: dict[str, Any] = {
        'id': 'ws-demo',
        'attributes': {
            'name': 'demo',
            'description': 'owner',
            'locked': False,
        },
        'relationships': {
            'project': {'data': {'id': 'prj-demo'}},
            'current-run': {'data': {'id': 'run-demo'}},
        },
    }

    def get(url: str, **kwargs: bool) -> dict[str, Any] | list[dict[str, Any]]:
        if '/projects?' in url:
            return [project]
        if '/runs/' in url:
            return {'attributes': {'status': status}}
        return workspace

    with pytest.raises(ValueError, match='outstanding run'):
        inspect(
            {
                'aap': {'host': 'https://aap.test', 'api_prefix': '/api/'},
                'tfe': {'address': 'https://tfe.test', 'organisation': 'demo'},
            },
            'owner',
            'demo',
            lambda url: [],
            get,
        )


def test_case_variant_cannot_be_adopted() -> None:
    def get(url: str, **kwargs: bool) -> dict[str, Any] | list[dict[str, Any]]:
        if '/projects?' in url:
            return [
                {
                    'id': 'prj-demo',
                    'attributes': {'name': 'DEMO', 'description': 'owner'},
                }
            ]
        return {}

    with pytest.raises(ValueError, match='ownership'):
        inspect(
            {
                'aap': {'host': 'https://aap.test', 'api_prefix': '/api/'},
                'tfe': {'address': 'https://tfe.test', 'organisation': 'demo'},
            },
            'owner',
            'demo',
            lambda url: [],
            get,
        )
