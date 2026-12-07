from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
from typing import Any
import pytest
import yaml
from ec2_contract import validate, guard

ROOT = Path(__file__).resolve().parents[1]
REQ = {'request_id': 'REQ-TEST', 'hostname': 'fin-web-01', 'owner': 'alice'}
WS: dict[str, Any] = {
    'id': 'ws-test',
    'attributes': {'description': 'owned', 'execution-mode': 'remote'},
    'relationships': {'current-run': {'data': {'id': 'run-test'}}},
}
RUN: dict[str, Any] = {
    'id': 'run-test',
    'attributes': {'is-destroy': False, 'plan-only': False},
    'relationships': {
        'workspace': {'data': {'id': 'ws-test'}},
        'configuration-version': {'data': {'id': 'cv-test'}},
    },
}


def test_remote_guard_accepts_exact_contract() -> None:
    assert guard(REQ, WS, 'owned', RUN, 'cv-test')['simulated'] is True


@pytest.mark.parametrize(
    'kind',
    [
        'owner',
        'workspace',
        'configuration',
        'intervening',
        'destroy',
    ],
)
def test_remote_guard_rejects_unsafe_cleanup(kind: str) -> None:
    ws, run = deepcopy(WS), deepcopy(RUN)
    if kind == 'owner':
        ws['attributes']['description'] = 'foreign'
    if kind == 'workspace':
        run['relationships']['workspace']['data']['id'] = 'ws-foreign'
    if kind == 'configuration':
        run['relationships']['configuration-version']['data'][
            'id'
        ] = 'cv-foreign'
    if kind == 'intervening':
        ws['relationships']['current-run']['data']['id'] = 'run-other'
    if kind == 'destroy':
        run['attributes']['is-destroy'] = True
    with pytest.raises(ValueError):
        guard(REQ, ws, 'owned', run, 'cv-test')


def test_remote_mock_contract_rejects_real_output() -> None:
    output = dict(validate(REQ), simulated=False)
    with pytest.raises(ValueError):
        validate(REQ, output)


def test_ec2_edges_never_apply_after_approval_failure() -> None:
    tasks = yaml.safe_load(
        (ROOT / 'bootstrap/tasks/configure_aap.yml').read_text()
    )
    edges = next(
        t['vars']['ec2_edges']
        for t in tasks
        if t['name'] == 'Reconcile workflow edges'
    )
    e = {x['id']: x for x in edges}
    assert e['approval']['success'] == ['ec2_apply']
    assert e['approval']['failure'] == ['ec2_cleanup']
    for node in ['ec2_plan', 'ec2_apply', 'ec2_onboard']:
        assert e[node]['failure'] == ['ec2_cleanup']
    assert e['ec2_cleanup']['success'] == []


def test_remote_mock_handoff_in_separate_ansible_jobs(tmp_path: Path) -> None:
    for fault in ['none', 'cmdb_timeout']:
        work = tmp_path / fault
        work.mkdir()
        variables: dict[str, Any] = {
            'demo_runtime': {
                'scenario': 'ec2',
                'ec2': REQ,
                'allow_destroy_on_failure': True,
                'tfe_workspace_id': 'ws-test',
                'tfe_address': 'https://unused.invalid',
                'tfe_verify_tls': True,
            },
            'ec2_fault': fault,
            'ec2_tf_output': validate(REQ),
            'ec2_run_id': 'run-test',
            'ec2_configuration_version': 'cv-test',
        }
        env = dict(
            os.environ,
            ANSIBLE_CONFIG=str(ROOT / 'ansible.cfg'),
            ANSIBLE_LOCAL_TEMP=str(work / 'tmp'),
            ANSIBLE_LIBRARY=str(ROOT / 'library'),
            ANSIBLE_CALLBACK_PLUGINS=str(ROOT / 'tests/callback_plugins'),
            ANSIBLE_CALLBACKS_ENABLED='capture',
            TFE_TOKEN='MOCK-no-network',
        )
        for stage in (
            ['ec2_onboard', 'ec2_evidence']
            if fault == 'none'
            else ['ec2_onboard']
        ):
            extra = work / 'extra.json'
            extra.write_text(json.dumps(variables))
            artifact = work / (stage + '.json')
            env['DEMO_TEST_ARTIFACTS'] = str(artifact)
            result = subprocess.run(
                [
                    str(ROOT / '.venv/bin/ansible-playbook'),
                    'ansible/playbooks/' + stage + '.yml',
                    '-e',
                    '@' + str(extra),
                ],
                cwd=ROOT,
                env=env,
                capture_output=True,
                text=True,
            )
            assert result.returncode == (0 if fault == 'none' else 2), (
                result.stdout + result.stderr
            )
            variables.update(json.loads(artifact.read_text()))
        if fault == 'none':
            assert variables['ec2_evidence']['outcome'] == 'succeeded'
        else:
            assert variables['ec2_mock_state']['cmdb'] == 'MOCK-CMDB-REQ-TEST'
            assert 'email' not in variables['ec2_mock_state']
