import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import pytest


@pytest.fixture(autouse=True)
def _reset_rate_limits():
    # Rate-limit counters are process-global; without this, tests that hit
    # the same route would start tripping 429s on each other.
    from backend.app import rate_limit

    rate_limit.reset()
    yield
    rate_limit.reset()
