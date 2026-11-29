"""Each test owns its capability, health and permission registry changes."""
from core.capabilities import registry,permissions,health
from core.capabilities.models import Capability


def test_01_registry_changes_are_local_to_this_test():
    registry.register(Capability(capability_id='fixture.isolation_marker',name='Fibonacci',description='Calculate Fibonacci numbers',category='fixture'))
    permissions.register_check('fixture.isolation_marker',lambda:False)
    health.register_check('fixture.isolation_marker',lambda:{'healthy':False})
    assert registry.get('fixture.isolation_marker') is not None


def test_02_previous_test_cannot_poison_capability_discovery():
    assert registry.get('fixture.isolation_marker') is None,'Capability definitions leaked across tests'
    assert 'fixture.isolation_marker' not in permissions._checks
    assert 'fixture.isolation_marker' not in health._checks
