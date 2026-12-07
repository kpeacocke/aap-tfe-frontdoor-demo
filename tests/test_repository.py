from pathlib import Path
import json
import subprocess
from typing import Any, cast
import yaml
import hcl2.api as hcl2_api

ROOT = Path(__file__).resolve().parents[1]
YamlValue = (
    str
    | int
    | float
    | bool
    | None
    | list['YamlValue']
    | dict[str, 'YamlValue']
)


def test_yaml_and_hcl_parse() -> None:
    for folder in ['bootstrap', 'ansible', 'config', 'tests', 'collections']:
        for path in (ROOT / folder).rglob('*.yml'):
            yaml.safe_load(path.read_text())
    for path in (ROOT / 'terraform').glob('*/main.tf'):
        with path.open() as f:
            result = cast(
                dict[str, Any],
                hcl2_api.load(f),  # pyright: ignore[reportUnknownMemberType]
            )
        expected = (
            {'aws_instance', 'aws_vpc', 'aws_subnet', 'aws_security_group'}
            if path.parent.name == 'ec2-aws'
            else {'terraform_data'}
        )
        assert {
            key for resource in result['resource'] for key in resource
        } == expected


def test_collection_requirements_match() -> None:
    assert (ROOT / 'bootstrap/requirements.yml').read_text() == (
        ROOT / 'collections/requirements.yml'
    ).read_text()


def test_module_arguments_match_installed_schema() -> None:
    # Check installed collection arguments, beyond Ansible syntax checking.
    all_tasks: list[dict[str, YamlValue]] = []

    def walk(value: YamlValue) -> None:
        if isinstance(value, dict):
            all_tasks.append(value)
            for child in value.values():
                walk(child)
        elif isinstance(value, list):
            for child in value:
                walk(child)

    for folder in ['bootstrap', 'ansible']:
        for path in (ROOT / folder).rglob('*.yml'):
            walk(yaml.safe_load(path.read_text()))
    schemas: dict[str, set[str]] = {}
    for task in all_tasks:
        for module, args in task.items():
            if module.startswith(
                ('awx.awx.', 'hashicorp.terraform.')
            ) and isinstance(args, dict):
                if module not in schemas:
                    raw = subprocess.check_output(
                        [str(ROOT / '.venv/bin/ansible-doc'), '-j', module],
                        cwd=ROOT,
                    )
                    options: dict[str, dict[str, Any]] = json.loads(raw)[
                        module
                    ]['doc']['options']
                    schemas[module] = set(options) | {
                        a
                        for v in options.values()
                        for a in v.get('aliases', [])
                    }
                assert not (set(args) - schemas[module]), (
                    module,
                    set(args) - schemas[module],
                )


def test_only_exact_run_can_be_applied() -> None:
    play = yaml.safe_load(
        (ROOT / 'ansible/playbooks/terraform_apply.yml').read_text()
    )[0]
    applies = [
        t['hashicorp.terraform.run']
        for t in play['tasks']
        if 'hashicorp.terraform.run' in t
    ]
    assert len(applies) == 1
    assert applies[0]['state'] == 'applied'
    assert applies[0]['run_id'] == '{{ demo_run_id }}'
    assert 'workspace_id' not in applies[0]


def test_failure_edges_cover_approval_and_plan() -> None:
    tasks = yaml.safe_load(
        (ROOT / 'bootstrap/tasks/configure_aap.yml').read_text()
    )
    edges = next(
        t['vars']['network_edges']
        for t in tasks
        if t['name'] == 'Reconcile workflow edges'
    )
    for node in ['approval', 'terraform_plan', 'terraform_apply']:
        assert next(e for e in edges if e['id'] == node)['failure'] == [
            'cleanup'
        ]
