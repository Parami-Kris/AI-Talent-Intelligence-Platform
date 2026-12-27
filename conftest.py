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


@pytest.fixture(autouse=True)
def _disable_job_caches(monkeypatch):
    # The job search / match-score caches talk to MySQL. Locally a real MySQL
    # is often running, so without this tests would read stale rows from (and
    # write junk into) the dev database. Tests that exercise caching patch
    # these back in themselves.
    import backend.app.job_cache_repository as cache_repo
    import backend.app.services.job_search_service as search_service

    for module in (cache_repo, search_service):
        monkeypatch.setattr(module, "get_cached_searches", lambda keys: {}, raising=False)
        monkeypatch.setattr(module, "save_searches", lambda entries: None, raising=False)
    monkeypatch.setattr(cache_repo, "get_cached_scores", lambda user_id, digest, keys: {})
    monkeypatch.setattr(cache_repo, "save_scores", lambda user_id, digest, scores: None)
