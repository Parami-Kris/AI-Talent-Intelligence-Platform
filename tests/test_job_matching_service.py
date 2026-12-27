from backend.app.services import job_matching_service


def _jobs(count):
    return [{"source": "brightdata", "id": str(i), "title": f"Job {i}", "company": "Acme", "description": "desc"} for i in range(count)]


def test_score_jobs_for_resume_attaches_match_scores(monkeypatch):
    monkeypatch.setattr(
        job_matching_service,
        "chat_completion_json",
        lambda *a, **k: {"scores": [{"job_index": 0, "match_percentage": 88, "match_reason": "Strong fit."}]},
    )

    scored = job_matching_service.score_jobs_for_resume({"normalized_skills": ["Python"]}, _jobs(1))

    assert scored[0]["match_percentage"] == 88
    assert scored[0]["match_reason"] == "Strong fit."
    assert scored[0]["title"] == "Job 0"


def test_score_jobs_for_resume_caps_batch_size(monkeypatch):
    captured = {}

    def fake_chat_completion_json(prompt, **kwargs):
        captured["prompt"] = prompt
        return {"scores": []}

    monkeypatch.setattr(job_matching_service, "chat_completion_json", fake_chat_completion_json)

    scored = job_matching_service.score_jobs_for_resume({}, _jobs(50))

    assert len(scored) == job_matching_service.JOB_MATCH_BATCH_CAP
    assert "Job 24" in captured["prompt"]
    assert "Job 25" not in captured["prompt"]


def test_score_jobs_for_resume_marks_unscored_when_llm_unavailable(monkeypatch):
    monkeypatch.setattr(job_matching_service, "chat_completion_json", lambda *a, **k: None)

    scored = job_matching_service.score_jobs_for_resume({}, _jobs(2))

    assert all(job["match_percentage"] is None for job in scored)
    assert all(job["match_reason"] is None for job in scored)


def test_score_jobs_for_resume_returns_empty_list_for_no_jobs(monkeypatch):
    monkeypatch.setattr(job_matching_service, "chat_completion_json", lambda *a, **k: {"scores": []})

    assert job_matching_service.score_jobs_for_resume({}, []) == []


def test_score_jobs_for_resume_truncates_long_descriptions(monkeypatch):
    captured = {}

    def fake_chat_completion_json(prompt, **kwargs):
        captured["prompt"] = prompt
        return {"scores": []}

    monkeypatch.setattr(job_matching_service, "chat_completion_json", fake_chat_completion_json)

    long_description = "x" * 1000
    job_matching_service.score_jobs_for_resume({}, [{"source": "s", "id": "1", "title": "T", "description": long_description}])

    assert "x" * 1000 not in captured["prompt"]
    assert "x" * 600 in captured["prompt"]


_BLURB = "Acme is a fast-growing company on a mission to change how teams work together. " * 15


def test_job_excerpt_keeps_short_descriptions_whole():
    assert job_matching_service._job_excerpt("Python dev.\n\n  Remote.") == "Python dev.\nRemote."


def test_job_excerpt_skips_company_blurb_to_reach_requirements():
    text = _BLURB + "\n\nRequirements:\n- 3+ years of Python\n- PostgreSQL and Docker\n" + "Benefits: lots. " * 50

    excerpt = job_matching_service._job_excerpt(text)

    assert len(excerpt) <= job_matching_service._DESCRIPTION_CHAR_LIMIT + 3
    assert excerpt.startswith("Acme is a fast-growing")  # some intro kept for context
    assert "[...] Requirements:" in excerpt
    assert "3+ years of Python" in excerpt and "PostgreSQL and Docker" in excerpt


def test_job_excerpt_finds_inline_headings_but_not_mid_sentence_words():
    # No line breaks at all, and "requirements" appears mid-sentence first -
    # both seen in real postings.
    text = _BLURB + "You will translate non-functional requirements into designs." + _BLURB + "Great mindset.Requirements Bachelor's degree and 5 years of Java."

    excerpt = job_matching_service._job_excerpt(text)

    assert "[...] Requirements Bachelor's degree and 5 years of Java." in excerpt
    assert "non-functional" not in excerpt


def test_job_excerpt_prefers_explicit_heading_over_soft_phrase():
    text = _BLURB + "The ideal candidate is passionate about scale. " + _BLURB + "\nRequired Qualifications\nGo and Kubernetes."

    assert "[...] Required Qualifications\nGo and Kubernetes." in job_matching_service._job_excerpt(text)


def test_job_excerpt_uses_soft_heading_when_no_explicit_one():
    text = _BLURB + "\nAbout you:\nYou know TypeScript well." + " More company detail." * 40

    assert "[...] About you:\nYou know TypeScript well." in job_matching_service._job_excerpt(text)


def test_job_excerpt_falls_back_to_head_cut_without_headings():
    excerpt = job_matching_service._job_excerpt(_BLURB)

    assert excerpt == _BLURB.strip()[:600] + "..."
    assert "[...]" not in excerpt


def test_job_excerpt_plain_cut_when_requirements_start_early():
    text = "Backend role.\nRequirements: Python, SQL. " + "Details. " * 200

    excerpt = job_matching_service._job_excerpt(text)

    assert excerpt.startswith("Backend role.\nRequirements: Python, SQL.")
    assert "[...]" not in excerpt
