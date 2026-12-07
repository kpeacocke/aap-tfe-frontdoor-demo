#!/usr/bin/python
"""Read-only, fail-closed ownership inspection before bootstrap or teardown."""
import json
from functools import partial
from urllib.parse import urlencode, urljoin, urlsplit
from typing import Any, Callable, Mapping, cast

STEPS = [
    'precheck',
    'terraform_plan',
    'terraform_apply',
    'network_change',
    'validation',
    'evidence',
    'cleanup',
]


def owned(
    items: list[dict[str, Any]],
    names: list[str],
    marker: str,
) -> list[dict[str, Any]]:
    seen: set[str] = set()
    for item in items:
        if (
            item['name'] not in names
            or item.get('description') != marker
            or item['name'] in seen
        ):
            raise ValueError(
                'Refusing unowned, unexpected or ambiguous object: '
                + item['name']
            )
        seen.add(item['name'])
    return items


def _find_controller(
    base: str,
    name: str,
    marker: str,
    steps: list[str],
    aap_get: Callable[[str], list[dict[str, Any]]],
) -> dict[str, list[dict[str, Any]]]:
    # Search exact global names to reject collisions, not adopt them.
    expected = {
        'organizations': [name],
        'projects': [name],
        'inventories': [name],
        'credential_types': [name + '-tfe-type'],
        'credentials': [name + '-tfe'],
        'workflow_job_templates': [name],
        'job_templates': [name + '-' + step for step in steps],
    }
    found: dict[str, list[dict[str, Any]]] = {}
    for endpoint, names in expected.items():
        items: list[dict[str, Any]] = []
        for object_name in names:
            items.extend(
                aap_get(
                    base + endpoint + '/?' + urlencode({'name': object_name})
                )
            )
        found[endpoint] = owned(items, names, marker)
    _check_controller_organisation(base, found, expected, marker, aap_get)
    _check_controller_inventory(base, found, marker, aap_get)
    _check_controller_workflows(base, found, steps, aap_get)
    return found


def _check_controller_organisation(
    base: str,
    found: dict[str, list[dict[str, Any]]],
    expected: dict[str, list[str]],
    marker: str,
    aap_get: Callable[[str], list[dict[str, Any]]],
) -> None:
    org = found['organizations']
    if org:
        org_id = org[0]['id']
        for endpoint in [
            'projects',
            'inventories',
            'credentials',
            'workflow_job_templates',
            'job_templates',
        ]:
            owned(
                aap_get(
                    base
                    + endpoint
                    + '/?'
                    + urlencode({'organization': org_id})
                ),
                expected[endpoint],
                marker,
            )
            for item in found[endpoint]:
                if item.get('organization') != org_id:
                    raise ValueError(
                        'Resource belongs to a different AAP organisation'
                    )
    elif any(
        found[key]
        for key in [
            'projects',
            'inventories',
            'credentials',
            'workflow_job_templates',
            'job_templates',
        ]
    ):
        raise ValueError(
            'Named resources exist without their dedicated organisation'
        )


def _check_controller_inventory(
    base: str,
    found: dict[str, list[dict[str, Any]]],
    marker: str,
    aap_get: Callable[[str], list[dict[str, Any]]],
) -> None:
    if found['inventories']:
        inventory_id = found['inventories'][0]['id']
        owned(
            aap_get(base + f'inventories/{inventory_id}/hosts/'),
            ['localhost'],
            marker,
        )
        for child in ['groups', 'inventory_sources']:
            if aap_get(base + f'inventories/{inventory_id}/{child}/'):
                raise ValueError(
                    'Unexpected inventory child objects; '
                    'refusing cascade deletion'
                )


def _check_controller_workflows(
    base: str,
    found: dict[str, list[dict[str, Any]]],
    steps: list[str],
    aap_get: Callable[[str], list[dict[str, Any]]],
) -> None:
    org = found['organizations']
    for workflow in found['workflow_job_templates']:
        nodes = aap_get(
            base + f"workflow_job_templates/{workflow['id']}/workflow_nodes/"
        )
        if any(
            node['identifier'] not in steps + ['approval'] for node in nodes
        ):
            raise ValueError('Unexpected workflow nodes')
        jobs = aap_get(
            base
            + 'workflow_jobs/?'
            + urlencode(
                {
                    'workflow_job_template': workflow['id'],
                    'status__in': 'new,pending,waiting,running',
                }
            )
        )
        if jobs:
            raise ValueError(
                'An active workflow exists; finish or cancel it '
                'before bootstrap/teardown'
            )
    if org and aap_get(
        base
        + 'jobs/?'
        + urlencode(
            {
                'organization': org[0]['id'],
                'status__in': 'new,pending,waiting,running',
            }
        )
    ):
        raise ValueError('Active demo jobs exist')


def _inspect_tfe(
    config: Mapping[str, Any],
    marker: str,
    name: str,
    tfe_get: Callable[..., Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    api = config['tfe']['address'] + '/api/v2/'
    organisation = config['tfe']['organisation']
    project_rows = tfe_get(
        api
        + f'organizations/{organisation}/projects?'
        + urlencode({'filter[names]': name}),
        many=True,
    )
    projects = [
        p
        for p in project_rows
        if p['attributes']['name'].lower() == name.lower()
    ]
    if len(projects) > 1:
        raise ValueError('Ambiguous TFE project')
    project: dict[str, Any] = projects[0] if projects else {}
    workspace: dict[str, Any] = tfe_get(
        api + f'organizations/{organisation}/workspaces/{name}',
        missing=True,
    )
    for item in [project, workspace]:
        if item and (
            item['attributes'].get('description') != marker
            or item['attributes'].get('name') != name
        ):
            raise ValueError('TFE resource ownership marker mismatch')
    _check_tfe_workspace(api, project, workspace, tfe_get)
    if project:
        project_workspaces = tfe_get(
            api
            + f'organizations/{organisation}/workspaces?'
            + urlencode({'filter[project][id]': project['id']}),
            many=True,
        )
        if any(ws['attributes']['name'] != name for ws in project_workspaces):
            raise ValueError(
                'Project contains other workspaces; '
                'refusing deletion or adoption'
            )
    return project, workspace


def _check_tfe_workspace(
    api: str,
    project: dict[str, Any],
    workspace: dict[str, Any],
    tfe_get: Callable[..., Any],
) -> None:
    if workspace:
        if (
            not project
            or workspace['relationships']['project']['data']['id']
            != project['id']
        ):
            raise ValueError('Workspace belongs to a different project')
        if workspace['attributes'].get('locked'):
            raise ValueError(
                'Workspace is locked; inspect the lock before continuing'
            )
        current = workspace['relationships'].get('current-run', {}).get('data')
        if current:
            run = tfe_get(api + 'runs/' + current['id'])
            if run['attributes']['status'] not in [
                'applied',
                'planned_and_finished',
                'errored',
                'canceled',
                'force_canceled',
                'discarded',
            ]:
                raise ValueError(
                    'TFE has an outstanding run; resolve it '
                    'before bootstrap/teardown'
                )


def inspect(
    config: Mapping[str, Any],
    marker: str,
    name: str,
    aap_get: Callable[[str], list[dict[str, Any]]],
    tfe_get: Callable[..., Any],
) -> dict[str, Any]:
    steps = (
        [
            'ec2_precheck',
            'ec2_plan',
            'ec2_apply',
            'ec2_onboard',
            'ec2_evidence',
            'ec2_cleanup',
        ]
        if config.get('scenario') == 'ec2'
        else STEPS
    )
    base = config['aap']['host'] + config['aap']['api_prefix'] + 'v2/'
    found = _find_controller(base, name, marker, steps, aap_get)
    project, workspace = _inspect_tfe(config, marker, name, tfe_get)
    safe_controller = {
        key: [
            {
                field: item[field]
                for field in ['id', 'name', 'description']
                if field in item
            }
            for item in items
        ]
        for key, items in found.items()
    }
    return {
        'controller': safe_controller,
        'project': project,
        'workspace': workspace,
    }


def _fetch(
    module: Any,
    fetch_url: Callable[..., Any],
    url: str,
    origin: str,
    token: str,
    verify: bool,
    missing: bool = False,
) -> dict[str, Any]:
    # Never send bearer tokens to off-origin pagination URLs or redirects.
    if urlsplit(url)[:2] != urlsplit(origin)[:2]:
        raise ValueError('Off-origin pagination refused')
    module.params['validate_certs'] = verify
    module.params['follow_redirects'] = 'none'
    response, info = fetch_url(
        module,
        url,
        headers={
            'Authorization': 'Bearer ' + token,
            'Content-Type': 'application/vnd.api+json',
        },
        timeout=30,
    )
    if info['status'] == 404 and missing:
        return {}
    if info['status'] != 200:
        raise ValueError(
            'Read-only ownership inspection failed with HTTP '
            + str(info['status'])
        )
    return json.loads(response.read())


def _aap_get(
    p: Mapping[str, Any],
    fetch: Callable[..., Any],
    url: str,
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for _ in range(100):
        page = fetch(
            url,
            p['config']['aap']['host'],
            p['controller_token'],
            p['config']['aap']['validate_certs'],
        )
        items.extend(page['results'])
        if not page.get('next'):
            return items
        url = urljoin(url, page['next'])
    raise ValueError('Pagination bound exceeded')


def _tfe_get(
    p: Mapping[str, Any],
    fetch: Callable[..., Any],
    url: str,
    many: bool = False,
    missing: bool = False,
) -> dict[str, Any] | list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for _ in range(100):
        page = fetch(
            url,
            p['config']['tfe']['address'],
            p['tfe_token'],
            p['config']['tfe']['verify_tls'],
            missing,
        )
        if not page:
            return {}
        if not many:
            return page['data']
        items.extend(page['data'])
        if not page.get('links', {}).get('next'):
            return items
        url = urljoin(url, page['links']['next'])
    raise ValueError('Pagination bound exceeded')


def main() -> None:
    from ansible.module_utils import (  # type: ignore[import-untyped]
        basic,
        urls,
    )

    argument_spec: dict[str, Any] = {
        'config': {'type': 'dict', 'required': True},
        'marker': {'required': True},
        'name': {'required': True},
        'controller_token': {'required': True, 'no_log': True},
        'tfe_token': {'required': True, 'no_log': True},
    }
    module: Any = basic.AnsibleModule(
        argument_spec=argument_spec,
        supports_check_mode=True,
    )
    p = module.params

    fetch_url = cast(
        Callable[..., Any],
        urls.fetch_url,  # pyright: ignore[reportUnknownMemberType]
    )
    fetch = partial(_fetch, module, fetch_url)
    aap_get = partial(_aap_get, p, fetch)
    tfe_get = partial(_tfe_get, p, fetch)

    try:
        if not p['controller_token'] or not p['tfe_token']:
            raise ValueError('Both bootstrap tokens are required')
        result = inspect(p['config'], p['marker'], p['name'], aap_get, tfe_get)
        # Return ownership metadata only, never credentials or variables.
        module.exit_json(changed=False, **result)
    except (ValueError, KeyError, TypeError) as exc:
        module.fail_json(msg=str(exc))


if __name__ == '__main__':
    main()
