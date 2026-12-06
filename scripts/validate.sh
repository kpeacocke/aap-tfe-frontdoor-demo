#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
export ANSIBLE_CONFIG="$ROOT/ansible.cfg"
export ANSIBLE_COLLECTIONS_PATH="$ROOT/.collections"
export ANSIBLE_LOCAL_TEMP="$ROOT/.cache/ansible/tmp"
export ANSIBLE_LIBRARY="$ROOT/library"
mkdir -p "$ANSIBLE_LOCAL_TEMP"
bash -n scripts/demo.sh scripts/validate.sh
.venv/bin/python -m py_compile scripts/ec2_demo.py library/ec2_mock.py
.venv/bin/python -m pytest -q tests
for playbook in bootstrap/bootstrap.yml bootstrap/teardown.yml ansible/playbooks/*.yml; do
  .venv/bin/ansible-playbook --syntax-check "$playbook"
done
.venv/bin/ansible-playbook tests/contract.yml
DEMO_CONFIG="$ROOT/tests/fixtures/ec2.yml" DEMO_PROFILE=local-demo .venv/bin/ansible-playbook tests/bootstrap_ec2_config.yml
for profile in local-demo rhpds customer-sandbox; do
  DEMO_CONFIG="$ROOT/tests/fixtures/demo.yml" DEMO_PROFILE="$profile" .venv/bin/ansible-playbook tests/bootstrap_config.yml
done
if command -v terraform >/dev/null 2>&1; then
  for scenario in no-cloud ec2-mock; do
    terraform -chdir="terraform/$scenario" fmt -check
    terraform -chdir="terraform/$scenario" init -backend=false -input=false
    terraform -chdir="terraform/$scenario" validate
  done
else
  echo 'Terraform CLI absent: HCL parsed by tests; native validate not run.'
fi
