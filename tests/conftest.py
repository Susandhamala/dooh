import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from adsrent.controls import ALL  # noqa: E402
from lab.world import World  # noqa: E402


@pytest.fixture
def world():
    with World(ALL) as made:
        yield made
