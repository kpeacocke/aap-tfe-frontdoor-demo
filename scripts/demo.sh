#!/usr/bin/env bash
set -euo pipefail
umask 077
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
ACTION="${1:-help}"
if [[ "$ACTION" == run ]]; then
  shift
  exec "${PYTHON:-python3}" scripts/run_demo.py "$@"
fi
PROFILE="${2:-local-demo}"
CONFIG="${3:-$ROOT/config/demo.yml}"
# Local EC2 scenarios reuse existing Ansible if available and need no remote credentials.
if [[ "$ACTION" == ec2 ]]; then
  exec "${PYTHON:-python3}" scripts/ec2_demo.py "${2:-all}"
fi
case "$ACTION" in
  bootstrap|teardown|validate|deps) ;;
  *) echo "Usage: $0 {bootstrap|teardown|validate|deps|ec2|run} [local-demo|rhpds|customer-sandbox] [config.yml]"; exit 2 ;;
esac
case "$PROFILE" in local-demo|rhpds|customer-sandbox) ;; *) echo 'Unknown profile' >&2; exit 2 ;; esac
PYTHON="${PYTHON:-python3}"
"$PYTHON" -c 'import sys; assert (3,11) <= sys.version_info[:2] <= (3,13), "Use Python 3.11–3.13"'
[[ -x .venv/bin/python ]] || "$PYTHON" -m venv .venv
export ANSIBLE_CONFIG="$ROOT/ansible.cfg"
export ANSIBLE_COLLECTIONS_PATH="$ROOT/.collections"
export ANSIBLE_LOCAL_TEMP="$ROOT/.cache/ansible/tmp"
mkdir -p "$ANSIBLE_LOCAL_TEMP"
.venv/bin/python -m pip install --disable-pip-version-check -r requirements.txt
.venv/bin/ansible-galaxy collection install -r bootstrap/requirements.yml -p .collections
if [[ "$ACTION" == deps ]]; then exit 0; fi
if [[ "$ACTION" == validate ]]; then
  .venv/bin/python -m pip install --disable-pip-version-check -r requirements-dev.txt
  exec scripts/validate.sh
fi
[[ -f "$CONFIG" ]] || { echo "Copy config/demo.yml.example to $CONFIG and edit it." >&2; exit 2; }
: "${CONTROLLER_OAUTH_TOKEN:?Export a bootstrap AAP token}"
: "${TFE_TOKEN:?Export a bootstrap TFE token}"
if [[ "$ACTION" == bootstrap ]]; then
  : "${TFE_RUNTIME_TOKEN:?Export a separate runtime token authorised for this demo workspace}"
fi
# Pass filenames through environment variables; never shell-interpolate YAML or secrets.
export DEMO_CONFIG="$CONFIG" DEMO_PROFILE="$PROFILE"
exec .venv/bin/ansible-playbook "bootstrap/$ACTION.yml"
