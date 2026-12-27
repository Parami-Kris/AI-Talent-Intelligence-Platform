"""MySQL-backed caches for job search results and LLM job-match scores.

Both exist to stop paying twice for the same answer: SerpApi's free tier is
250 searches/month and every Matches visit used to re-search and re-score
with the LLM from scratch.

Callers must treat every function here as best-effort - wrap in try/except
and fall through to the uncached path - so a DB hiccup costs quota, never a
failed request.

Tables are created on first use (CREATE TABLE IF NOT EXISTS) rather than
relying only on schema.sql: production TiDB is migrated by hand, and a new
table that was never applied there once left login broken in production for
weeks (see PROJECT_OBJECTIVES.md "Known Issues"). Both are also in schema.sql.
"""

import hashlib
import json
import os
import random
import threading
from typing import Any

from backend.app.db import get_connection

JOB_SEARCH_CACHE_TTL_HOURS = int(os.environ.get("JOB_SEARCH_CACHE_TTL_HOURS", "12"))
# Scores are keyed on a hash of the resume, so an edited resume is a cache
# miss automatically - the TTL only bounds how stale a job's own listing
# (and so its score) can get.
JOB_MATCH_SCORE_TTL_HOURS = int(os.environ.get("JOB_MATCH_SCORE_TTL_HOURS", "168"))

_CREATE_TABLES = (
    """
    CREATE TABLE IF NOT EXISTS job_search_cache (
        cache_key CHAR(64) PRIMARY KEY,
        results JSON NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        INDEX idx_job_search_cache_created (created_at)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS job_match_scores (
        user_id BIGINT NOT NULL,
        job_key VARCHAR(255) NOT NULL,
        resume_hash CHAR(64) NOT NULL,
        match_percentage INT NOT NULL,
        match_reason TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (user_id, resume_hash, job_key),
        INDEX idx_job_match_scores_created (created_at),
        FOREIGN KEY (user_id) REFERENCES users(id)
    )
    """,
)

_tables_ready = False
_tables_lock = threading.Lock()

# Fraction of writes that also sweep expired rows - keeps the tables bounded
# without a scheduler, at the cost of one cheap indexed DELETE now and then.
_SWEEP_PROBABILITY = 0.02


def _ensure_tables(cursor) -> None:
    global _tables_ready
    if _tables_ready:
        return
    with _tables_lock:
        if _tables_ready:
            return
        for statement in _CREATE_TABLES:
            cursor.execute(statement)
        _tables_ready = True


def search_cache_key(term: str, location: str | None, country: str, results_per_page: int, primary_source: str) -> str:
    raw = "|".join(
        [term.strip().lower(), (location or "").strip().lower(), country.lower(), str(results_per_page), primary_source]
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def resume_hash(parsed_resume: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(parsed_resume, sort_keys=True, default=str).encode("utf-8")).hexdigest()


def job_key(job: dict[str, Any]) -> str:
    return f"{job.get('source')}:{job.get('id')}"[:255]


def get_cached_searches(cache_keys: list[str]) -> dict[str, list[dict]]:
    """One query for every term of a search, rather than one per term."""
    if not cache_keys:
        return {}
    placeholders = ", ".join(["%s"] * len(cache_keys))
    query = f"""
        SELECT cache_key, results FROM job_search_cache
        WHERE cache_key IN ({placeholders})
          AND created_at > NOW() - INTERVAL %s HOUR
    """
    with get_connection() as connection:
        cursor = connection.cursor()
        _ensure_tables(cursor)
        cursor.execute(query, (*cache_keys, JOB_SEARCH_CACHE_TTL_HOURS))
        rows = cursor.fetchall()
    return {key: json.loads(results) for key, results in rows}


def save_searches(entries: dict[str, list[dict]]) -> None:
    """Upserts {cache_key: results}. Callers should only pass non-empty
    results - an empty list is as likely to be a provider hiccup as a real
    "no jobs", and caching it would hide real results for the whole TTL.
    """
    if not entries:
        return
    query = """
        INSERT INTO job_search_cache (cache_key, results) VALUES (%s, %s)
        ON DUPLICATE KEY UPDATE results = VALUES(results), created_at = CURRENT_TIMESTAMP
    """
    with get_connection() as connection:
        cursor = connection.cursor()
        _ensure_tables(cursor)
        cursor.executemany(query, [(key, json.dumps(results)) for key, results in entries.items()])
        if random.random() < _SWEEP_PROBABILITY:
            cursor.execute(
                "DELETE FROM job_search_cache WHERE created_at < NOW() - INTERVAL %s HOUR",
                (JOB_SEARCH_CACHE_TTL_HOURS,),
            )


def get_cached_scores(user_id: int, resume_digest: str, job_keys: list[str]) -> dict[str, dict]:
    if not job_keys:
        return {}
    placeholders = ", ".join(["%s"] * len(job_keys))
    query = f"""
        SELECT job_key, match_percentage, match_reason FROM job_match_scores
        WHERE user_id = %s AND resume_hash = %s AND job_key IN ({placeholders})
          AND created_at > NOW() - INTERVAL %s HOUR
    """
    with get_connection() as connection:
        cursor = connection.cursor()
        _ensure_tables(cursor)
        cursor.execute(query, (user_id, resume_digest, *job_keys, JOB_MATCH_SCORE_TTL_HOURS))
        rows = cursor.fetchall()
    return {key: {"match_percentage": pct, "match_reason": reason} for key, pct, reason in rows}


def save_scores(user_id: int, resume_digest: str, scores: dict[str, dict]) -> None:
    """Upserts {job_key: {"match_percentage", "match_reason"}}. Callers should
    only pass real scores - a None percentage means the LLM call failed, and
    caching that would pin a "couldn't score" for days.
    """
    if not scores:
        return
    query = """
        INSERT INTO job_match_scores (user_id, job_key, resume_hash, match_percentage, match_reason)
        VALUES (%s, %s, %s, %s, %s)
        ON DUPLICATE KEY UPDATE match_percentage = VALUES(match_percentage),
                                match_reason = VALUES(match_reason),
                                created_at = CURRENT_TIMESTAMP
    """
    rows = [
        (user_id, key, resume_digest, int(score["match_percentage"]), score.get("match_reason"))
        for key, score in scores.items()
    ]
    with get_connection() as connection:
        cursor = connection.cursor()
        _ensure_tables(cursor)
        cursor.executemany(query, rows)
        if random.random() < _SWEEP_PROBABILITY:
            cursor.execute(
                "DELETE FROM job_match_scores WHERE created_at < NOW() - INTERVAL %s HOUR",
                (JOB_MATCH_SCORE_TTL_HOURS,),
            )
