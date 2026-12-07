#!/usr/bin/env python3
"""Credential-driven launcher. .env is parsed as data, never executed."""
import argparse
import base64
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener, HTTPRedirectHandler
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]


def load_env(path, env):
    if not path.exists():
        return
    for number, line in enumerate(path.read_text().splitlines(), 1):
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        match = re.fullmatch(r'(?:export\s+)?([A-Z][A-Z0-9_]*)\s*=\s*(.*)', line)
        if not match:
            raise ValueError(f'Invalid .env assignment on line {number}')
        key, value = match.groups()
        if value.startswith(('"', "'")):
            if len(value) < 2 or value[-1] != value[0]:
                raise ValueError(f'Unclosed quote on .env line {number}')
            value = value[1:-1]
        elif ' #' in value:
            value = value.split(' #', 1)[0].rstrip()
        # No interpolation, command substitution, or shell evaluation.
        env.setdefault(key, value)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def api(origin, path, token=None, data=None, *, basic=None, method=None):
    authorization = 'Bearer ' + token if token else 'Basic ' + base64.b64encode((basic[0] + ":" + basic[1]).encode()).decode()
    request = Request(origin + path, data=None if data is None else json.dumps(data).encode(),
                      headers={'Authorization': authorization, 'Content-Type': 'application/json'}, method=method)
    try:
        with build_opener(NoRedirect).open(request, timeout=30) as response:
            return None if response.status == 204 else json.load(response)
    except HTTPError as exc:
        raise ValueError(f'Platform API returned HTTP {exc.code} for {path}; check access and permissions') from None
    except URLError:
        raise ValueError('Platform connection failed; check URL, network and certificate trust') from None


def required(env, key):
    if not env.get(key):
        raise ValueError(f'Set {key} in .env')
    return env[key]


@contextmanager
def aap_login(cfg, env, check=False):
    """Keep a generated PAT only for this invocation and revoke it on exit."""
    if env.get('CONTROLLER_OAUTH_TOKEN'):
        yield
        return
    basic = (required(env, 'CONTROLLER_USERNAME'), required(env, 'CONTROLLER_PASSWORD'))
    if ':' in basic[0]:
        raise ValueError('CONTROLLER_USERNAME cannot contain a colon')
    host = cfg['aap']['host']
    base = '/api/gateway/v1/' if cfg['aap']['api_prefix'] == '/api/controller/' else '/api/v2/'
    if check:
        api(host, base + 'me/', basic=basic)
        yield
        return
    try:
        created = api(host, base + 'tokens/', basic=basic,
                      data={'description': 'EC2 demo launcher temporary token', 'scope': 'write', 'application': None})
    except ValueError as exc:
        raise ValueError('AAP password login/token creation failed. Check the URL, API prefix and local admin credentials. '
                         'If password API authentication is disabled, supply CONTROLLER_OAUTH_TOKEN. ' + str(exc)) from None
    token = created.get('token')
    token_id = created.get('id')
    if not isinstance(token, str) or not token or type(token_id) is not int:
        raise ValueError('AAP did not return a usable token. Inspect your Tokens page for a launcher token to revoke.')
    env['CONTROLLER_OAUTH_TOKEN'] = token
    try:
        yield
    finally:
        try:
            api(host, base + f'tokens/{token_id}/', token, method='DELETE')
        except ValueError:
            print(f'Could not revoke launcher token {token_id}; revoke it in your AAP user Tokens page.', file=sys.stderr)
        finally:
            env.pop('CONTROLLER_OAUTH_TOKEN', None)


def aws(env, *args):
    try:
        result = subprocess.run(['aws', *args, '--region', env['AWS_REGION'], '--output', 'json'],
                                env=env, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        raise ValueError('AWS CLI v2 is required and must be reachable') from None
    if result.returncode:
        raise ValueError('AWS access/discovery failed for ' + ' '.join(args[:2]) + '; check credentials, region and permissions')
    return json.loads(result.stdout)


def source_settings(env, root=None):
    """Resolve release metadata or a clean Git checkout, never require user SCM inputs."""
    root = root or ROOT
    package_path = root / 'config/package.json'
    package = json.loads(package_path.read_text()) if package_path.exists() else {}
    url = env.get('DEMO_SCM_URL') or package.get('scm_url')
    revision = env.get('DEMO_SCM_REVISION') or package.get('scm_revision')
    explicit_revision = bool(revision)

    def git(*args):
        try:
            result = subprocess.run(['git', *args], cwd=root, capture_output=True, text=True, timeout=15)
        except (OSError, subprocess.TimeoutExpired):
            return ''
        return result.stdout.strip() if result.returncode == 0 else ''

    inferred_url = not url
    url = url or git('remote', 'get-url', 'origin')
    # A presenter's SSH key is not available on AAP. Use HTTPS for inferred
    # github.com remotes unless an AAP SCM credential was explicitly selected.
    if inferred_url and not env.get('AAP_SCM_CREDENTIAL'):
        match = re.fullmatch(r'(?:git@github\.com:|ssh://git@github\.com/)([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)', url or '')
        if match:
            url = 'https://github.com/' + match.group(1)
    if not url:
        raise ValueError('Demo publication is incomplete: no packaged source URL or Git origin. '
                         'The maintainer must publish this repository and configure its origin; no SCM entry is needed in your .env.')
    revision = revision or git('rev-parse', 'HEAD')
    if not re.fullmatch(r'[0-9a-f]{40}', revision or ''):
        raise ValueError('Demo package has no pinned commit. Use a published Git checkout or a completed config/package.json.')
    if not explicit_revision and git('status', '--porcelain', '--untracked-files=normal'):
        raise ValueError('This checkout contains unpublished changes. The maintainer must commit and push the demo before AAP can fetch it.')
    # Never transfer HTTP credentials embedded in a Git remote into generated configuration.
    from urllib.parse import urlsplit
    if url.startswith('https://'):
        parsed = urlsplit(url)
        if not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError('Git source must use an HTTPS URL without embedded credentials or query parameters')
    elif not (url.startswith('git@') or url.startswith('ssh://')):
        raise ValueError('Git source must be an HTTPS or SSH repository URL reachable by AAP')
    return url, revision


def select_availability_zone(env, instance_type, requested=None):
    offerings = aws(env, 'ec2', 'describe-instance-type-offerings', '--location-type', 'availability-zone',
                    '--filters', 'Name=instance-type,Values=' + instance_type)['InstanceTypeOfferings']
    zones = aws(env, 'ec2', 'describe-availability-zones', '--filters',
                'Name=state,Values=available', 'Name=zone-type,Values=availability-zone')['AvailabilityZones']
    supported = {row['Location'] for row in offerings}
    available = {row['ZoneName'] for row in zones if row.get('State') == 'available'}
    candidates = sorted(supported & available)
    if requested:
        if requested not in candidates:
            raise ValueError(f'{instance_type} is not offered in an enabled standard Availability Zone {requested}. '
                             'Choose another subnet/zone or instance type.')
        return requested
    if not candidates:
        raise ValueError(f'No enabled standard Availability Zone offers {instance_type} in {env["AWS_REGION"]}')
    return candidates[0]


def configuration(env, state):
    scm_url, scm_revision = source_settings(env)
    mode = env.get('EC2_MODE', 'aws')
    if mode not in ('aws', 'mock'):
        raise ValueError('EC2_MODE must be aws or mock')
    cfg = {'scenario': 'ec2', 'provider': 'aws' if mode == 'aws' else 'no-cloud',
           'prefix': env.get('DEMO_PREFIX', 'ec2-demo'), 'owner_id': state['owner_id'],
           'aap': {'host': required(env, 'AAP_HOST').rstrip('/'),
                   'api_prefix': env.get('AAP_API_PREFIX', '/api/controller/'), 'validate_certs': True,
                   'scm_url': scm_url, 'scm_revision': scm_revision,
                   'execution_environment': env.get('AAP_EXECUTION_ENVIRONMENT', 'frontdoor-demo-ee'),
                   'execution_environment_image': env.get('AAP_EXECUTION_ENVIRONMENT_IMAGE', ''),
                   'registry_credential': env.get('AAP_REGISTRY_CREDENTIAL', ''),
                   'scm_credential': env.get('AAP_SCM_CREDENTIAL', '')},
           'tfe': {'address': env.get('TFE_ADDRESS', 'https://app.terraform.io').rstrip('/'),
                   'organisation': required(env, 'TFE_ORGANISATION'), 'verify_tls': True,
                   'terraform_version': env.get('TERRAFORM_VERSION', '1.11.4'), 'poll_timeout': 900},
           'ec2': {'request_id': env.get('EC2_REQUEST_ID', 'REQ-DEMO-001'),
                   'hostname': 'demo-web-01', 'owner': 'demo-user', 'allow_destroy_on_failure': True}}
    if mode == 'aws':
        env.setdefault('AWS_REGION', env.get('AWS_DEFAULT_REGION', 'us-east-1'))
        if env['AWS_REGION'] == 'us-east':
            raise ValueError('Use AWS_REGION=us-east-1 (Virginia) or us-east-2 (Ohio)')
        identity = aws(env, 'sts', 'get-caller-identity')
        subnet = env.get('AWS_SUBNET_ID', '')
        sg = env.get('AWS_SECURITY_GROUP_ID', '')
        if sg and not subnet:
            raise ValueError('AWS_SECURITY_GROUP_ID requires AWS_SUBNET_ID; omit both for an isolated demo network')
        create_network = not subnet
        if subnet:
            subnet_info = aws(env, 'ec2', 'describe-subnets', '--subnet-ids', subnet)['Subnets'][0]
            if not sg:
                groups = aws(env, 'ec2', 'describe-security-groups', '--filters',
                             'Name=vpc-id,Values=' + subnet_info['VpcId'], 'Name=group-name,Values=default')['SecurityGroups']
                if not groups:
                    raise ValueError('No default security group in the selected VPC; set AWS_SECURITY_GROUP_ID')
                sg = groups[0]['GroupId']
            group = aws(env, 'ec2', 'describe-security-groups', '--group-ids', sg)['SecurityGroups'][0]
            if group['VpcId'] != subnet_info['VpcId']:
                raise ValueError('Subnet and security group must belong to the same VPC')
        instance_type = env.get('AWS_INSTANCE_TYPE', 't3.micro')
        requested_zone = env.get('AWS_AVAILABILITY_ZONE')
        if subnet:
            if requested_zone and requested_zone != subnet_info['AvailabilityZone']:
                raise ValueError('AWS_AVAILABILITY_ZONE does not match the supplied subnet')
            requested_zone = subnet_info['AvailabilityZone']
        availability_zone = select_availability_zone(env, instance_type, requested_zone)
        ami = env.get('AWS_AMI_ID') or aws(env, 'ssm', 'get-parameter', '--name',
              '/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64')['Parameter']['Value']
        cfg['aws'] = {'create_network': 'true' if create_network else 'false', 'region': env['AWS_REGION'], 'account_id': identity['Account'], 'subnet_id': subnet,
                      'security_group_id': sg, 'ami_id': ami, 'instance_type': instance_type, 'availability_zone': availability_zone}
        # Resolve profile/SSO credentials locally; never write them to generated config.
        if not env.get('AWS_ACCESS_KEY_ID'):
            credentials = aws(env, 'configure', 'export-credentials', '--format', 'process')
            env['AWS_ACCESS_KEY_ID'] = credentials['AccessKeyId']
            env['AWS_SECRET_ACCESS_KEY'] = credentials['SecretAccessKey']
            env['AWS_SESSION_TOKEN'] = credentials.get('SessionToken', '')
        required(env, 'AWS_SECRET_ACCESS_KEY')
    return cfg


def run(args, env):
    load_env(Path(args.env_file), env)
    if not env.get('CONTROLLER_OAUTH_TOKEN'):
        required(env, 'CONTROLLER_USERNAME')
        required(env, 'CONTROLLER_PASSWORD')
    required(env, 'TFE_TOKEN')
    if not env.get('TFE_RUNTIME_TOKEN'):
        env['TFE_RUNTIME_TOKEN'] = env['TFE_TOKEN']
    if not env.get('PYTHON'):
        candidates = [str(ROOT / '.venv/bin/python')] + [shutil.which('python' + version) for version in ('3.13', '3.12', '3.11')]
        for candidate in candidates:
            if candidate and Path(candidate).exists():
                check = subprocess.run([candidate, '-c', 'import sys; sys.exit(not ((3,11) <= sys.version_info[:2] <= (3,13)))'], capture_output=True)
                if check.returncode == 0:
                    env['PYTHON'] = candidate
                    break
        else:
            raise ValueError('Install Python 3.11–3.13 or set PYTHON to its executable')
    env['ROTATE_RUNTIME_TOKEN'] = 'true'
    folder = ROOT / '.runs' / 'launcher' / env.get('DEMO_PREFIX', 'ec2-demo')
    if not re.fullmatch(r'[a-z][a-z0-9-]{5,23}', env.get('DEMO_PREFIX', 'ec2-demo')):
        raise ValueError('DEMO_PREFIX must be 6–24 lowercase letters, digits or hyphens')
    state_file = folder / 'owner.json'
    if args.teardown and not state_file.exists():
        raise ValueError('No local ownership record for this prefix; refusing teardown')
    folder.mkdir(parents=True, exist_ok=True)
    state = json.loads(state_file.read_text()) if state_file.exists() else {'owner_id': str(uuid4())}
    state_file.write_text(json.dumps(state))
    cfg = configuration(env, state)
    # Validate before contacting either platform or writing secrets remotely.
    sys.path.insert(0, str(ROOT / 'library'))
    from demo_contract import validate_config
    validate_config(cfg)
    with aap_login(cfg, env, check=args.check):
        return execute(args, env, cfg, folder, state)


def check_execution_environment(cfg, env):
    """Fail before TFE writes if the runtime has neither registration nor an image."""
    from urllib.parse import quote
    aap = cfg['aap']
    auth = {'token': env['CONTROLLER_OAUTH_TOKEN']} if env.get('CONTROLLER_OAUTH_TOKEN') else {
        'basic': (env['CONTROLLER_USERNAME'], env['CONTROLLER_PASSWORD'])}
    result = api(aap['host'], aap['api_prefix'] + 'v2/execution_environments/?name=' +
                 quote(aap['execution_environment']), **auth)
    count = result['count']
    if count > 1:
        raise ValueError('Multiple execution environments match the configured name; select a unique AAP_EXECUTION_ENVIRONMENT')
    image = aap.get('execution_environment_image')
    if count == 0 and not image:
        raise ValueError("AAP execution environment '" + aap['execution_environment'] + "' is missing. "
                         "The maintainer must publish execution-environment.yml (see the Publish execution environment GitHub workflow), "
                         "then set AAP_EXECUTION_ENVIRONMENT_IMAGE to the published image. The launcher will register it automatically. "
                         "No Terraform workspace changes have been made by this invocation.")
    if count == 1 and image and result['results'][0]['image'] != image:
        raise ValueError('Existing execution environment uses another image. Choose a new name or remove the image override; existing shared EEs are not overwritten.')


def execute(args, env, cfg, folder, state):
    aap = cfg['aap']; prefix = aap['api_prefix'] + 'v2/'
    if env.get('CONTROLLER_OAUTH_TOKEN'):
        api(aap['host'], prefix + 'me/', env['CONTROLLER_OAUTH_TOKEN'])
    if not args.teardown:
        check_execution_environment(cfg, env)
    api(cfg['tfe']['address'], '/api/v2/organizations/' + cfg['tfe']['organisation'], env['TFE_TOKEN'])
    name = cfg['prefix'] + '-ec2-service'
    config_path = folder / 'config.json'
    config_path.write_text(json.dumps({'demo': cfg}, indent=2))
    print('Credentials and configuration checked. EC2 mode: ' + env.get('EC2_MODE', 'aws'), flush=True)
    if args.check:
        print('Read-only checks complete. Provisioning permissions and remote execution still need a live run.')
        return 0
    subprocess.run([str(ROOT / 'scripts/demo.sh'), 'bootstrap', 'local-demo', str(config_path)], env=env, check=True)
    if args.teardown:
        env['DEMO_DESTROY_OWNER'] = state['owner_id']
        subprocess.run([str(ROOT / 'scripts/demo.sh'), 'teardown', 'local-demo', str(config_path)], env=env, check=True)
        print('Owned demo teardown completed.')
        return 0
    from urllib.parse import quote
    templates = api(aap['host'], prefix + 'workflow_job_templates/?name=' + quote(name), env['CONTROLLER_OAUTH_TOKEN'])['results']
    if len(templates) != 1:
        raise ValueError('Expected exactly one owned workflow after bootstrap')
    template = templates[0]
    job = api(aap['host'], prefix + f"workflow_job_templates/{template['id']}/launch/", env['CONTROLLER_OAUTH_TOKEN'],
              {'extra_vars': {'ec2_request_id': cfg['ec2']['request_id'], 'ec2_fault': args.fault}})
    job_id = job.get('workflow_job', job.get('id'))
    print(f'AAP workflow job {job_id} launched. Review the Terraform plan and approve it in AAP.', flush=True)
    print('AAP: ' + aap['host'], flush=True)
    deadline = time.monotonic() + 3600
    while time.monotonic() < deadline:
        job = api(aap['host'], prefix + f'workflow_jobs/{job_id}/', env['CONTROLLER_OAUTH_TOKEN'])
        if job['status'] in ('successful', 'failed', 'error', 'canceled'):
            (folder / 'last-job.json').write_text(json.dumps({'id': job_id, 'status': job['status'], 'fault': args.fault}))
            print('Workflow finished: ' + job['status'] + '. Inspect ec2_evidence in AAP for cleanup outcome.')
            return 0 if job['status'] == 'successful' else 1
        time.sleep(10)
    raise ValueError('Stopped waiting after one hour. The remote job may still be running; inspect AAP before retrying.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--env-file', default=str(ROOT / '.env'))
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument('--check', action='store_true')
    actions.add_argument('--teardown', action='store_true', help='Destroy only this owned demo and remove its platform objects')
    parser.add_argument('--fault', choices=['none', 'cmdb_timeout', 'cleanup_failure'], default='none')
    args = parser.parse_args()
    os.umask(0o077)
    try:
        return run(args, dict(os.environ))
    except (ValueError, KeyError, OSError, subprocess.CalledProcessError) as exc:
        if isinstance(exc, subprocess.CalledProcessError):
            print('Demo bootstrap failed; workflow was not launched.', file=sys.stderr)
        elif isinstance(exc, ValueError):
            print(str(exc), file=sys.stderr)
        else:
            print('Demo setup failed: missing dependency, file or API field. Check the configuration.', file=sys.stderr)
        return 2

if __name__ == '__main__':
    sys.exit(main())
