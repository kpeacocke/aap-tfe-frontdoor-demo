#!/usr/bin/python
"""Validate the no-cloud contract without network or third-party packages."""
from ipaddress import ip_network, ip_address
import re
from uuid import UUID
from urllib.parse import urlsplit
from typing import Any, Mapping, TypedDict


class ServiceResult(TypedDict):
    service: Mapping[str, Any]
    expected_output: dict[str, Any]
    device_config: str
    checks: list[str]


def require(value: object, message: str) -> None:
    if not value:
        raise ValueError(message)


def service_contract(
    service: Mapping[str, Any],
    output: Mapping[str, Any] | None = None,
    network: Mapping[str, Any] | None = None,
) -> ServiceResult:
    required = {
        'name',
        'environment',
        'vlan_id',
        'subnet_cidr',
        'change_reference',
    }
    require(
        set(service) == required,
        'Service must contain exactly the documented five fields',
    )
    require(
        bool(re.fullmatch(r'[a-z][a-z0-9-]{2,39}', str(service['name']))),
        'Invalid service name',
    )
    require(
        service['environment'] in ['test', 'dc1', 'dc2'], 'Invalid environment'
    )
    vlan = service['vlan_id']
    require(
        type(vlan) is int and 1 <= vlan <= 4094,
        'VLAN must be an integer from 1 to 4094',
    )
    subnet = ip_network(service['subnet_cidr'], strict=True)
    require(
        subnet.version == 4 and subnet.prefixlen <= 28,
        'Use a canonical IPv4 network /28 or larger',
    )
    require(
        bool(
            re.fullmatch(
                r'[A-Za-z0-9][A-Za-z0-9 ._/-]{2,79}',
                service['change_reference'],
            )
        ),
        'Invalid change reference',
    )
    expected: dict[str, Any] = {
        'network_name': service['name'],
        'environment': service['environment'],
        'vlan_id': vlan,
        'subnet_cidr': str(subnet),
        'gateway': str(subnet[1]),
        'service_ip': str(subnet[10]),
        'change_reference': service['change_reference'],
        'simulated': True,
    }
    config = '\n'.join(
        [
            f"vlan {vlan}",
            f" name {service['name']}",
            f"interface vlan {vlan}",
            f" ip address {subnet[1]} {subnet.netmask}",
            '',
        ]
    )
    checks = ['input_contract']
    if output is not None:
        require(
            output == expected,
            'Terraform output does not match the validated request',
        )
        checks += [
            'terraform_contract',
            'gateway_in_subnet',
            'service_ip_in_subnet',
        ]
        require(
            ip_address(output['gateway']) in subnet, 'Gateway outside subnet'
        )
    if network is not None:
        require(
            output is not None, 'Network validation requires Terraform output'
        )
        require(
            network
            == {
                'mode': 'simulated',
                'vlan_id': vlan,
                'name': service['name'],
                'cidr': str(subnet),
                'gateway': str(subnet[1]),
                'configuration': config,
            },
            'Simulated device configuration drift detected',
        )
        checks += ['simulated_device_configuration']
    return ServiceResult(
        service=service,
        expected_output=expected,
        device_config=config,
        checks=checks,
    )


def _validate_aws(aws: Mapping[str, Any]) -> None:
    for key, pattern in [
        ('region', r'[a-z]{2}-[a-z]+-\d'),
        ('account_id', r'\d{12}'),
        ('ami_id', r'ami-[a-f0-9]+'),
        ('instance_type', r'[a-z0-9]+\.[a-z0-9]+'),
    ]:
        require(
            bool(re.fullmatch(pattern, aws.get(key, ''))),
            'Invalid AWS ' + key,
        )
    region: str = aws['region']
    require(
        bool(
            re.fullmatch(
                re.escape(region) + r'[a-z]',
                aws.get('availability_zone', ''),
            )
        ),
        'Select a standard AWS availability_zone in the configured region',
    )
    require(
        aws.get('create_network', 'false') in ['true', 'false'],
        'Invalid AWS create_network',
    )
    for key, pattern in [
        ('subnet_id', r'subnet-[a-f0-9]+'),
        ('security_group_id', r'sg-[a-f0-9]+'),
    ]:
        if aws.get('create_network') == 'true':
            require(
                not aws.get(key),
                'Managed network cannot also use existing ' + key,
            )
        else:
            require(
                bool(re.fullmatch(pattern, aws.get(key, ''))),
                'Invalid AWS ' + key,
            )


def validate_config(
    config: Mapping[str, Any],
) -> ServiceResult | dict[str, Any]:
    require(
        config.get('provider') in ['no-cloud', 'aws'], 'Unsupported provider'
    )
    require(
        config.get('provider') != 'aws' or config.get('scenario') == 'ec2',
        'AWS requires EC2 scenario',
    )
    if config.get('provider') == 'aws':
        _validate_aws(config.get('aws', {}))

    require(
        bool(re.fullmatch(r'[a-z][a-z0-9-]{5,23}', config['prefix'])),
        'Use a dedicated 6–24 character prefix',
    )
    require(
        str(UUID(config['owner_id'])) == config['owner_id'],
        'owner_id must be a canonical UUID',
    )
    for key in ['aap', 'tfe']:
        address: str = config[key]['host' if key == 'aap' else 'address']
        url = urlsplit(address)
        require(
            url.scheme == 'https'
            and url.hostname
            and not url.username
            and not url.password
            and url.path in ['', '/']
            and not url.query
            and not url.fragment,
            'Platform address must be an HTTPS origin '
            'without embedded credentials',
        )
        require(
            not address.endswith('/'),
            'Remove trailing slash from platform origin',
        )
        require(
            type(
                config[key]['validate_certs' if key == 'aap' else 'verify_tls']
            )
            is bool,
            'TLS verification must be a YAML boolean',
        )
    require(
        config['aap']['api_prefix'] in ['/api/', '/api/controller/'],
        'Unsupported controller API prefix',
    )
    require(
        bool(re.fullmatch(r'[0-9a-f]{40}', config['aap']['scm_revision'])),
        'Pin SCM to a full commit SHA',
    )
    require(
        config['aap']['scm_url'].startswith(('https://', 'ssh://', 'git@')),
        'Use an accessible Git repository URL',
    )
    require(
        'YOUR-ORG' not in config['aap']['scm_url'], 'Replace SCM URL example'
    )
    require(
        bool(config['aap']['execution_environment']),
        'Specify an existing execution environment',
    )
    require(
        bool(re.fullmatch(r'[A-Za-z0-9_-]+', config['tfe']['organisation']))
        and not config['tfe']['organisation'].startswith('REPLACE'),
        'Specify an existing TFE organisation',
    )
    require(
        bool(re.fullmatch(r'1\.\d+\.\d+', config['tfe']['terraform_version'])),
        'Pin a Terraform 1.x version',
    )
    require(
        30 <= config['tfe']['poll_timeout'] <= 3600,
        'Polling timeout must be 30–3600 seconds',
    )
    scenario = config.get('scenario', 'network')
    require(scenario in ['network', 'ec2'], 'scenario must be network or ec2')
    if scenario == 'ec2':
        ec2 = config.get('ec2', {})
        require(
            set(ec2)
            == {'request_id', 'hostname', 'owner', 'allow_destroy_on_failure'},
            'Configure the four documented ec2 fields',
        )
        for key, pattern in [
            ('request_id', r'REQ-[A-Za-z0-9-]{1,40}'),
            ('hostname', r'[a-z][a-z0-9-]{2,30}'),
            ('owner', r'[A-Za-z][A-Za-z0-9_-]{1,40}'),
        ]:
            require(
                isinstance(ec2[key], str)
                and bool(re.fullmatch(pattern, ec2[key])),
                'Invalid EC2 ' + key,
            )
        require(
            ec2['allow_destroy_on_failure'] is True,
            'Explicitly enable isolated demo compensation',
        )
        return {
            'service': {
                k: v for k, v in ec2.items() if k != 'allow_destroy_on_failure'
            }
        }
    return service_contract(config['service'])


def main() -> None:
    from ansible.module_utils import basic  # type: ignore[import-untyped]

    argument_spec: dict[str, Any] = {
        'config': {'type': 'dict'},
        'service': {'type': 'dict'},
        'output': {'type': 'dict'},
        'network': {'type': 'dict'},
    }
    module: Any = basic.AnsibleModule(
        argument_spec=argument_spec,
        supports_check_mode=True,
        required_one_of=[['config', 'service']],
        mutually_exclusive=[['config', 'service']],
    )
    try:
        if module.params['config'] is not None:
            result = validate_config(module.params['config'])
        else:
            result = service_contract(
                module.params['service'],
                module.params['output'],
                module.params['network'],
            )
        module.exit_json(changed=False, **result)
    except (ValueError, KeyError, TypeError) as exc:
        module.fail_json(msg=str(exc))


if __name__ == '__main__':
    main()
