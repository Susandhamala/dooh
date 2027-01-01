"""Every control must matter: its attack works without it, and fails with it."""

import pytest

from adsrent.controls import ALL, CONTROLS
from lab.attacks import ATTACKS
from lab.world import World


def test_every_control_has_one_attack():
    assert sorted(attack[0] for attack in ATTACKS) == sorted(CONTROLS)


@pytest.mark.parametrize("control,name,stride,launch", ATTACKS, ids=[attack[0] for attack in ATTACKS])
def test_attack(control, name, stride, launch):
    with World(ALL - {control}) as weak:
        worked, seen = launch(weak)
        assert worked, seen
    with World(ALL) as strong:
        worked, seen = launch(strong)
        assert not worked, seen
