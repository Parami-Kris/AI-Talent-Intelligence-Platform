import json
import os
import re
from typing import Any

from backend.app.services.llm_provider import chat_completion_json

# Single batch, no multi-call chunking in v1 - deliberately caps how many jobs
# one request scores rather than fanning out multiple LLM calls per search.
JOB_MATCH_BATCH_CAP = 25

# Neither Groq's nor Gemini's exact daily ceiling is fully confirmed (Gemini's
# free tier only shows it in AI Studio; both are shared org-wide, not per-user) - rather than
# derive a precise number from incomplete data, this is a plain configurable
# constant enforced by our own job_match_usage table. Bump via env var if real
# usage data says otherwise; the Groq->Gemini fallback in llm_provider.py is
# the actual safety net if a provider's true ceiling is lower than expected.
JOB_MATCH_DAILY_LIMIT = int(os.environ.get("JOB_MATCH_DAILY_LIMIT", "100"))
# Guests are one click to create, so they get roughly one full scoring batch.
GUEST_JOB_MATCH_DAILY_LIMIT = int(os.environ.get("GUEST_JOB_MATCH_DAILY_LIMIT", "25"))

# Bounds prompt tokens regardless of batch size - full job descriptions can be
# long, and this is a batched call (many jobs per request), not a per-job one.
_DESCRIPTION_CHAR_LIMIT = 600
# When a description is cut, this much of the opening is kept for context and
# the rest of the budget goes to the requirements section (see _job_excerpt).
_INTRO_CHARS = 150

# Section headings that introduce what the job actually asks for. Real postings
# (checked against live SerpApi results) usually open with 500-2000 chars of
# company blurb, so a plain head cut gave the LLM no requirements at all.
# Explicit requirement headings win over softer ones ("About you", "The ideal
# candidate") - the soft phrases also open role summaries ("The ideal candidate
# is passionate about..."), so they're only used when nothing explicit exists.
_STRONG_REQUIREMENTS_HEADING = re.compile(
    r"(required qualifications|basic qualifications|minimum qualifications|qualifications"
    r"|requirements|required skills|what you(?:'|\u2019)?ll (?:need|bring)|what you (?:need|bring)"
    r"|what we(?:'|\u2019)?re looking for|what we look for|what makes you|must[- ]haves?|mandatory"
    r"|to qualify|experience required)",
    re.IGNORECASE,
)
_SOFT_REQUIREMENTS_HEADING = re.compile(
    r"(key skills|skills (?:and|&) (?:experience|attributes)|who you are|about you|you have"
    r"|you will have|you bring|your profile|your background|the ideal candidate|ideal candidate"
    r"|tech stack)",
    re.IGNORECASE,
)


def _truncate(text: str | None, limit: int = _DESCRIPTION_CHAR_LIMIT) -> str:
    if not text:
        return ""
    return text if len(text) <= limit else text[:limit] + "..."


def _squash_whitespace(text: str) -> str:
    text = re.sub(r"[ \t\xa0]+", " ", text)
    return re.sub(r"\s*\n\s*", "\n", text).strip()


def _is_heading(text: str, start: int) -> bool:
    if not text[start].isupper():
        return False
    before = text[:start]
    stripped = before.rstrip(" \t\xa0")
    return not stripped or stripped[-1] in "\n.:;!?\u2022-*|)" or len(before) - len(stripped) >= 2


def _requirements_start(text: str) -> int | None:
    """Index of the first requirements-style heading, or None. A match only
    counts as a heading if it's capitalised and starts a line, sentence or
    bullet - postings often have no line breaks at all ("...mindset.Requirements
    Bachelor's..."), and the same words appear mid-sentence ("translate
    non-functional requirements into...")."""
    for pattern in (_STRONG_REQUIREMENTS_HEADING, _SOFT_REQUIREMENTS_HEADING):
        for match in pattern.finditer(text):
            if _is_heading(text, match.start()):
                return match.start()
    return None


def _job_excerpt(text: str | None, limit: int = _DESCRIPTION_CHAR_LIMIT) -> str:
    """What the LLM sees of a job description, within `limit` chars: the
    whole thing if it fits, otherwise the opening (for role context) plus the
    requirements section, so the match % and match_reason are based on what
    the job asks for rather than the company blurb."""
    if not text:
        return ""
    if len(_squash_whitespace(text)) <= limit:
        return _squash_whitespace(text)
    start = _requirements_start(text)
    if start is None:
        return _truncate(_squash_whitespace(text), limit)
    head = _squash_whitespace(text[:start])
    if len(head) <= limit - 250:
        # Requirements begin early enough that a plain cut already includes
        # a useful chunk of them.
        return _truncate(_squash_whitespace(text), limit)
    intro = head[:_INTRO_CHARS].rsplit(" ", 1)[0] + " [...] "
    return intro + _truncate(_squash_whitespace(text[start:]), limit - len(intro))


def _resume_summary_for_prompt(candidate: dict[str, Any]) -> dict[str, Any]:
    return {
        "skills": candidate.get("normalized_skills") or candidate.get("raw_skills") or [],
        "experience": [
            {
                "job_title": item.get("job_title"),
                "duration": item.get("duration"),
                "description": _truncate(item.get("description"), 300),
            }
            for item in candidate.get("experience", [])
        ],
        "education": candidate.get("education", []),
    }


def score_jobs_for_resume(candidate: dict[str, Any], jobs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Batches up to JOB_MATCH_BATCH_CAP jobs into a single LLM call scoring each
    against the resume - one call for many jobs, not one call per job, same
    batching shape pipeline/shortlist_reranker.py uses on the recruiter side.

    Returns the (possibly truncated to the batch cap) jobs list with
    match_percentage/match_reason attached. If the LLM call fails entirely,
    every job gets match_percentage=None so the caller/UI can distinguish
    "scored low" from "couldn't score" rather than silently dropping results.
    """
    batch = jobs[:JOB_MATCH_BATCH_CAP]
    if not batch:
        return []

    payload = [
        {
            "job_index": index,
            "title": job.get("title"),
            "company": job.get("company"),
            "description": _job_excerpt(job.get("description")),
        }
        for index, job in enumerate(batch)
    ]

    prompt = f"""
You are scoring how well a job seeker's resume matches each job listing below.

Candidate resume summary:
{json.dumps(_resume_summary_for_prompt(candidate), indent=2)}

Job listings:
{json.dumps(payload, indent=2)}

For each job, score 0-100 how well the candidate's actual skills and experience
match the listing's stated requirements - base this on the listing text given,
not assumptions about the role title alone.

Return ONLY valid JSON as an object with a "scores" key, one entry per job,
preserving job_index:

{{
  "scores": [
    {{"job_index": 0, "match_percentage": 0, "match_reason": "Short evidence-based explanation"}}
  ]
}}
"""
    raw = chat_completion_json(prompt, max_tokens=2500)
    scores_by_index: dict[int, dict[str, Any]] = {}
    if isinstance(raw, dict):
        for item in raw.get("scores", []):
            if isinstance(item, dict) and isinstance(item.get("job_index"), int):
                scores_by_index[item["job_index"]] = item

    scored = []
    for index, job in enumerate(batch):
        score = scores_by_index.get(index)
        scored.append(
            {
                **job,
                "match_percentage": score.get("match_percentage") if score else None,
                "match_reason": score.get("match_reason") if score else None,
            }
        )
    return scored
