#!/usr/bin/python
"""Pure guards for real TFE / mocked EC2 workflow; no remote writes."""
import re
from ipaddress import ip_address


def validate(request, output=None, mode="mock", account_id=None, region=None):
    if set(request) != {'request_id', 'hostname', 'owner'}:
        raise ValueError('EC2 request requires exactly request_id, hostname and owner')
    for key, pattern in [('request_id', r'REQ-[A-Za-z0-9-]{1,40}'), ('hostname', r'[a-z][a-z0-9-]{2,30}'), ('owner', r'[A-Za-z][A-Za-z0-9_-]{1,40}')]:
        if not isinstance(request[key], str) or not re.fullmatch(pattern, request[key]):
            raise ValueError('Invalid ' + key)
    expected = dict(request, instance_id='MOCK-EC2-' + request['request_id'], private_ip='192.0.2.10', simulated=True)
    if mode not in ('mock', 'aws'):
        raise ValueError('Unsupported EC2 mode')
    if mode == 'aws':
        if output is None:
            return dict(request, simulated=False)
        if set(output) != set(request) | {'instance_id', 'private_ip', 'simulated', 'account_id', 'region'}:
            raise ValueError('Unexpected AWS output fields')
        if any(output[k] != v for k, v in request.items()) or output['simulated'] is not False:
            raise ValueError('AWS output request identity mismatch')
        if not account_id or output['account_id'] != account_id or not region or output['region'] != region:
            raise ValueError('AWS account or region mismatch')
        if not re.fullmatch(r'i-[0-9a-f]{17}', output['instance_id']) or ip_address(output['private_ip']).version != 4:
            raise ValueError('Invalid AWS instance identity')
        return output
    if output is not None and output != expected:
        raise ValueError('TFE output does not match this mock EC2 request')
    return expected


def guard(request, workspace, marker, run=None, configuration=None):
    if workspace['attributes'].get('description') != marker or workspace['attributes'].get('execution-mode') != 'remote':
        raise ValueError('Workspace ownership or execution mode mismatch')
    if run:
        if run['relationships']['workspace']['data']['id'] != workspace['id']:
            raise ValueError('Foreign run workspace')
        if run['relationships']['configuration-version']['data']['id'] != configuration:
            raise ValueError('Foreign run configuration')
        if workspace['relationships']['current-run']['data']['id'] != run['id']:
            raise ValueError('An intervening run exists; manual recovery required')
        if run['attributes'].get('is-destroy') or run['attributes'].get('plan-only'):
            raise ValueError('Expected a provisioning run')
    return validate(request)


def main():
    from ansible.module_utils.basic import AnsibleModule
    module=AnsibleModule(argument_spec=dict(request=dict(type='dict',required=True), output=dict(type='dict'),
        mode=dict(type='str',default='mock',choices=['mock','aws']), account_id=dict(type='str'), region=dict(type='str'),
        workspace=dict(type='dict'), marker=dict(type='str'), run=dict(type='dict'), configuration=dict(type='str')),supports_check_mode=True)
    p=module.params
    try:
        expected=validate(p['request'],p['output'],p['mode'],p['account_id'],p['region'])
        if p['workspace'] is not None:guard(p['request'],p['workspace'],p['marker'],p['run'],p['configuration'])
        module.exit_json(changed=False,expected=expected)
    except (ValueError,KeyError,TypeError) as exc:module.fail_json(msg=str(exc))

if __name__=='__main__':main()
