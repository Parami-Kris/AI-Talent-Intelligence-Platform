from typing import Any, Literal

from pydantic import BaseModel


class JobMatchResult(BaseModel):
    source: str
    id: str
    title: str | None = None
    company: str | None = None
    location: str | None = None
    description: str | None = None
    url: str | None = None
    apply_via: str | None = None
    posted_at: str | None = None
    match_percentage: int | None = None
    match_reason: str | None = None


class JobMatchesResponse(BaseModel):
    results: list[JobMatchResult]
    quota_remaining_today: int


class TailorResumeRequest(BaseModel):
    jd: dict[str, Any]
    candidate: dict[str, Any]
    target_role: str | None = None


class TailoredExperience(BaseModel):
    job_title: str | None = None
    company: str | None = None
    duration: str | None = None
    bullets: list[str] = []


class TailoredProject(BaseModel):
    name: str | None = None
    technologies: list[str] = []
    bullets: list[str] = []


class TailoredEducation(BaseModel):
    degree: str | None = None
    institution: str | None = None
    year: str | None = None


class TailoredResume(BaseModel):
    """Structured tailored resume - the single source the preview text, the
    .docx and the .pdf are all rendered from, so the three can't drift apart.
    name/email/phone are copied from the parsed resume, never from the LLM.
    """

    name: str | None = None
    email: str | None = None
    phone: str | None = None
    summary: str | None = None
    skills: list[str] = []
    experience: list[TailoredExperience] = []
    projects: list[TailoredProject] = []
    education: list[TailoredEducation] = []
    certifications: list[str] = []


class TailorResumeResponse(BaseModel):
    tailored_resume_text: str | None = None
    # None when the LLM only managed unstructured text (or nothing) - the UI
    # then offers copy only, not .docx/.pdf.
    tailored_resume: TailoredResume | None = None
    summary_of_changes: list[str] = []


class ExportResumeRequest(BaseModel):
    resume: TailoredResume
    format: Literal["docx", "pdf"]
