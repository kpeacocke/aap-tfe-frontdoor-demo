#!/usr/bin/python
"""LOCAL MOCK adapter for EC2. Real Terraform CLI; no remote APIs.

Each invocation is a separate Ansible module process. Durable ledger and an OS
lock model request ownership, idempotency and quota reservations. This is demo
code, not a production service or a TFE API emulator.
"""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time

MODE = 'MOCK integrations and TFE orchestration; REAL local Terraform and Ansible'
ACTIONS = ['submit', 'plan', 'apply', 'ad', 'dns', 'cmdb', 'patch', 'complete',
           'inspect', 'cleanup_integrations', 'destroy', 'close_failed']


def require(condition, message):
    if not condition:
        raise ValueError(message)


def validate(request):
    require(set(request) == {'id', 'owner', 'project', 'hostname', 'vcpu', 'approved'}, 'Unexpected request fields')
    require(isinstance(request['id'], str) and re.fullmatch(r'REQ-[A-Z0-9-]{1,40}', request['id']), 'Invalid request ID')
    require(request['owner'] in ['alice', 'bob'] and request['project'] == 'Finance', 'Unknown demo identity/project')
    require(isinstance(request['hostname'], str) and re.fullmatch(r'[a-z][a-z0-9-]{2,30}', request['hostname']), 'Invalid hostname')
    require(type(request['vcpu']) is int and 1 <= request['vcpu'] <= 4, 'Invalid CPU request')
    require(request['approved'] is True, 'Demo approval fixture denied; no real identity authentication is implemented')


def save(path, data):
    temp = path.with_suffix('.tmp')
    with temp.open('w') as stream:
        json.dump(data, stream, indent=2)
        stream.flush()
        os.fsync(stream.fileno())
    temp.replace(path)


def execute(base, source, request, action, fault='none', run_id=None):
    validate(request)
    require(action in ACTIONS, 'Unknown action')
    require(fault in ['none', 'cmdb_timeout', 'cleanup_failure'], 'Unknown fault')
    base = Path(base).resolve()
    base.mkdir(parents=True, exist_ok=True)
    with (base / 'ledger.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        path = base / 'ledger.json'
        ledger = json.loads(path.read_text()) if path.exists() else {
            'mode': MODE, 'requests': {}, 'resources': {
                'FOREIGN-DNS': {'request_id': 'OTHER', 'kind': 'dns', 'value': 'must-survive'}},
            'events': [], 'notifications': []}
        before = json.dumps(ledger, sort_keys=True)
        rid = request['id']
        record = ledger['requests'].get(rid)
        def event(stage, **data):
            ledger['events'].append(dict(request_id=rid, stage=stage, mock=True, timestamp=time.time(), **data))
        def owned():
            return {k: v for k, v in ledger['resources'].items() if v['request_id'] == rid}
        def tf(args):
            result = subprocess.run(['terraform', *args], cwd=workspace, text=True,
                                    capture_output=True, timeout=120,
                                    env=dict(os.environ, TF_IN_AUTOMATION='1', CHECKPOINT_DISABLE='1'))
            with (workspace / 'terraform.log').open('a') as log:
                log.write('\n$ terraform ' + ' '.join(args) + '\n' + result.stdout + result.stderr)
            require(result.returncode == 0, 'Terraform failed; inspect request workspace terraform.log')
            return result.stdout
        workspace = base / rid
        try:
            if action == 'submit':
                if record:
                    require(record['request'] == request, 'Request ID reused with different input')
                    require(record['fault'] == fault, 'Cannot change fault on an existing request')
                else:
                    active = [r for r in ledger['requests'].values() if r['quota'] in ['reserved', 'allocated']]
                    require(sum(r['request']['vcpu'] for r in active) + request['vcpu'] <= 8, 'Project quota exceeded')
                    require(sum(r['request']['vcpu'] for r in active if r['request']['owner'] == request['owner']) + request['vcpu'] <= 4, 'User quota exceeded')
                    record = {'request': request, 'fault': fault, 'status': 'provisioning',
                              'quota': 'reserved', 'workspace_id': 'MOCK-WS-' + rid,
                              'configuration_version': 'MOCK-CV-' + rid, 'runs': {}, 'output': None}
                    ledger['requests'][rid] = record
                    event('request_reserved', approval='MOCK fixture', vcpu=request['vcpu'])
            else:
                require(record is not None and record['request'] == request, 'Unknown or changed request')
                require(record['fault'] == fault, 'Fault does not match registered request')
            if action == 'plan':
                require(record['status'] == 'provisioning', 'Request is not provisioning')
                if not record['runs']:
                    require(not workspace.exists(), 'Untracked workspace exists; reconcile manually')
                    workspace.mkdir()
                    shutil.copyfile(Path(source) / 'main.tf', workspace / 'main.tf')
                    # The runner pins this to the bundled no-cloud Terraform fixture.
                    require('terraform_data' in (workspace / 'main.tf').read_text() and 'provider "aws"' not in (workspace / 'main.tf').read_text(), 'Use mock Terraform fixture only')
                    (workspace / 'terraform.tfvars.json').write_text(json.dumps(dict(request_id=rid, hostname=request['hostname'], owner=request['owner'])))
                    record['source_sha256'] = hashlib.sha256((workspace / 'main.tf').read_bytes()).hexdigest()
                    tf(['init', '-backend=false', '-input=false', '-no-color'])
                    tf(['plan', '-input=false', '-no-color', '-out=approved.plan'])
                    plan_id = 'MOCK-RUN-' + rid
                    record['runs'][plan_id] = {'status': 'planned', 'workspace_id': record['workspace_id'],
                                              'configuration_version': record['configuration_version']}
                    record['run_id'] = plan_id
                    record['plan_sha256'] = hashlib.sha256((workspace / 'approved.plan').read_bytes()).hexdigest()
                    event('tfe_plan', run_id=plan_id, terraform='REAL', tfe='MOCK')
            elif action == 'apply':
                require(record['status'] == 'provisioning', 'Request is not provisioning')
                require(run_id == record.get('run_id') and run_id in record['runs'], 'Wrong approved TFE run')
                run = record['runs'][run_id]
                require(run['workspace_id'] == record['workspace_id'] and run['configuration_version'] == record['configuration_version'], 'Run ownership mismatch')
                require(hashlib.sha256((workspace / 'main.tf').read_bytes()).hexdigest() == record['source_sha256'], 'Terraform source changed')
                require(hashlib.sha256((workspace / 'approved.plan').read_bytes()).hexdigest() == record['plan_sha256'], 'Approved plan changed')
                if run['status'] == 'planned':
                    tf(['apply', '-input=false', '-no-color', 'approved.plan'])
                    record['output'] = json.loads(tf(['output', '-json', 'ec2_service']))
                    require(record['output']['request_id'] == rid and record['output']['simulated'] is True, 'Terraform output ownership mismatch')
                    run['status'] = 'applied'
                    event('tfe_apply', run_id=run_id, terraform='REAL', tfe='MOCK')
            elif action in ['ad', 'dns', 'cmdb', 'patch']:
                require(record['status'] == 'provisioning' and record['output'], 'No applied request output')
                required_previous = {'dns': 'ad', 'cmdb': 'dns', 'patch': 'cmdb'}.get(action)
                if required_previous:
                    require(f'{rid}:{required_previous}' in ledger['resources'], 'Missing prerequisite integration')
                key = f'{rid}:{action}'
                if key not in ledger['resources']:
                    ledger['resources'][key] = dict(request_id=rid, kind=action, mock=True,
                                                   id='MOCK-' + action.upper() + '-' + rid,
                                                   instance_id=record['output']['instance_id'])
                    event(action + '_created')
                    if action == 'cmdb' and fault in ['cmdb_timeout', 'cleanup_failure']:
                        event('cmdb_timeout_after_write', response='MOCK 504', committed=True)
                        raise ValueError('INJECTED MOCK CMDB timeout after write; reconcile by request ID')
            elif action == 'complete':
                require(record['status'] in ['provisioning', 'succeeded'], 'Cannot complete failed request')
                require(set(v['kind'] for v in owned().values()) == {'ad', 'dns', 'cmdb', 'patch'}, 'Incomplete integration sequence')
                if record['status'] != 'succeeded':
                    record['status'], record['quota'] = 'succeeded', 'allocated'
                    ledger['notifications'].append(dict(request_id=rid, outcome='success', transport='MOCK email outbox'))
                    event('success_email')
            elif action == 'inspect':
                event('reconcile_lookup', found=list(owned()))
            elif action == 'cleanup_integrations':
                require(record['status'] != 'succeeded', 'Refuse rollback of a successful request')
                record['status'] = 'recovery_pending'
                for kind in ['patch', 'cmdb', 'dns', 'ad']:
                    key = f'{rid}:{kind}'
                    if key in ledger['resources']:
                        require(ledger['resources'][key]['request_id'] == rid, 'Foreign resource ownership mismatch')
                        if kind == 'dns' and fault == 'cleanup_failure':
                            event('cleanup_failed', residuals=list(owned()))
                            raise ValueError('INJECTED MOCK DNS deletion failure; resources retained for recovery')
                        del ledger['resources'][key]
                        event(kind + '_deleted')
            elif action == 'destroy':
                require(record['status'] != 'succeeded', 'Refuse destroy of successful request')
                require(not owned(), 'Integration cleanup incomplete; do not destroy or release quota')
                if workspace.exists():
                    require((workspace / 'terraform.tfvars.json').exists(), 'Missing workspace ownership record')
                    require(json.loads((workspace / 'terraform.tfvars.json').read_text())['request_id'] == rid, 'Foreign workspace')
                    require(hashlib.sha256((workspace / 'main.tf').read_bytes()).hexdigest() == record['source_sha256'], 'Terraform source changed before destroy')
                    existing = json.loads(tf(['show', '-json']))
                    for resource in existing.get('values', {}).get('root_module', {}).get('resources', []):
                        require(resource['address'] == 'terraform_data.ec2' and resource['values']['input']['request_id'] == rid, 'Foreign Terraform state resource')
                    require(not existing.get('values', {}).get('root_module', {}).get('child_modules'), 'Unexpected child modules in state')
                    tf(['destroy', '-auto-approve', '-input=false', '-no-color'])
                    state = json.loads(tf(['show', '-json']))
                    require(not state.get('values', {}).get('root_module', {}).get('resources'), 'Terraform residuals remain')
                record['output'] = None
                for run in record['runs'].values():
                    run['status'] = 'destroyed'
                event('tfe_destroy', terraform='REAL', tfe='MOCK')
            elif action == 'close_failed':
                require(not owned() and record['output'] is None, 'Residual resources remain')
                require(record['status'] != 'succeeded', 'Cannot close successful request as failed')
                if workspace.exists():
                    final_state = json.loads(tf(['show', '-json']))
                    require(not final_state.get('values', {}).get('root_module', {}).get('resources'), 'Terraform resources still exist')
                    require(not final_state.get('values', {}).get('root_module', {}).get('child_modules'), 'Terraform child modules still exist')
                if record['status'] != 'failed_cleaned':
                    record['status'], record['quota'] = 'failed_cleaned', 'released'
                    ledger['notifications'].append(dict(request_id=rid, outcome='failure-cleaned', transport='MOCK email outbox'))
                    event('failure_email')
            changed = json.dumps(ledger, sort_keys=True) != before
            save(path, ledger)
            return dict(changed=changed, mode=MODE, record=record, resources=owned())
        except Exception:
            if record and action not in ['submit', 'inspect'] and record['status'] != 'succeeded':
                record['status'] = 'recovery_pending'
            save(path, ledger)
            raise


def main():
    from ansible.module_utils.basic import AnsibleModule
    module = AnsibleModule(argument_spec=dict(base=dict(type='path', required=True), source=dict(type='path', required=True),
        request=dict(type='dict', required=True), action=dict(type='str', choices=ACTIONS, required=True),
        fault=dict(type='str', default='none', choices=['none', 'cmdb_timeout', 'cleanup_failure']), run_id=dict(type='str')))
    try:
        module.exit_json(**execute(**module.params))
    except (ValueError, OSError, subprocess.SubprocessError, KeyError) as exc:
        module.fail_json(msg=str(exc), mode=MODE)

if __name__ == '__main__':
    main()
