"""Local sentence-embedding pre-ranking for job matches - SWITCHED OFF.

Not imported by any route, and sentence-transformers is not in
requirements.txt (install it yourself to use this or the benchmark).

What it does: orders a job-search pool by semantic similarity to the
candidate's resume (each job scored by its best ~120-word chunk, so the full
description counts, not the 600-char excerpt the LLM sees), so the 25-job LLM
batch in /job-seeker/matches would go to the most relevant jobs rather than
the first 25 in search order.

Why it's off (measured in benchmarks/run_embedding_eval.py, written up in
benchmarks/README.md):
- Too slow for the free HF CPU: ~23s model load, then 6-8s per request for
  ~40 realistic job descriptions on a laptop (likely 15-20s on HF). int8
  quantisation saved ~2%; ONNX needed an incompatible transformers version.
- Unreliable on real postings: ranking was correct on short, focused
  descriptions but one case had 17 mis-ordered pairs once descriptions carried
  realistic boilerplate (benefits, company blurb).
- Small upside: it only chooses which 25 of ~40 already-relevant search
  results get scored; the LLM does the actual scoring.

Also deliberately NOT for skill-name matching (Postgres ~ PostgreSQL etc.):
bare skill-name embeddings don't separate synonyms from look-alikes
(bge-small: Java ~ JavaScript 0.83), and skill matching feeds hard
eligibility.

Everything here degrades gracefully: if the model can't load, callers get
EmbeddingUnavailable.
"""

import os
import threading
from typing import Any

# all-MiniLM-L6-v2: 22M params, 384-dim, ~50ms/text on CPU. Chosen over
# bge-small-en-v1.5 on a labeled resume-vs-jobs check (MiniLM ordered every
# good fit above every partial above every poor fit; bge-small didn't).
EMBEDDING_MODEL = os.environ.get("EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2")

# MiniLM reads at most 256 word-pieces per text, so long descriptions are
# split into ~120-word chunks and a job scores as its best chunk - otherwise
# everything past the first ~200 words (often the actual requirements) would
# be silently ignored.
_CHUNK_WORDS = 120
_MAX_CHUNKS_PER_JOB = 6

_model = None
_model_lock = threading.Lock()
_load_failed = False


class EmbeddingUnavailable(RuntimeError):
    pass


def _get_model():
    global _model, _load_failed
    if _model is not None:
        return _model
    if _load_failed:
        raise EmbeddingUnavailable("embedding model failed to load earlier")
    with _model_lock:
        if _model is None and not _load_failed:
            try:
                from sentence_transformers import SentenceTransformer

                _model = SentenceTransformer(EMBEDDING_MODEL, device="cpu")
            except Exception as exc:  # ImportError, download/network errors, corrupt cache...
                # Don't retry a multi-second failing load on every request.
                _load_failed = True
                raise EmbeddingUnavailable(str(exc)) from exc
    if _model is None:
        raise EmbeddingUnavailable("embedding model failed to load")
    return _model


def encode(texts: list[str]):
    """Unit-normalized embeddings (so a dot product is cosine similarity).
    Module-level so tests can replace it without loading a real model.
    """
    return _get_model().encode(texts, normalize_embeddings=True, batch_size=32, show_progress_bar=False)


def _resume_text(candidate: dict[str, Any]) -> str:
    parts = []
    skills = candidate.get("normalized_skills") or candidate.get("raw_skills") or []
    if skills:
        parts.append("Skills: " + ", ".join(map(str, skills)))
    for job in candidate.get("experience") or []:
        if isinstance(job, dict):
            parts.append(" ".join(str(job.get(k) or "") for k in ("job_title", "company", "description")).strip())
    for project in candidate.get("projects") or []:
        if isinstance(project, dict):
            technologies = ", ".join(map(str, project.get("technologies") or []))
            parts.append(" ".join(filter(None, [str(project.get("name") or ""), str(project.get("description") or ""), technologies])))
    return "\n".join(part for part in parts if part)


def _job_chunks(job: dict[str, Any]) -> list[str]:
    # Title/company prefixed onto every chunk so a chunk of bare requirements
    # still carries what role it belongs to.
    header = " - ".join(str(job.get(k)) for k in ("title", "company") if job.get(k))
    words = str(job.get("description") or "").split()
    if not words:
        return [header] if header else []
    chunks = [" ".join(words[i : i + _CHUNK_WORDS]) for i in range(0, len(words), _CHUNK_WORDS)]
    return [f"{header}\n{chunk}" if header else chunk for chunk in chunks[:_MAX_CHUNKS_PER_JOB]]


def rank_jobs_for_resume(candidate: dict[str, Any], jobs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Returns `jobs` reordered most-similar-first (stable for ties; jobs with
    no text at all go last). Raises EmbeddingUnavailable if the model can't
    be used - callers keep their original order in that case.
    """
    resume_text = _resume_text(candidate)
    if not jobs or not resume_text:
        return list(jobs)

    chunk_owner: list[int] = []
    chunk_texts: list[str] = []
    for index, job in enumerate(jobs):
        for chunk in _job_chunks(job):
            chunk_owner.append(index)
            chunk_texts.append(chunk)
    if not chunk_texts:
        return list(jobs)

    vectors = encode([resume_text] + chunk_texts)
    resume_vector, chunk_vectors = vectors[0], vectors[1:]

    best = [float("-inf")] * len(jobs)
    for owner, vector in zip(chunk_owner, chunk_vectors):
        similarity = float(sum(a * b for a, b in zip(resume_vector, vector)))
        best[owner] = max(best[owner], similarity)

    order = sorted(range(len(jobs)), key=lambda i: -best[i])  # sorted() is stable
    return [jobs[i] for i in order]
