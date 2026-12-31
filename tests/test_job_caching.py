"""Job search result cache and match-score cache behaviour (repository faked -
see the integration smoke run in the commit for the real-MySQL path)."""

from fastapi.testclient import TestClient

import backend.app.auth.dependencies as dependencies_module
import backend.app.job_cache_repository as cache_repo
import backend.app.main as main_module
from backend.app.auth.security import create_access_token
from backend.app.services import job_search_service


def _job(source, job_id, title=None):
    # Distinct title per id by default - search_jobs also dedupes the same
    # listing seen via different boards by title + company.
    return {"source": source, "id": job_id, "title": title or f"Job {job_id}"}


class _FakeSearchCache:
    def __init__(self, preloaded=None):
        self.store = dict(preloaded or {})
        self.saved = []

    def get(self, keys):
        return {key: self.store[key] for key in keys if key in self.store}

    def save(self, entries):
        self.saved.append(entries)
        self.store.update(entries)


def _use_search_cache(monkeypatch, cache):
    monkeypatch.setattr(job_search_service, "get_cached_searches", cache.get)
    monkeypatch.setattr(job_search_service, "save_searches", cache.save)


def test_cached_terms_are_not_searched_again(monkeypatch):
    monkeypatch.setattr(job_search_service, "expand_query", lambda q: ["Data Scientist"])
    key = cache_repo.search_cache_key("ML Engineer", None, "us", 10, "serpapi")
    cache = _FakeSearchCache({key: [_job("serpapi", "cached-1")]})
    _use_search_cache(monkeypatch, cache)
    searched = []
    monkeypatch.setattr(
        job_search_service,
        "_search_one_term",
        lambda term, *a: searched.append(term) or [_job("serpapi", f"live-{term}")],
    )

    result = job_search_service.search_jobs("ML Engineer")

    assert searched == ["Data Scientist"]
    # User's own query's results still lead, even though they came from cache.
    assert [job["id"] for job in result["results"]] == ["cached-1", "live-Data Scientist"]
    saved_key = cache_repo.search_cache_key("Data Scientist", None, "us", 10, "serpapi")
    assert cache.saved == [{saved_key: [_job("serpapi", "live-Data Scientist")]}]


def test_empty_results_are_not_cached(monkeypatch):
    monkeypatch.setattr(job_search_service, "expand_query", lambda q: [])
    cache = _FakeSearchCache()
    _use_search_cache(monkeypatch, cache)
    monkeypatch.setattr(job_search_service, "_search_one_term", lambda *a: [])

    job_search_service.search_jobs("Rare Role")

    assert cache.saved == [{}]


def test_search_still_works_when_the_cache_db_is_down(monkeypatch):
    monkeypatch.setattr(job_search_service, "expand_query", lambda q: [])

    def boom(*a, **k):
        raise ConnectionError("db down")

    monkeypatch.setattr(job_search_service, "get_cached_searches", boom)
    monkeypatch.setattr(job_search_service, "save_searches", boom)
    monkeypatch.setattr(job_search_service, "_search_one_term", lambda *a: [_job("serpapi", "1")])

    result = job_search_service.search_jobs("Engineer")

    assert [job["id"] for job in result["results"]] == ["1"]


def test_cache_key_ignores_case_and_whitespace_but_not_country():
    a = cache_repo.search_cache_key(" ML Engineer ", "Dublin", "ie", 10, "serpapi")
    assert a == cache_repo.search_cache_key("ml engineer", "dublin", "IE", 10, "serpapi")
    assert a != cache_repo.search_cache_key("ml engineer", "dublin", "us", 10, "serpapi")


def test_resume_hash_changes_when_the_resume_changes():
    resume = {"name": "A", "normalized_skills": ["Python"]}
    assert cache_repo.resume_hash(resume) == cache_repo.resume_hash({"normalized_skills": ["Python"], "name": "A"})
    assert cache_repo.resume_hash(resume) != cache_repo.resume_hash({"name": "A", "normalized_skills": ["Go"]})


# --- /job-seeker/matches with the score cache -------------------------------

client = TestClient(main_module.app)
_POOL = [_job("brightdata", str(i), f"Job {i}") for i in range(4)]


def _matches_setup(monkeypatch, *, used_today=0, cached=None):
    import backend.app.job_match_usage_repository as usage_repo
    import backend.app.job_seeker_profile_repository as profile_repo
    import backend.app.services.job_matching_service as matching

    monkeypatch.setenv("JWT_SECRET", "test-secret")
    dependencies_module._role_cache.clear()
    monkeypatch.setattr(
        dependencies_module, "get_user_by_id", lambda uid: {"id": uid, "email": "s@example.com", "role": "job_seeker"}
    )
    monkeypatch.setattr(profile_repo, "get_resume", lambda uid: {"parsed_resume": {"name": "S"}})
    monkeypatch.setattr(usage_repo, "get_today_usage", lambda uid: used_today)
    state = {"charged": [], "scored": [], "saved": []}
    monkeypatch.setattr(usage_repo, "increment_usage", lambda uid, n: state["charged"].append(n))
    monkeypatch.setattr(main_module, "search_jobs_service", lambda **kw: {"results": list(_POOL)})

    def fake_score(candidate, jobs):
        state["scored"].append([job["id"] for job in jobs])
        # Job "3" fails to score - it must not be cached.
        return [
            {**job, "match_percentage": None if job["id"] == "3" else 70, "match_reason": "fresh"} for job in jobs
        ]

    monkeypatch.setattr(matching, "score_jobs_for_resume", fake_score)
    monkeypatch.setattr(cache_repo, "get_cached_scores", lambda uid, digest, keys: dict(cached or {}))
    monkeypatch.setattr(cache_repo, "save_scores", lambda uid, digest, scores: state["saved"].append(scores))
    headers = {"Authorization": f"Bearer {create_access_token(5, 'job_seeker')}"}
    return state, headers


def test_cached_scores_are_free_and_only_new_jobs_are_scored(monkeypatch):
    cached = {"brightdata:0": {"match_percentage": 95, "match_reason": "cached"}}
    state, headers = _matches_setup(monkeypatch, cached=cached)

    response = client.get("/job-seeker/matches", params={"query": "dev"}, headers=headers)

    assert response.status_code == 200
    assert state["scored"] == [["1", "2", "3"]]
    assert state["charged"] == [3]
    results = response.json()["results"]
    assert results[0]["id"] == "0" and results[0]["match_reason"] == "cached"
    # Only real scores are cached - job 3's failed (None) score isn't.
    assert set(state["saved"][0]) == {"brightdata:1", "brightdata:2"}


def test_fully_cached_matches_work_even_with_no_quota_left(monkeypatch):
    from backend.app.services.job_matching_service import JOB_MATCH_DAILY_LIMIT

    cached = {f"brightdata:{i}": {"match_percentage": 50 + i, "match_reason": "cached"} for i in range(4)}
    state, headers = _matches_setup(monkeypatch, used_today=JOB_MATCH_DAILY_LIMIT, cached=cached)

    response = client.get("/job-seeker/matches", params={"query": "dev"}, headers=headers)

    assert response.status_code == 200
    assert state["scored"] == [] and state["charged"] == []
    assert [job["id"] for job in response.json()["results"]] == ["3", "2", "1", "0"]


def test_no_quota_and_nothing_cached_is_still_a_429(monkeypatch):
    from backend.app.services.job_matching_service import JOB_MATCH_DAILY_LIMIT

    state, headers = _matches_setup(monkeypatch, used_today=JOB_MATCH_DAILY_LIMIT)

    response = client.get("/job-seeker/matches", params={"query": "dev"}, headers=headers)

    assert response.status_code == 429
    assert state["scored"] == []
