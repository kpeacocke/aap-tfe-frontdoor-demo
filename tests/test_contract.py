from typing import Any
import pytest
from demo_contract import service_contract


@pytest.fixture
def request_service() -> dict[str, Any]:
    return {
        'name': 'checkout-test',
        'environment': 'test',
        'vlan_id': 120,
        'subnet_cidr': '10.42.120.0/24',
        'change_reference': 'CHG-DEMO-001',
    }


@pytest.mark.parametrize(
    'key,value',
    [
        ('vlan_id', 0),
        ('vlan_id', 4095),
        ('vlan_id', True),
        ('vlan_id', 12.5),
        ('subnet_cidr', '10.0.0.1/24'),
        ('subnet_cidr', '10.0.0.0/30'),
        ('subnet_cidr', '::/64'),
        ('name', '../escape'),
        ('environment', 'production'),
        ('change_reference', 'bad\ncommand'),
    ],
)
def test_bad_request_rejected(
    request_service: dict[str, Any], key: str, value: object
) -> None:
    request_service[key] = value
    with pytest.raises(ValueError):
        service_contract(request_service)


def test_output_drift_rejected(request_service: dict[str, Any]) -> None:
    result = service_contract(request_service)
    result['expected_output']['gateway'] = '192.168.1.1'
    with pytest.raises(ValueError):
        service_contract(request_service, result['expected_output'])


def test_device_drift_rejected(request_service: dict[str, Any]) -> None:
    result = service_contract(request_service)
    network: dict[str, Any] = {
        'mode': 'simulated',
        'vlan_id': 120,
        'name': 'checkout-test',
        'cidr': '10.42.120.0/24',
        'gateway': '10.42.120.1',
        'configuration': result['device_config'] + 'shutdown\n',
    }
    with pytest.raises(ValueError):
        service_contract(request_service, result['expected_output'], network)


def test_contract_expected_values(request_service: dict[str, Any]) -> None:
    result = service_contract(request_service)
    assert result['expected_output']['service_ip'] == '10.42.120.10'
    assert 'ip address 10.42.120.1 255.255.255.0' in result['device_config']
