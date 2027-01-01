"""Every control must matter: its attack works without it, and fails with it."""

import pytest

from controls import ALL, CONTROLS
from lab.attacks import ATTACKS
from lab.world import World


def test_every_control_has_an_attack():
    assert {attack[0] for attack in ATTACKS} == set(CONTROLS)


@pytest.mark.parametrize("control,name,stride,owasp,launch", ATTACKS, ids=[attack[1] for attack in ATTACKS])
def test_attack(control, name, stride, owasp, launch):
    with World(ALL - {control}) as weak:
        worked, seen = launch(weak)
        assert worked, seen
    with World(ALL) as strong:
        worked, seen = launch(strong)
        assert not worked, seen
