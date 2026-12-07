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
from typing import Any, Mapping

MODE = (
    'MOCK integrations and TFE orchestration; REAL local Terraform and Ansible'
)
MAIN_TF = 'main.tf'
TFVARS_JSON = 'terraform.tfvars.json'
INPUT_FALSE = '-input=false'
APPROVED_PLAN = 'approved.plan'

ACTIONS = [
    'submit',
    'plan',
    'apply',
    'ad',
    'dns',
    'cmdb',
    'patch',
    'complete',
    'inspect',
    'cleanup_integrations',
    'destroy',
    'close_failed',
]


def require(condition: Any, message: str) -> None:
    if not condition:
        raise ValueError(message)


def validate(request: Mapping[str, Any]) -> None:
    require(
        set(request)
        == {'id', 'owner', 'project', 'hostname', 'vcpu', 'approved'},
        'Unexpected request fields',
    )
    require(
        isinstance(request['id'], str)
        and re.fullmatch(r'REQ-[A-Z0-9-]{1,40}', request['id']),
        'Invalid request ID',
    )
    require(
        request['owner'] in ['alice', 'bob']
        and request['project'] == 'Finance',
        'Unknown demo identity/project',
    )
    require(
        isinstance(request['hostname'], str)
        and re.fullmatch(r'[a-z][a-z0-9-]{2,30}', request['hostname']),
        'Invalid hostname',
    )
    require(
        type(request['vcpu']) is int and 1 <= request['vcpu'] <= 4,
        'Invalid CPU request',
    )
    require(
        request['approved'] is True,
        'Demo approval fixture denied; '
        'no real identity authentication is implemented',
    )


def save(path: Path, data: dict[str, Any]) -> None:
    temp = path.with_suffix('.tmp')
    with temp.open('w') as stream:
        json.dump(data, stream, indent=2)
        stream.flush()
        os.fsync(stream.fileno())
    temp.replace(path)


class _Execution:
    def __init__(
        self,
        base: Path,
        source: str | Path,
        request: Mapping[str, Any],
        action: str,
        fault: str,
        run_id: str | None,
        ledger: dict[str, Any],
    ) -> None:
        self.source = source
        self.request = request
        self.action = action
        self.fault = fault
        self.run_id = run_id
        self.ledger = ledger
        self.rid: str = request['id']
        self.record: Any = ledger['requests'].get(self.rid)
        self.workspace = base / self.rid

    def _event(self, stage: str, **data: Any) -> None:
        ledger = self.ledger
        rid = self.rid
        ledger['events'].append(
            dict(
                request_id=rid,
                stage=stage,
                mock=True,
                timestamp=time.time(),
                **data,
            )
        )

    def owned(self) -> dict[str, Any]:
        ledger = self.ledger
        rid = self.rid
        return {
            k: v
            for k, v in ledger['resources'].items()
            if v['request_id'] == rid
        }

    def _tf(self, args: list[str]) -> str:
        workspace = self.workspace
        result = subprocess.run(
            ['terraform', *args],
            cwd=workspace,
            text=True,
            capture_output=True,
            timeout=120,
            env=dict(os.environ, TF_IN_AUTOMATION='1', CHECKPOINT_DISABLE='1'),
        )
        with (workspace / 'terraform.log').open('a') as log:
            log.write(
                '\n$ terraform '
                + ' '.join(args)
                + '\n'
                + result.stdout
                + result.stderr
            )
        require(
            result.returncode == 0,
            'Terraform failed; inspect request workspace terraform.log',
        )
        return result.stdout

    def _submit(self) -> None:
        ledger = self.ledger
        rid = self.rid
        record = self.record
        request = self.request
        fault = self.fault
        event = self._event
        if record:
            require(
                record['request'] == request,
                'Request ID reused with different input',
            )
            require(
                record['fault'] == fault,
                'Cannot change fault on an existing request',
            )
        else:
            active = [
                r
                for r in ledger['requests'].values()
                if r['quota'] in ['reserved', 'allocated']
            ]
            require(
                sum(r['request']['vcpu'] for r in active) + request['vcpu']
                <= 8,
                'Project quota exceeded',
            )
            require(
                sum(
                    r['request']['vcpu']
                    for r in active
                    if r['request']['owner'] == request['owner']
                )
                + request['vcpu']
                <= 4,
                'User quota exceeded',
            )
            new_record: dict[str, Any] = {
                'request': request,
                'fault': fault,
                'status': 'provisioning',
                'quota': 'reserved',
                'workspace_id': 'MOCK-WS-' + rid,
                'configuration_version': 'MOCK-CV-' + rid,
                'runs': {},
                'output': None,
            }
            self.record = new_record
            ledger['requests'][rid] = new_record
            event(
                'request_reserved',
                approval='MOCK fixture',
                vcpu=request['vcpu'],
            )

    def _check_registered(self) -> None:
        record = self.record
        request = self.request
        fault = self.fault
        if record is None:
            raise ValueError('Unknown or changed request')
        require(
            record['request'] == request,
            'Unknown or changed request',
        )
        require(
            record['fault'] == fault,
            'Fault does not match registered request',
        )

    def _plan(self) -> None:
        rid = self.rid
        record = self.record
        workspace = self.workspace
        request = self.request
        source = self.source
        event = self._event
        tf = self._tf
        require(
            record['status'] == 'provisioning',
            'Request is not provisioning',
        )
        if not record['runs']:
            require(
                not workspace.exists(),
                'Untracked workspace exists; reconcile manually',
            )
            workspace.mkdir()
            shutil.copyfile(Path(source) / MAIN_TF, workspace / MAIN_TF)
            # The runner pins this to the no-cloud fixture.
            require(
                'terraform_data' in (workspace / MAIN_TF).read_text()
                and 'provider "aws"' not in (workspace / MAIN_TF).read_text(),
                'Use mock Terraform fixture only',
            )
            (workspace / TFVARS_JSON).write_text(
                json.dumps(
                    {
                        'request_id': rid,
                        'hostname': request['hostname'],
                        'owner': request['owner'],
                    }
                )
            )
            record['source_sha256'] = hashlib.sha256(
                (workspace / MAIN_TF).read_bytes()
            ).hexdigest()
            tf(['init', '-backend=false', INPUT_FALSE, '-no-color'])
            tf(
                [
                    'plan',
                    INPUT_FALSE,
                    '-no-color',
                    '-out=approved.plan',
                ]
            )
            plan_id = 'MOCK-RUN-' + rid
            record['runs'][plan_id] = {
                'status': 'planned',
                'workspace_id': record['workspace_id'],
                'configuration_version': record['configuration_version'],
            }
            record['run_id'] = plan_id
            record['plan_sha256'] = hashlib.sha256(
                (workspace / APPROVED_PLAN).read_bytes()
            ).hexdigest()
            event(
                'tfe_plan',
                run_id=plan_id,
                terraform='REAL',
                tfe='MOCK',
            )

    def _apply(self) -> None:
        rid = self.rid
        record = self.record
        workspace = self.workspace
        run_id = self.run_id
        event = self._event
        tf = self._tf
        require(
            record['status'] == 'provisioning',
            'Request is not provisioning',
        )
        require(
            run_id == record.get('run_id') and run_id in record['runs'],
            'Wrong approved TFE run',
        )
        run = record['runs'][run_id]
        require(
            run['workspace_id'] == record['workspace_id']
            and run['configuration_version']
            == record['configuration_version'],
            'Run ownership mismatch',
        )
        require(
            hashlib.sha256((workspace / MAIN_TF).read_bytes()).hexdigest()
            == record['source_sha256'],
            'Terraform source changed',
        )
        require(
            hashlib.sha256(
                (workspace / APPROVED_PLAN).read_bytes()
            ).hexdigest()
            == record['plan_sha256'],
            'Approved plan changed',
        )
        if run['status'] == 'planned':
            tf(['apply', INPUT_FALSE, '-no-color', APPROVED_PLAN])
            record['output'] = json.loads(
                tf(['output', '-json', 'ec2_service'])
            )
            require(
                record['output']['request_id'] == rid
                and record['output']['simulated'] is True,
                'Terraform output ownership mismatch',
            )
            run['status'] = 'applied'
            event(
                'tfe_apply',
                run_id=run_id,
                terraform='REAL',
                tfe='MOCK',
            )

    def _integration(self) -> None:
        ledger = self.ledger
        rid = self.rid
        record = self.record
        fault = self.fault
        action = self.action
        event = self._event
        require(
            record['status'] == 'provisioning' and record['output'],
            'No applied request output',
        )
        required_previous = {
            'dns': 'ad',
            'cmdb': 'dns',
            'patch': 'cmdb',
        }.get(action)
        if required_previous:
            require(
                f'{rid}:{required_previous}' in ledger['resources'],
                'Missing prerequisite integration',
            )
        key = f'{rid}:{action}'
        if key not in ledger['resources']:
            ledger['resources'][key] = {
                'request_id': rid,
                'kind': action,
                'mock': True,
                'id': 'MOCK-' + action.upper() + '-' + rid,
                'instance_id': record['output']['instance_id'],
            }
            event(action + '_created')
            if action == 'cmdb' and fault in [
                'cmdb_timeout',
                'cleanup_failure',
            ]:
                event(
                    'cmdb_timeout_after_write',
                    response='MOCK 504',
                    committed=True,
                )
                raise ValueError(
                    'INJECTED MOCK CMDB timeout after write; '
                    'reconcile by request ID'
                )

    def _complete(self) -> None:
        ledger = self.ledger
        rid = self.rid
        record = self.record
        event = self._event
        owned = self.owned
        require(
            record['status'] in ['provisioning', 'succeeded'],
            'Cannot complete failed request',
        )
        require(
            {v['kind'] for v in owned().values()}
            == {'ad', 'dns', 'cmdb', 'patch'},
            'Incomplete integration sequence',
        )
        if record['status'] != 'succeeded':
            record['status'], record['quota'] = (
                'succeeded',
                'allocated',
            )
            ledger['notifications'].append(
                {
                    'request_id': rid,
                    'outcome': 'success',
                    'transport': 'MOCK email outbox',
                }
            )
            event('success_email')

    def _inspect(self) -> None:
        event = self._event
        owned = self.owned
        event('reconcile_lookup', found=list(owned()))

    def _cleanup_integrations(self) -> None:
        ledger = self.ledger
        rid = self.rid
        record = self.record
        fault = self.fault
        event = self._event
        owned = self.owned
        require(
            record['status'] != 'succeeded',
            'Refuse rollback of a successful request',
        )
        record['status'] = 'recovery_pending'
        for kind in ['patch', 'cmdb', 'dns', 'ad']:
            key = f'{rid}:{kind}'
            if key in ledger['resources']:
                require(
                    ledger['resources'][key]['request_id'] == rid,
                    'Foreign resource ownership mismatch',
                )
                if kind == 'dns' and fault == 'cleanup_failure':
                    event('cleanup_failed', residuals=list(owned()))
                    raise ValueError(
                        'INJECTED MOCK DNS deletion failure; '
                        'resources retained for recovery'
                    )
                del ledger['resources'][key]
                event(kind + '_deleted')

    def _destroy(self) -> None:
        rid = self.rid
        record = self.record
        workspace = self.workspace
        event = self._event
        owned = self.owned
        tf = self._tf
        require(
            record['status'] != 'succeeded',
            'Refuse destroy of successful request',
        )
        require(
            not owned(),
            'Integration cleanup incomplete; '
            'do not destroy or release quota',
        )
        if workspace.exists():
            require(
                (workspace / TFVARS_JSON).exists(),
                'Missing workspace ownership record',
            )
            require(
                json.loads((workspace / TFVARS_JSON).read_text())['request_id']
                == rid,
                'Foreign workspace',
            )
            require(
                hashlib.sha256((workspace / MAIN_TF).read_bytes()).hexdigest()
                == record['source_sha256'],
                'Terraform source changed before destroy',
            )
            existing = json.loads(tf(['show', '-json']))
            for resource in (
                existing.get('values', {})
                .get('root_module', {})
                .get('resources', [])
            ):
                require(
                    resource['address'] == 'terraform_data.ec2'
                    and resource['values']['input']['request_id'] == rid,
                    'Foreign Terraform state resource',
                )
            require(
                not existing.get('values', {})
                .get('root_module', {})
                .get('child_modules'),
                'Unexpected child modules in state',
            )
            tf(
                [
                    'destroy',
                    '-auto-approve',
                    INPUT_FALSE,
                    '-no-color',
                ]
            )
            state = json.loads(tf(['show', '-json']))
            require(
                not state.get('values', {})
                .get('root_module', {})
                .get('resources'),
                'Terraform residuals remain',
            )
        record['output'] = None
        for run in record['runs'].values():
            run['status'] = 'destroyed'
        event('tfe_destroy', terraform='REAL', tfe='MOCK')

    def _close_failed(self) -> None:
        ledger = self.ledger
        rid = self.rid
        record = self.record
        workspace = self.workspace
        event = self._event
        owned = self.owned
        tf = self._tf
        require(
            not owned() and record['output'] is None,
            'Residual resources remain',
        )
        require(
            record['status'] != 'succeeded',
            'Cannot close successful request as failed',
        )
        if workspace.exists():
            final_state = json.loads(tf(['show', '-json']))
            require(
                not final_state.get('values', {})
                .get('root_module', {})
                .get('resources'),
                'Terraform resources still exist',
            )
            require(
                not final_state.get('values', {})
                .get('root_module', {})
                .get('child_modules'),
                'Terraform child modules still exist',
            )
        if record['status'] != 'failed_cleaned':
            record['status'], record['quota'] = (
                'failed_cleaned',
                'released',
            )
            ledger['notifications'].append(
                {
                    'request_id': rid,
                    'outcome': 'failure-cleaned',
                    'transport': 'MOCK email outbox',
                }
            )
            event('failure_email')

    def run(self) -> None:
        if self.action == 'submit':
            self._submit()
            return
        self._check_registered()
        handlers = {
            'plan': self._plan,
            'apply': self._apply,
            'ad': self._integration,
            'dns': self._integration,
            'cmdb': self._integration,
            'patch': self._integration,
            'complete': self._complete,
            'inspect': self._inspect,
            'cleanup_integrations': self._cleanup_integrations,
            'destroy': self._destroy,
            'close_failed': self._close_failed,
        }
        handlers[self.action]()


def execute(
    base: str | Path,
    source: str | Path,
    request: Mapping[str, Any],
    action: str,
    fault: str = 'none',
    run_id: str | None = None,
) -> dict[str, Any]:
    validate(request)
    require(action in ACTIONS, 'Unknown action')
    require(
        fault in ['none', 'cmdb_timeout', 'cleanup_failure'], 'Unknown fault'
    )
    base = Path(base).resolve()
    base.mkdir(parents=True, exist_ok=True)
    with (base / 'ledger.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        path = base / 'ledger.json'
        ledger: dict[str, Any] = (
            json.loads(path.read_text())
            if path.exists()
            else {
                'mode': MODE,
                'requests': {},
                'resources': {
                    'FOREIGN-DNS': {
                        'request_id': 'OTHER',
                        'kind': 'dns',
                        'value': 'must-survive',
                    }
                },
                'events': [],
                'notifications': [],
            }
        )
        before = json.dumps(ledger, sort_keys=True)
        execution = _Execution(
            base, source, request, action, fault, run_id, ledger
        )
        try:
            execution.run()
            changed = json.dumps(ledger, sort_keys=True) != before
            save(path, ledger)
            return {
                'changed': changed,
                'mode': MODE,
                'record': execution.record,
                'resources': execution.owned(),
            }
        except Exception:
            record = execution.record
            if (
                record
                and action not in ['submit', 'inspect']
                and record['status'] != 'succeeded'
            ):
                record['status'] = 'recovery_pending'
            save(path, ledger)
            raise


def main() -> None:
    from ansible.module_utils import basic  # type: ignore[import-untyped]

    argument_spec: dict[str, Any] = {
        'base': {'type': 'path', 'required': True},
        'source': {'type': 'path', 'required': True},
        'request': {'type': 'dict', 'required': True},
        'action': {'type': 'str', 'choices': ACTIONS, 'required': True},
        'fault': {
            'type': 'str',
            'default': 'none',
            'choices': ['none', 'cmdb_timeout', 'cleanup_failure'],
        },
        'run_id': {'type': 'str'},
    }
    module: Any = basic.AnsibleModule(argument_spec=argument_spec)
    try:
        module.exit_json(**execute(**module.params))
    except (ValueError, OSError, subprocess.SubprocessError, KeyError) as exc:
        module.fail_json(msg=str(exc), mode=MODE)


if __name__ == '__main__':
    main()
