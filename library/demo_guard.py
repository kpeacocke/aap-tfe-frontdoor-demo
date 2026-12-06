#!/usr/bin/python
"""Read-only, fail-closed ownership inspection before bootstrap or teardown."""
import json
from urllib.parse import urlencode, urljoin, urlsplit

STEPS = ['precheck', 'terraform_plan', 'terraform_apply', 'network_change', 'validation', 'evidence', 'cleanup']


def owned(items, names, marker):
    seen = set()
    for item in items:
        if item['name'] not in names or item.get('description') != marker or item['name'] in seen:
            raise ValueError('Refusing unowned, unexpected or ambiguous object: ' + item['name'])
        seen.add(item['name'])
    return items


def inspect(config, marker, name, aap_get, tfe_get):
    steps = ['ec2_precheck', 'ec2_plan', 'ec2_apply', 'ec2_onboard', 'ec2_evidence', 'ec2_cleanup'] if config.get('scenario') == 'ec2' else STEPS
    base = config['aap']['host'] + config['aap']['api_prefix'] + 'v2/'
    # Search exact global names to reject collisions rather than silently adopting them.
    expected = {'organizations': [name], 'projects': [name], 'inventories': [name],
                'credential_types': [name + '-tfe-type'], 'credentials': [name + '-tfe'],
                'workflow_job_templates': [name], 'job_templates': [name + '-' + step for step in steps]}
    found = {}
    for endpoint, names in expected.items():
        items = []
        for object_name in names:
            items.extend(aap_get(base + endpoint + '/?' + urlencode({'name': object_name})))
        found[endpoint] = owned(items, names, marker)
    org = found['organizations']
    if org:
        org_id = org[0]['id']
        for endpoint in ['projects', 'inventories', 'credentials', 'workflow_job_templates', 'job_templates']:
            owned(aap_get(base + endpoint + '/?' + urlencode({'organization': org_id})), expected[endpoint], marker)
            for item in found[endpoint]:
                if item.get('organization') != org_id:
                    raise ValueError('Resource belongs to a different AAP organisation')
    elif any(found[key] for key in ['projects', 'inventories', 'credentials', 'workflow_job_templates', 'job_templates']):
        raise ValueError('Named resources exist without their dedicated organisation')
    if found['inventories']:
        inventory_id = found['inventories'][0]['id']
        owned(aap_get(base + f'inventories/{inventory_id}/hosts/'), ['localhost'], marker)
        for child in ['groups', 'inventory_sources']:
            if aap_get(base + f'inventories/{inventory_id}/{child}/'):
                raise ValueError('Unexpected inventory child objects; refusing cascade deletion')
    for workflow in found['workflow_job_templates']:
        nodes = aap_get(base + f"workflow_job_templates/{workflow['id']}/workflow_nodes/")
        if any(node['identifier'] not in steps + ['approval'] for node in nodes):
            raise ValueError('Unexpected workflow nodes')
        jobs = aap_get(base + 'workflow_jobs/?' + urlencode({'workflow_job_template': workflow['id'],
                                                            'status__in': 'new,pending,waiting,running'}))
        if jobs:
            raise ValueError('An active workflow exists; finish or cancel it before bootstrap/teardown')
    if org and aap_get(base + 'jobs/?' + urlencode({'organization': org[0]['id'], 'status__in': 'new,pending,waiting,running'})):
        raise ValueError('Active demo jobs exist')
    api = config['tfe']['address'] + '/api/v2/'
    organisation = config['tfe']['organisation']
    project_rows = tfe_get(api + f'organizations/{organisation}/projects?' + urlencode({'filter[names]': name}), many=True)
    projects = [p for p in project_rows if p['attributes']['name'].lower() == name.lower()]
    if len(projects) > 1:
        raise ValueError('Ambiguous TFE project')
    project = projects[0] if projects else {}
    workspace = tfe_get(api + f'organizations/{organisation}/workspaces/{name}', missing=True)
    for item in [project, workspace]:
        if item and (item['attributes'].get('description') != marker or item['attributes'].get('name') != name):
            raise ValueError('TFE resource ownership marker mismatch')
    if workspace:
        if not project or workspace['relationships']['project']['data']['id'] != project['id']:
            raise ValueError('Workspace belongs to a different project')
        if workspace['attributes'].get('locked'):
            raise ValueError('Workspace is locked; inspect the lock before continuing')
        current = workspace['relationships'].get('current-run', {}).get('data')
        if current:
            run = tfe_get(api + 'runs/' + current['id'])
            if run['attributes']['status'] not in ['applied', 'planned_and_finished', 'errored', 'canceled', 'force_canceled', 'discarded']:
                raise ValueError('TFE has an outstanding run; resolve it before bootstrap/teardown')
    if project:
        project_workspaces = tfe_get(api + f'organizations/{organisation}/workspaces?' + urlencode({'filter[project][id]': project['id']}), many=True)
        if any(ws['attributes']['name'] != name for ws in project_workspaces):
            raise ValueError('Project contains other workspaces; refusing deletion or adoption')
    safe_controller = {key: [{field: item[field] for field in ['id', 'name', 'description'] if field in item}
                             for item in items] for key, items in found.items()}
    return dict(controller=safe_controller, project=project, workspace=workspace)


def main():
    from ansible.module_utils.basic import AnsibleModule
    from ansible.module_utils.urls import fetch_url
    module = AnsibleModule(argument_spec=dict(config=dict(type='dict', required=True), marker=dict(required=True),
                           name=dict(required=True), controller_token=dict(required=True, no_log=True),
                           tfe_token=dict(required=True, no_log=True)), supports_check_mode=True)
    p = module.params
    def fetch(url, origin, token, verify, missing=False):
        # Never send bearer tokens to off-origin pagination URLs or redirects.
        if urlsplit(url)[:2] != urlsplit(origin)[:2]:
            raise ValueError('Off-origin pagination refused')
        module.params['validate_certs'] = verify
        module.params['follow_redirects'] = 'none'
        response, info = fetch_url(module, url, headers={'Authorization': 'Bearer ' + token,
                                  'Content-Type': 'application/vnd.api+json'}, timeout=30)
        if info['status'] == 404 and missing:
            return {}
        if info['status'] != 200:
            raise ValueError('Read-only ownership inspection failed with HTTP ' + str(info['status']))
        return json.loads(response.read())
    def aap_get(url):
        items = []
        for _ in range(100):
            page = fetch(url, p['config']['aap']['host'], p['controller_token'], p['config']['aap']['validate_certs'])
            items.extend(page['results'])
            if not page.get('next'):
                return items
            url = urljoin(url, page['next'])
        raise ValueError('Pagination bound exceeded')
    def tfe_get(url, many=False, missing=False):
        items = []
        for _ in range(100):
            page = fetch(url, p['config']['tfe']['address'], p['tfe_token'], p['config']['tfe']['verify_tls'], missing)
            if not page:
                return {}
            if not many:
                return page['data']
            items.extend(page['data'])
            if not page.get('links', {}).get('next'):
                return items
            url = urljoin(url, page['links']['next'])
        raise ValueError('Pagination bound exceeded')
    try:
        if not p['controller_token'] or not p['tfe_token']:
            raise ValueError('Both bootstrap tokens are required')
        result = inspect(p['config'], p['marker'], p['name'], aap_get, tfe_get)
        # Only return IDs, names and ownership metadata. No credentials or variables.
        module.exit_json(changed=False, **result)
    except (ValueError, KeyError, TypeError) as exc:
        module.fail_json(msg=str(exc))


if __name__ == '__main__':
    main()
