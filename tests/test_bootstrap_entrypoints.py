"""Exercise real play-level setup, not just wrapped load.yml tasks."""

import os
from pathlib import Path
import subprocess
import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize('playbook', ['bootstrap', 'teardown'])
@pytest.mark.parametrize('fixture', ['demo', 'ec2'])
def test_entrypoint_loads_configuration_before_platform_defaults(
    playbook: str, fixture: str, tmp_path: Path
) -> None:
    env = dict(
        os.environ,
        ANSIBLE_CONFIG=str(ROOT / 'ansible.cfg'),
        ANSIBLE_COLLECTIONS_PATH=str(ROOT / '.collections'),
        ANSIBLE_LOCAL_TEMP=str(tmp_path / 'ansible'),
        DEMO_CONFIG=str(ROOT / f'tests/fixtures/{fixture}.yml'),
        DEMO_PROFILE='local-demo',
    )
    for key in [
        'CONTROLLER_OAUTH_TOKEN',
        'CONTROLLER_PASSWORD',
        'TFE_TOKEN',
        'TFE_RUNTIME_TOKEN',
    ]:
        env.pop(key, None)
    result = subprocess.run(
        [
            str(ROOT / '.venv/bin/ansible-playbook'),
            f'bootstrap/{playbook}.yml',
            '--tags',
            'load_config',
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert 'Set exact resource names and ownership marker' in result.stdout
    assert 'failed=0' in result.stdout
    assert 'Refuse unowned name collisions' not in result.stdout
