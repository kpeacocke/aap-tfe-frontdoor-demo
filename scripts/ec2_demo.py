#!/usr/bin/env python3
"""Run and independently verify the bundled Customer mock EC2 scenarios."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import uuid
from typing import Any, Mapping

ROOT = Path(__file__).resolve().parents[1]
LEDGER_FILE = 'ledger.json'
TOOLS_REQUIRED = (
    'Install Ansible and Terraform or use the existing repository venv'
)


def check(condition: object, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def _verify_replay(
    work: Path,
    rid: str,
    command: list[str],
    environment: Mapping[str, str],
    ledger: Mapping[str, Any],
) -> None:
    replay = subprocess.run(
        command,
        cwd=ROOT,
        env=dict(
            environment,
            DEMO_TEST_ARTIFACTS=str(work / 'replay-artifacts.json'),
        ),
        text=True,
        capture_output=True,
        timeout=120,
    )
    (work / 'replay.log').write_text(replay.stdout + replay.stderr)
    check(replay.returncode == 0, 'Idempotent replay failed')
    repeated = json.loads((work / LEDGER_FILE).read_text())
    check(
        repeated['resources'] == ledger['resources']
        and repeated['notifications'] == ledger['notifications'],
        'Replay duplicated effects',
    )
    check(
        sum(e['stage'] == 'tfe_apply' for e in repeated['events']) == 1,
        'Replay reapplied Terraform',
    )
    repeat_plan = subprocess.run(
        [
            'terraform',
            'plan',
            '-input=false',
            '-no-color',
            '-detailed-exitcode',
        ],
        cwd=work / rid,
        env=environment,
        text=True,
        capture_output=True,
    )
    (work / 'repeat-plan.log').write_text(
        repeat_plan.stdout + repeat_plan.stderr,
    )
    check(
        repeat_plan.returncode == 0,
        'Unchanged Terraform plan has drift',
    )


def _verify_failure(
    scenario: str,
    record: Mapping[str, Any],
    events: list[str],
    owned: Mapping[str, Any],
    notices: list[str],
    tf_resources: list[dict[str, Any]],
) -> None:
    if scenario == 'failure':
        check(
            record['status'] == 'failed_cleaned'
            and record['quota'] == 'released',
            'Failure not closed correctly',
        )
        check(
            not owned and not tf_resources and notices == ['failure-cleaned'],
            'Residual resources after cleanup',
        )
        check(
            events.index('cmdb_created')
            < events.index('cmdb_deleted')
            < events.index('tfe_destroy')
            < events.index('failure_email'),
            'Cleanup ordering incorrect',
        )
    else:
        check(
            record['status'] == 'recovery_pending'
            and record['quota'] == 'reserved',
            'Cleanup failure concealed or quota released early',
        )
        check(
            {v['kind'] for v in owned.values()} == {'ad', 'dns'}
            and len(tf_resources) == 1,
            'Recovery residuals incorrect',
        )
        check(
            not notices and 'tfe_destroy' not in events,
            'Incomplete cleanup incorrectly reported as complete',
        )


def _ansible_executable() -> str:
    candidate = os.environ.get('ANSIBLE_PLAYBOOK') or str(
        ROOT / '.venv/bin/ansible-playbook'
    )
    if Path(candidate).is_file():
        return candidate
    discovered = shutil.which('ansible-playbook')
    if not discovered:
        raise RuntimeError(TOOLS_REQUIRED)
    return discovered


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        'scenario',
        nargs='?',
        default='all',
        choices=['all', 'success', 'failure', 'cleanup-failure'],
    )
    args = parser.parse_args()
    ansible = _ansible_executable()
    if not shutil.which('terraform'):
        raise RuntimeError(TOOLS_REQUIRED)
    out = (
        ROOT
        / '.runs'
        / (
            'ec2-'
            + time.strftime('%Y%m%d-%H%M%S')
            + '-'
            + uuid.uuid4().hex[:6]
        )
    )
    out.mkdir(parents=True)
    environment = dict(
        os.environ,
        ANSIBLE_CONFIG=str(ROOT / 'ansible.cfg'),
        ANSIBLE_LOCAL_TEMP=str(out / 'ansible-tmp'),
        ANSIBLE_REMOTE_TEMP=str(out / 'remote-tmp'),
        ANSIBLE_LIBRARY=str(ROOT / 'library'),
        ANSIBLE_CALLBACK_PLUGINS=str(ROOT / 'tests/callback_plugins'),
        ANSIBLE_CALLBACKS_ENABLED='capture',
        ANSIBLE_NOCOLOR='1',
        CHECKPOINT_DISABLE='1',
    )
    scenarios = (
        ['success', 'failure', 'cleanup-failure']
        if args.scenario == 'all'
        else [args.scenario]
    )
    summaries: list[dict[str, Any]] = []
    for scenario in scenarios:
        work = out / scenario
        work.mkdir()
        rid = 'REQ-' + scenario.upper()
        fault = {
            'success': 'none',
            'failure': 'cmdb_timeout',
            'cleanup-failure': 'cleanup_failure',
        }[scenario]
        request: dict[str, Any] = {
            'id': rid,
            'owner': 'alice',
            'project': 'Finance',
            'hostname': 'fin-web-01',
            'vcpu': 2,
            'approved': True,
        }
        extra = work / 'input.json'
        extra.write_text(
            json.dumps(
                {
                    'ec2_state_dir': str(work),
                    'ec2_request': request,
                    'ec2_fault': fault,
                }
            )
        )
        environment['DEMO_TEST_ARTIFACTS'] = str(work / 'artifacts.json')
        command = [
            ansible,
            'ansible/playbooks/ec2_local.yml',
            '-e',
            '@' + str(extra),
            '-e',
            'ansible_python_interpreter=' + sys.executable,
        ]
        print(
            f'Running {scenario}: MOCK TFE/EC2/enterprise systems, '
            'REAL Ansible/Terraform',
            flush=True,
        )
        proc = subprocess.run(
            command,
            cwd=ROOT,
            env=environment,
            text=True,
            capture_output=True,
            timeout=240,
        )
        (work / 'ansible.log').write_text(proc.stdout + proc.stderr)
        try:
            check(
                (work / LEDGER_FILE).exists(),
                'No ledger created; inspect ansible.log',
            )
            ledger = json.loads((work / LEDGER_FILE).read_text())
            record = ledger['requests'][rid]
            events = [
                e['stage'] for e in ledger['events'] if e['request_id'] == rid
            ]
            owned = {
                k: v
                for k, v in ledger['resources'].items()
                if v['request_id'] == rid
            }
            notices = [
                n['outcome']
                for n in ledger['notifications']
                if n['request_id'] == rid
            ]
            check(
                ledger['resources']['FOREIGN-DNS']
                == {
                    'request_id': 'OTHER',
                    'kind': 'dns',
                    'value': 'must-survive',
                },
                'Unrelated object changed',
            )
            check(
                events.index('tfe_apply')
                < events.index('ad_created')
                < events.index('dns_created')
                < events.index('cmdb_created'),
                'Workflow order incorrect',
            )
            state = json.loads(
                subprocess.check_output(
                    ['terraform', 'show', '-json'],
                    cwd=work / rid,
                    env=environment,
                )
            )
            tf_resources = (
                state.get('values', {})
                .get('root_module', {})
                .get('resources', [])
            )
            if scenario == 'success':
                check(proc.returncode == 0, 'Success job failed')
                check(
                    record['status'] == 'succeeded'
                    and record['quota'] == 'allocated',
                    'Success state incorrect',
                )
                check(
                    {v['kind'] for v in owned.values()}
                    == {'ad', 'dns', 'cmdb', 'patch'},
                    'Missing integration resources',
                )
                check(
                    notices == ['success'] and len(tf_resources) == 1,
                    'Wrong success evidence',
                )
                check(
                    events.index('patch_created')
                    < events.index('success_email'),
                    'Email before patching',
                )
                # Replay must not provision again or send another email.
                _verify_replay(work, rid, command, environment, ledger)
            else:
                check(
                    proc.returncode != 0,
                    'Failed provisioning must remain a failed job',
                )
                check(
                    'cmdb_timeout_after_write' in events
                    and 'reconcile_lookup' in events,
                    'Missing ambiguous-write reconciliation',
                )
                check(
                    'success' not in notices and 'patch_created' not in events,
                    'Failure continued to success',
                )
                _verify_failure(
                    scenario,
                    record,
                    events,
                    owned,
                    notices,
                    tf_resources,
                )
            # Capture initial artifacts before replay overwrites them.
            summary: dict[str, Any] = {
                'scenario': scenario,
                'passed': True,
                'ansible_exit_code': proc.returncode,
                'status': record['status'],
                'quota': record['quota'],
                'residual_ids': list(owned),
                'terraform_resource_count': len(tf_resources),
                'unrelated_resource_preserved': True,
                'notifications': notices,
                'evidence_dir': str(work),
            }
            summaries.append(summary)
            print('PASS ' + scenario + ': ' + record['status'], flush=True)
        except Exception:
            print(proc.stdout + proc.stderr)
            print('Evidence retained at ' + str(work), file=sys.stderr)
            raise
    versions: dict[str, str] = {}
    for name, command in [
        ('terraform', ['terraform', 'version']),
        ('ansible', [ansible, '--version']),
    ]:
        versions[name] = subprocess.check_output(
            command, cwd=ROOT, env=environment, text=True
        ).splitlines()[0]
    hashes = {
        str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in [
            ROOT / 'library/ec2_mock.py',
            ROOT / 'ansible/playbooks/ec2_local.yml',
            ROOT / 'terraform/ec2-mock/main.tf',
        ]
    }
    report: dict[str, Any] = {
        'mode': 'LOCAL MOCK DEMO',
        'platform_validation': 'AAP and TFE not exercised',
        'real': [
            'Ansible playbook execution',
            'Terraform plan/apply/state/destroy',
        ],
        'mocked': [
            'TFE orchestration and approval',
            'EC2',
            'AD',
            'Infoblox',
            'ServiceNow',
            'patching',
            'email',
        ],
        'versions': versions,
        'source_sha256': hashes,
        'scenarios': summaries,
    }
    (out / 'report.json').write_text(json.dumps(report, indent=2))
    print('Evidence: ' + str(out / 'report.json'))
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)
