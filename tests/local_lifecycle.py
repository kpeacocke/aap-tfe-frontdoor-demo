#!/usr/bin/env python3
"""Real local Terraform lifecycle and separate Ansible processes.

No AAP/TFE access.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from typing import Any, Mapping

ROOT = Path(__file__).resolve().parents[1]
service: dict[str, Any] = {
    'name': 'checkout-test',
    'environment': 'test',
    'vlan_id': 120,
    'subnet_cidr': '10.42.120.0/24',
    'change_reference': 'CHG-LOCAL-001',
}


def run(
    args: list[str], cwd: Path, env: Mapping[str, str] | None = None
) -> str:
    result = subprocess.run(
        args, cwd=cwd, env=env, text=True, capture_output=True
    )
    if result.returncode:
        raise RuntimeError(result.stdout + result.stderr)
    return result.stdout


with tempfile.TemporaryDirectory(prefix='frontdoor-lifecycle-') as temp:
    work = Path(temp)
    shutil.copy(ROOT / 'terraform/no-cloud/main.tf', work / 'main.tf')
    (work / 'terraform.tfvars.json').write_text(json.dumps(service))
    run(['terraform', 'init', '-backend=false', '-input=false'], work)
    run(['terraform', 'plan', '-input=false', '-out=demo.plan'], work)
    run(['terraform', 'apply', '-input=false', 'demo.plan'], work)
    output = json.loads(
        run(['terraform', 'output', '-json', 'network_service'], work)
    )
    repeat = subprocess.run(
        ['terraform', 'plan', '-input=false', '-detailed-exitcode'],
        cwd=work,
        capture_output=True,
    )
    assert (
        repeat.returncode == 0
    ), 'Identical second Terraform plan must have no changes'
    variables: dict[str, Any] = {
        'demo_runtime': {
            'service': service,
            'tfe_workspace_id': 'ws-LOCALTEST',
            'tfe_address': 'https://unused.invalid',
            'tfe_verify_tls': True,
            'tfe_poll_timeout': 30,
        },
        'demo_tf_output': output,
        'demo_run_id': 'local-test-run',
        'demo_configuration_version': 'local-test-cv',
    }
    environment = dict(
        os.environ,
        ANSIBLE_CONFIG=str(ROOT / 'ansible.cfg'),
        ANSIBLE_COLLECTIONS_PATH=str(ROOT / '.collections'),
        ANSIBLE_LIBRARY=str(ROOT / 'library'),
        ANSIBLE_CALLBACK_PLUGINS=str(ROOT / 'tests/callback_plugins'),
        ANSIBLE_CALLBACKS_ENABLED='capture',
        ANSIBLE_LOCAL_TEMP=str(work / 'ansible-tmp'),
        TFE_TOKEN='local-test-not-a-real-token',
    )
    for stage in ['network_change', 'validation', 'evidence']:
        extra = work / 'extra.json'
        extra.write_text(json.dumps(variables))
        artifact = work / (stage + '.json')
        environment['DEMO_TEST_ARTIFACTS'] = str(artifact)
        run(
            [
                str(ROOT / '.venv/bin/ansible-playbook'),
                'ansible/playbooks/' + stage + '.yml',
                '-e',
                '@' + str(extra),
            ],
            ROOT,
            environment,
        )
        variables.update(json.loads(artifact.read_text()))
    assert variables['demo_evidence']['validation']['passed'] is True
    assert variables['demo_evidence']['mode'] == 'no-cloud-simulated-network'
    run(['terraform', 'destroy', '-auto-approve', '-input=false'], work)
    state = json.loads(run(['terraform', 'show', '-json'], work))
    assert (
        not state.get('values', {}).get('root_module', {}).get('resources', [])
    )
    print(
        'PASS: real local Terraform plan/apply, repeat no-change plan, '
        'isolated Ansible artifact hand-off, validation, evidence and destroy'
    )
