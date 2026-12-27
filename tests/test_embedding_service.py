"""Job pre-ranking logic, with a fake encoder - the real model is never loaded.

embedding_service is switched off (not called by any route; see its module
docstring), but kept tested so it still works if it's ever wired back in.
The real model's ranking quality is measured separately, opt-in, in
benchmarks/run_embedding_eval.py.
"""

import backend.app.services.embedding_service as embedding_service

_CANDIDATE = {"normalized_skills": ["Python"], "experience": [{"job_title": "Dev", "description": "Python APIs"}]}


def _keyword_encoder(keyword_axes):
    """Fake embeddings: one axis per keyword, so a text's vector says which
    keywords it contains. Similarity = shared keywords."""

    def encode(texts):
        vectors = []
        for text in texts:
            vector = [1.0 if keyword in text.lower() else 0.0 for keyword in keyword_axes]
            norm = sum(v * v for v in vector) ** 0.5 or 1.0
            vectors.append([v / norm for v in vector])
        return vectors

    return encode


def test_jobs_are_ordered_by_similarity_to_the_resume(monkeypatch):
    monkeypatch.setattr(embedding_service, "encode", _keyword_encoder(["python", "apis", "nursing"]))
    jobs = [
        {"id": "nurse", "title": "Nurse", "description": "nursing care"},
        {"id": "py", "title": "Engineer", "description": "python apis"},
        {"id": "half", "title": "Scripting", "description": "python only"},
    ]

    ranked = embedding_service.rank_jobs_for_resume(_CANDIDATE, jobs)

    assert [job["id"] for job in ranked] == ["py", "half", "nurse"]


def test_a_job_is_scored_by_its_best_chunk_so_late_requirements_count(monkeypatch):
    # Requirements buried after ~300 words of company blurb - a first-N-words
    # (or first-600-chars) approach would never see them.
    monkeypatch.setattr(embedding_service, "encode", _keyword_encoder(["python", "apis", "blurb"]))
    blurb = " ".join(["blurb"] * 300)
    jobs = [
        {"id": "late", "title": "Engineer", "description": f"{blurb} requirements: python apis"},
        {"id": "unrelated", "title": "Engineer", "description": "blurb blurb"},
    ]

    ranked = embedding_service.rank_jobs_for_resume(_CANDIDATE, jobs)

    assert ranked[0]["id"] == "late"


def test_long_descriptions_are_split_into_capped_chunks():
    job = {"title": "T", "company": "C", "description": " ".join(["w"] * 2000)}

    chunks = embedding_service._job_chunks(job)

    assert len(chunks) == embedding_service._MAX_CHUNKS_PER_JOB
    assert all(chunk.startswith("T - C\n") for chunk in chunks)


def test_no_resume_text_keeps_the_original_order(monkeypatch):
    monkeypatch.setattr(embedding_service, "encode", lambda texts: (_ for _ in ()).throw(AssertionError("no encode")))
    jobs = [{"id": "a"}, {"id": "b"}]

    assert embedding_service.rank_jobs_for_resume({}, jobs) == jobs

