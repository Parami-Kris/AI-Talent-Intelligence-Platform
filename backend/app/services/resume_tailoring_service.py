import json
from typing import Any

from backend.app.services.llm_provider import chat_completion_json
from backend.app.services.profile_gap_service import analyze_profile_gap
from backend.app.services.resume_export_service import render_resume_text


def _candidate_for_prompt(candidate: dict[str, Any]) -> dict[str, Any]:
    # raw_text is the full original resume blob - the structured fields below
    # already carry the meaningful content for this task, so including both
    # would just double token cost with no proportional value.
    return {key: value for key, value in candidate.items() if key not in ("raw_text",)}


def _text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _text_list(value: Any) -> list[str]:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return []
    return [text for text in (_text(item) for item in value) if text]


def _dict_list(value: Any) -> list[dict[str, Any]]:
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _structured_resume(raw: Any, candidate: dict[str, Any]) -> dict[str, Any] | None:
    """Coerces the LLM's tailored_resume object into TailoredResume's shape -
    stringifies numbers (years come back as ints), drops malformed entries -
    rather than trusting it to match the schema exactly. Returns None if
    there's nothing usable, so the caller can fall back to plain text.

    name/email/phone are taken from the parsed resume, not the LLM: they're
    facts to copy, not content to tailor, and an LLM has no business
    rewriting someone's contact details.
    """
    if not isinstance(raw, dict):
        return None

    resume = {
        "name": _text(candidate.get("name")),
        "email": _text(candidate.get("email")),
        "phone": _text(candidate.get("phone")),
        "summary": _text(raw.get("summary")),
        "skills": _text_list(raw.get("skills")),
        "experience": [
            {
                "job_title": _text(job.get("job_title")),
                "company": _text(job.get("company")),
                "duration": _text(job.get("duration")),
                "bullets": _text_list(job.get("bullets")),
            }
            for job in _dict_list(raw.get("experience"))
        ],
        "projects": [
            {
                "name": _text(project.get("name")),
                "technologies": _text_list(project.get("technologies")),
                "bullets": _text_list(project.get("bullets")),
            }
            for project in _dict_list(raw.get("projects"))
        ],
        "education": [
            {
                "degree": _text(entry.get("degree")),
                "institution": _text(entry.get("institution")),
                "year": _text(entry.get("year")),
            }
            for entry in _dict_list(raw.get("education"))
        ],
        "certifications": _text_list(raw.get("certifications")),
    }
    if not (resume["summary"] or resume["skills"] or resume["experience"]):
        return None
    return resume


def tailor_resume(
    jd: dict[str, Any],
    candidate: dict[str, Any],
    target_role: str | None = None,
) -> dict[str, Any]:
    """Rewrites the candidate's resume content for one specific job. Grounds
    the LLM call in analyze_profile_gap's existing deterministic gap analysis
    (backend/app/services/profile_gap_service.py) for context, then asks for
    two specific transformations - see the prompt below - both constrained to
    what's actually in the source resume, never inventing experience or
    skills. Returns tailored_resume_text=None (and an empty changes list) if
    the LLM call fails entirely (both providers down/unconfigured), rather
    than raising - the route decides how to surface that to the user.
    """
    gap = analyze_profile_gap(jd, candidate, target_role)

    prompt = f"""
You are tailoring a job seeker's resume for one specific job listing.

Job description:
{json.dumps(jd, indent=2)}

Candidate's full resume data:
{json.dumps(_candidate_for_prompt(candidate), indent=2)}

Deterministic fit analysis already computed for this pairing (context only - don't just repeat it verbatim):
{json.dumps(gap["qualification_gaps"], indent=2)}

Rewrite the resume content for this job in two specific ways:

1. Rephrase the professional summary and reorder/emphasize experience bullet
   points to foreground what's most relevant to this job's stated
   requirements and responsibilities.

2. Surface missing skills: read the candidate's experience and project
   descriptions carefully. If a skill this job requires or prefers is
   genuinely demonstrated there but not already listed in the candidate's
   skills, add it to the tailored skills list. This must be a contextual
   read of what the work actually involved, not a keyword search. For
   example: "built REST APIs with Flask and deployed them on AWS" genuinely
   demonstrates Flask and AWS, so add those if relevant to this job - but the
   word "container" appearing somewhere does NOT by itself demonstrate
   "Kubernetes", so do not add that. Never invent a skill or experience that
   isn't genuinely evidenced somewhere in the resume data above.

Keep every job, project, education entry and certification from the source
resume (reorder for relevance, but don't drop any), with their real titles,
companies, dates and institutions. Don't include the candidate's name or
contact details - those are added separately.

Every bullet must restate something the source description for that same
job/project actually says. You may split one description into several
bullets, reword it, and lead with the most relevant part - but never add a
bullet about work, collaboration, scale, metrics or outcomes the source
doesn't mention (no "collaborated with cross-functional teams", no invented
percentages). Fewer true bullets beat more padded ones. The summary must
likewise only claim what the resume supports.

Return ONLY valid JSON:
{{
  "tailored_resume": {{
    "summary": "2-4 sentence professional summary tailored to this job",
    "skills": ["Skill", "..."],
    "experience": [
      {{"job_title": "...", "company": "...", "duration": "...", "bullets": ["Achievement-focused bullet", "..."]}}
    ],
    "projects": [
      {{"name": "...", "technologies": ["..."], "bullets": ["..."]}}
    ],
    "education": [
      {{"degree": "...", "institution": "...", "year": "..."}}
    ],
    "certifications": ["..."]
  }},
  "summary_of_changes": ["One line per meaningful change, e.g. 'Added Flask to skills - demonstrated in your Acme Corp role' or 'Reordered experience to lead with the most relevant project.'"]
}}
"""
    result = chat_completion_json(prompt, max_tokens=3500)
    if result is None:
        return {"tailored_resume_text": None, "tailored_resume": None, "summary_of_changes": []}

    changes = _text_list(result.get("summary_of_changes"))
    structured = _structured_resume(result.get("tailored_resume"), candidate)
    if structured is not None:
        # Preview text is rendered from the same structure the .docx/.pdf
        # exports use, so all three always match.
        return {
            "tailored_resume_text": render_resume_text(structured),
            "tailored_resume": structured,
            "summary_of_changes": changes,
        }

    # Model ignored the structure but still returned prose - show it for
    # copy/paste; the UI only offers .docx/.pdf when the structure exists.
    return {
        "tailored_resume_text": _text(result.get("tailored_resume_text")),
        "tailored_resume": None,
        "summary_of_changes": changes,
    }
