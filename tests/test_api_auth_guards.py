"""Auth gating, guest login, rate limiting, and job-match quota accounting.

Unlike test_api.py, nothing here overrides get_current_claims - requests go
through real JWT decoding, with only the DB lookups faked.
"""

import pytest
from fastapi.testclient import TestClient

import backend.app.auth.dependencies as dependencies_module
import backend.app.main as main_module
from backend.app.auth.security import create_access_token, decode_access_token
from backend.app.main import app

client = TestClient(app)

_users: dict[int, dict] = {}


@pytest.fixture(autouse=True)
def _fake_users(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "test-secret")
    _users.clear()
    dependencies_module._role_cache.clear()

    def fake_create_user(email, password_hash, role, display_name=None):
        user_id = len(_users) + 100
        _users[user_id] = {
            "id": user_id,
            "email": email,
            "password_hash": password_hash,
            "role": role,
            "display_name": display_name,
        }
        return user_id

    def fake_get_user_by_email(email):
        return next((u for u in _users.values() if u["email"] == email), None)

    def fake_upgrade_guest_user(user_id, email, password_hash, display_name=None, guest_email_domain="guest.invalid"):
        # Mirrors the real UPDATE's WHERE clause: only a still-guest row matches.
        user = _users.get(user_id)
        if user is None or not user["email"].endswith(f"@{guest_email_domain}"):
            return False
        user.update(email=email, password_hash=password_hash, display_name=display_name)
        return True

    monkeypatch.setattr(main_module, "create_user", fake_create_user)
    monkeypatch.setattr(main_module, "get_user_by_email", fake_get_user_by_email)
    monkeypatch.setattr(main_module, "upgrade_guest_user", fake_upgrade_guest_user)
    monkeypatch.setattr(dependencies_module, "get_user_by_id", lambda uid: _users.get(uid))
    yield
    dependencies_module._role_cache.clear()


def _headers_for(role: str, *, is_guest: bool = False) -> dict:
    user_id = len(_users) + 1
    _users[user_id] = {"id": user_id, "email": f"u{user_id}@example.com", "role": role, "display_name": None}
    return {"Authorization": f"Bearer {create_access_token(user_id, role, is_guest=is_guest)}"}


_JD = {"job_title": "Dev", "required_skills": [], "preferred_skills": [], "experience_required": "", "education_required": ""}
_CANDIDATE = {"name": "A", "normalized_skills": [], "experience": []}
_UPLOAD = {"jd_file": ("jd.txt", b"jd", "text/plain"), "resume_files": ("r.txt", b"r", "text/plain")}


@pytest.mark.parametrize(
    "method,path,kwargs",
    [
        ("post", "/rank-candidates", {"json": {"jd": _JD, "candidates": [_CANDIDATE]}}),
        ("post", "/rerank-shortlist", {"json": {"jd": _JD, "batch_rankings": {}, "candidates": []}}),
        ("post", "/save-rankings", {"json": {"rankings": {"results": []}}}),
        ("post", "/analyze-profile-gap", {"json": {"jd": _JD, "candidate": _CANDIDATE}}),
        ("post", "/tailor-resume", {"json": {"jd": _JD, "candidate": _CANDIDATE}}),
        ("post", "/upload/rank-candidates", {"files": _UPLOAD}),
        ("post", "/upload/parse", {"files": _UPLOAD}),
        ("post", "/upload/parse/start", {"files": _UPLOAD}),
        ("post", "/upload/parse-jd", {"files": {"jd_file": ("jd.txt", b"jd", "text/plain")}}),
        ("post", "/upload/parse-resume", {"files": {"resume_file": ("r.txt", b"r", "text/plain")}}),
        ("get", "/upload/parse/status/some-job", {}),
    ],
)
def test_llm_and_upload_routes_require_login(method, path, kwargs):
    response = getattr(client, method)(path, **kwargs)
    assert response.status_code == 401


@pytest.mark.parametrize(
    "method,path,kwargs",
    [
        ("post", "/rank-candidates", {"json": {"jd": _JD, "candidates": [_CANDIDATE]}}),
        ("post", "/save-rankings", {"json": {"rankings": {"results": []}}}),
        ("post", "/upload/rank-candidates", {"files": _UPLOAD}),
        ("post", "/upload/parse/start", {"files": _UPLOAD}),
    ],
)
def test_recruiter_only_routes_reject_job_seekers(method, path, kwargs):
    response = getattr(client, method)(path, headers=_headers_for("job_seeker"), **kwargs)
    assert response.status_code == 403


def test_save_rankings_records_the_calling_recruiter_as_owner(monkeypatch):
    import backend.app.services.persistence_service as persistence_service

    captured = {}

    def fake_save(rankings, run_name, source_file="api_payload", owner_id=None):
        captured["owner_id"] = owner_id
        return {"run_id": 1, "saved_rankings": 0}

    monkeypatch.setattr(persistence_service, "save_rankings_payload", fake_save)
    headers = _headers_for("recruiter")
    recruiter_id = int(decode_access_token(headers["Authorization"].split()[1])["sub"])

    response = client.post("/save-rankings", headers=headers, json={"rankings": {"results": []}})

    assert response.status_code == 200
    assert captured["owner_id"] == recruiter_id


def test_job_seeker_can_parse_one_resume_but_not_a_batch(monkeypatch):
    monkeypatch.setattr(main_module, "parse_jd_upload", lambda content, filename: _JD)
    monkeypatch.setattr(main_module, "parse_resumes_batch", lambda files: {"candidates": [_CANDIDATE], "failures": []})
    headers = _headers_for("job_seeker")

    single = client.post("/upload/parse", headers=headers, files=_UPLOAD)
    batch = client.post(
        "/upload/parse",
        headers=headers,
        files=[
            ("jd_file", ("jd.txt", b"jd", "text/plain")),
            ("resume_files", ("a.txt", b"a", "text/plain")),
            ("resume_files", ("b.txt", b"b", "text/plain")),
        ],
    )

    assert single.status_code == 200
    assert batch.status_code == 422


def test_upload_parse_status_is_scoped_to_the_recruiter_who_started_it(monkeypatch):
    monkeypatch.setattr(main_module, "parse_jd_upload", lambda content, filename: _JD)
    monkeypatch.setattr(
        main_module,
        "parse_resumes_batch",
        lambda files, on_progress=None: {"candidates": [_CANDIDATE], "failures": []},
    )
    owner = _headers_for("recruiter")
    other = _headers_for("recruiter")

    job_id = client.post("/upload/parse/start", headers=owner, files=_UPLOAD).json()["job_id"]

    assert client.get(f"/upload/parse/status/{job_id}", headers=owner).status_code == 200
    assert client.get(f"/upload/parse/status/{job_id}", headers=other).status_code == 404


def test_guest_login_creates_a_short_lived_guest_session():
    response = client.post("/auth/guest", json={"role": "job_seeker"})

    assert response.status_code == 200
    body = response.json()
    assert body["user"]["is_guest"] is True
    assert body["user"]["role"] == "job_seeker"
    assert body["user"]["email"].endswith("@guest.invalid")

    claims = decode_access_token(body["access_token"])
    assert claims["guest"] is True
    # 24h guest TTL, not the 7-day normal one.
    from datetime import datetime, timezone

    remaining = claims["exp"] - datetime.now(timezone.utc).timestamp()
    assert 23 * 3600 < remaining <= 24 * 3600

    me = client.get("/auth/me", headers={"Authorization": f"Bearer {body['access_token']}"})
    assert me.status_code == 200
    assert me.json()["is_guest"] is True


def test_guest_session_can_use_job_seeker_routes(monkeypatch):
    token = client.post("/auth/guest", json={"role": "job_seeker"}).json()["access_token"]

    response = client.post(
        "/analyze-profile-gap",
        headers={"Authorization": f"Bearer {token}"},
        json={"jd": _JD, "candidate": _CANDIDATE},
    )

    assert response.status_code == 200


def test_guest_accounts_cannot_be_logged_into_with_a_password():
    email = client.post("/auth/guest", json={"role": "recruiter"}).json()["user"]["email"]

    response = client.post("/auth/login", json={"email": email, "password": "anything"})

    assert response.status_code in (401, 422)


def test_guest_login_is_rate_limited_per_ip():
    statuses = [client.post("/auth/guest", json={"role": "recruiter"}).status_code for _ in range(11)]

    assert statuses[:10] == [200] * 10
    assert statuses[10] == 429


def test_login_is_rate_limited_per_email_even_across_ips():
    statuses = [
        client.post(
            "/auth/login",
            json={"email": "victim@example.com", "password": "wrong"},
            headers={"X-Forwarded-For": f"10.0.0.{i}"},
        ).status_code
        for i in range(11)
    ]

    assert statuses[:10] == [401] * 10
    assert statuses[10] == 429


def test_guests_get_a_smaller_hourly_llm_budget(monkeypatch):
    monkeypatch.setattr(main_module, "GUEST_LLM_HOURLY_LIMIT", 2)
    monkeypatch.setattr(main_module, "parse_jd_upload", lambda content, filename: _JD)
    headers = _headers_for("job_seeker", is_guest=True)
    files = {"jd_file": ("jd.txt", b"jd", "text/plain")}

    statuses = [client.post("/upload/parse-jd", headers=headers, files=files).status_code for _ in range(3)]

    assert statuses == [200, 200, 429]


def test_job_matches_charge_quota_for_every_job_scored_not_just_top_n(monkeypatch):
    import backend.app.job_match_usage_repository as usage_repo
    import backend.app.job_seeker_profile_repository as profile_repo
    import backend.app.services.job_matching_service as matching

    charged = []
    scored_batches = []
    monkeypatch.setattr(profile_repo, "get_resume", lambda user_id: {"parsed_resume": _CANDIDATE})
    monkeypatch.setattr(usage_repo, "get_today_usage", lambda user_id: 0)
    monkeypatch.setattr(usage_repo, "increment_usage", lambda user_id, n: charged.append(n))
    monkeypatch.setattr(
        main_module,
        "search_jobs_service",
        lambda **kwargs: {"results": [{"id": f"job-{i}", "source": "serpapi", "title": f"Job {i}"} for i in range(40)]},
    )

    def fake_score(candidate, jobs):
        scored_batches.append(len(jobs))
        return [{**job, "match_percentage": 50, "match_reason": "ok"} for job in jobs]

    monkeypatch.setattr(matching, "score_jobs_for_resume", fake_score)

    response = client.get("/job-seeker/matches", params={"query": "dev", "top_n": 1}, headers=_headers_for("job_seeker"))

    assert response.status_code == 200
    assert len(response.json()["results"]) == 1
    assert scored_batches == [matching.JOB_MATCH_BATCH_CAP]
    assert charged == [matching.JOB_MATCH_BATCH_CAP]
    assert response.json()["quota_remaining_today"] == matching.JOB_MATCH_DAILY_LIMIT - matching.JOB_MATCH_BATCH_CAP


def test_job_matches_never_score_more_than_the_remaining_quota(monkeypatch):
    import backend.app.job_match_usage_repository as usage_repo
    import backend.app.job_seeker_profile_repository as profile_repo
    import backend.app.services.job_matching_service as matching

    scored_batches = []
    monkeypatch.setattr(profile_repo, "get_resume", lambda user_id: {"parsed_resume": _CANDIDATE})
    # Guest limit is 25/day; 20 already used leaves 5.
    monkeypatch.setattr(usage_repo, "get_today_usage", lambda user_id: matching.GUEST_JOB_MATCH_DAILY_LIMIT - 5)
    monkeypatch.setattr(usage_repo, "increment_usage", lambda user_id, n: None)
    monkeypatch.setattr(
        main_module,
        "search_jobs_service",
        lambda **kwargs: {"results": [{"id": f"job-{i}", "source": "serpapi", "title": f"Job {i}"} for i in range(40)]},
    )

    def fake_score(candidate, jobs):
        scored_batches.append(len(jobs))
        return [{**job, "match_percentage": 50, "match_reason": "ok"} for job in jobs]

    monkeypatch.setattr(matching, "score_jobs_for_resume", fake_score)

    response = client.get(
        "/job-seeker/matches",
        params={"query": "dev"},
        headers=_headers_for("job_seeker", is_guest=True),
    )

    assert response.status_code == 200
    assert scored_batches == [5]
    assert response.json()["quota_remaining_today"] == 0


def _guest_session(role="job_seeker"):
    body = client.post("/auth/guest", json={"role": role}).json()
    return body["user"], {"Authorization": f"Bearer {body['access_token']}"}


def test_upgrading_a_guest_keeps_the_same_account_and_issues_a_normal_token():
    guest, headers = _guest_session("job_seeker")

    response = client.post(
        "/auth/upgrade-guest",
        headers=headers,
        json={"email": "new@example.com", "password": "password123", "display_name": "Sam"},
    )

    assert response.status_code == 200
    body = response.json()
    # Same users.id - that's what keeps the guest's resume/history/shortlists.
    assert body["user"]["id"] == guest["id"]
    assert body["user"]["role"] == "job_seeker"
    assert body["user"]["is_guest"] is False
    assert "guest" not in decode_access_token(body["access_token"])

    login = client.post("/auth/login", json={"email": "new@example.com", "password": "password123"})
    assert login.status_code == 200
    assert login.json()["user"]["id"] == guest["id"]


def test_only_guest_sessions_can_be_upgraded():
    response = client.post(
        "/auth/upgrade-guest",
        headers=_headers_for("job_seeker"),
        json={"email": "new@example.com", "password": "password123"},
    )
    assert response.status_code == 403


def test_upgrade_rejects_an_email_that_already_has_an_account():
    _headers_for("recruiter")  # creates u1@example.com
    _, headers = _guest_session()

    response = client.post(
        "/auth/upgrade-guest",
        headers=headers,
        json={"email": "u1@example.com", "password": "password123"},
    )
    assert response.status_code == 409


def test_a_stale_guest_token_cannot_upgrade_the_same_account_twice():
    _, headers = _guest_session()
    first = client.post("/auth/upgrade-guest", headers=headers, json={"email": "a@example.com", "password": "password123"})

    second = client.post("/auth/upgrade-guest", headers=headers, json={"email": "b@example.com", "password": "password123"})

    assert first.status_code == 200
    assert second.status_code == 409


def test_resume_export_requires_login():
    response = client.post("/tailor-resume/export", json={"resume": {"name": "A"}, "format": "pdf"})
    assert response.status_code == 401


def test_resume_export_returns_a_downloadable_file():
    headers = _headers_for("job_seeker")
    resume = {"name": "Sam Lee", "summary": "Engineer.", "skills": ["Python"]}

    docx = client.post("/tailor-resume/export", headers=headers, json={"resume": resume, "format": "docx"})
    pdf = client.post("/tailor-resume/export", headers=headers, json={"resume": resume, "format": "pdf"})

    assert docx.status_code == 200
    assert docx.headers["content-type"].startswith("application/vnd.openxmlformats")
    assert docx.headers["content-disposition"] == 'attachment; filename="Sam-Lee-tailored-resume.docx"'
    assert docx.content[:2] == b"PK"
    assert pdf.status_code == 200
    assert pdf.headers["content-type"] == "application/pdf"
    assert pdf.content.startswith(b"%PDF")
