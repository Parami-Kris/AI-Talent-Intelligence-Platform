import io
import zipfile

from backend.app.services import resume_export_service, resume_tailoring_service

_JD = {"job_title": "Backend Engineer", "required_skills": ["Python"]}
_CANDIDATE = {
    "name": "Zoë Ńowak-Ramírez",
    "email": "zoe@example.com",
    "experience": [{"job_title": "Engineer", "company": "Acme", "duration": "2021 – 2023"}],
    "normalized_skills": ["Python"],
}

_RESUME = {
    "name": "Zoë Ńowak-Ramírez",
    "email": "zoe@example.com",
    "phone": None,
    "summary": "Backend engineer focused on Python APIs.",
    "skills": ["Python", "Flask", "AWS"],
    "experience": [
        {
            "job_title": "Engineer",
            "company": "Acme",
            "duration": "2021 – 2023",
            "bullets": ["Built REST APIs with Flask → 40% faster responses", "Deployed on AWS"],
        }
    ],
    "projects": [{"name": "Resume Ranker", "technologies": ["FastAPI"], "bullets": ["Ranked 500 resumes"]}],
    "education": [{"degree": "BSc Computer Science", "institution": "Some University", "year": "2021"}],
    "certifications": ["AWS Cloud Practitioner"],
}


def test_render_text_includes_every_section_in_order():
    text = resume_export_service.render_resume_text(_RESUME)

    order = ["Zoë Ńowak-Ramírez", "SUMMARY", "SKILLS", "EXPERIENCE", "PROJECTS", "EDUCATION", "CERTIFICATIONS"]
    positions = [text.index(marker) for marker in order]
    assert positions == sorted(positions)
    assert "Engineer - Acme (2021 – 2023)" in text
    assert "• Deployed on AWS" in text
    assert "Resume Ranker (FastAPI)" in text
    assert "BSc Computer Science, Some University (2021)" in text


def test_render_text_drops_empty_sections():
    text = resume_export_service.render_resume_text({"name": "A", "summary": "Hi", "skills": []})

    assert "SKILLS" not in text
    assert "EXPERIENCE" not in text


def test_build_docx_produces_a_word_document_with_the_content():
    content = resume_export_service.build_docx(_RESUME)

    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        body = archive.read("word/document.xml").decode("utf-8")
    assert "Zoë Ńowak-Ramírez" in body
    assert "Built REST APIs with Flask" in body
    assert "AWS Cloud Practitioner" in body


def test_build_pdf_handles_non_latin_characters():
    # Core PDF fonts are Latin-1 only - "Ń", "→" and "–" would raise there.
    content = resume_export_service.build_pdf(_RESUME)

    assert content.startswith(b"%PDF")
    assert len(content) > 1000


def test_export_filename_is_header_safe():
    assert resume_export_service.export_filename(_RESUME, "pdf") == "Zo-owak-Ram-rez-tailored-resume.pdf"
    assert resume_export_service.export_filename({"name": None}, "docx") == "tailored-resume.docx"


def test_tailor_resume_builds_structure_with_contact_details_from_the_parsed_resume(monkeypatch):
    monkeypatch.setattr(
        resume_tailoring_service,
        "chat_completion_json",
        lambda *a, **k: {
            "tailored_resume": {
                "summary": "Tailored summary",
                "skills": ["Python", "Flask", ""],
                "experience": [
                    {"job_title": "Engineer", "company": "Acme", "duration": "2021 – 2023", "bullets": ["Did X"]},
                    "not a dict",
                ],
                "education": [{"degree": "BSc", "institution": "Uni", "year": 2021}],
                "certifications": "AWS",
            },
            "summary_of_changes": ["Added Flask"],
        },
    )

    result = resume_tailoring_service.tailor_resume(_JD, _CANDIDATE)

    resume = result["tailored_resume"]
    assert resume["name"] == "Zoë Ńowak-Ramírez"
    assert resume["email"] == "zoe@example.com"
    assert resume["skills"] == ["Python", "Flask"]
    assert len(resume["experience"]) == 1
    assert resume["education"][0]["year"] == "2021"
    assert resume["certifications"] == ["AWS"]
    # Preview text is rendered from the same structure as the exports.
    assert result["tailored_resume_text"] == resume_export_service.render_resume_text(resume)
    assert result["summary_of_changes"] == ["Added Flask"]


def test_tailor_resume_falls_back_to_plain_text_when_structure_is_missing(monkeypatch):
    monkeypatch.setattr(
        resume_tailoring_service,
        "chat_completion_json",
        lambda *a, **k: {"tailored_resume_text": "Just prose", "summary_of_changes": []},
    )

    result = resume_tailoring_service.tailor_resume(_JD, _CANDIDATE)

    assert result["tailored_resume"] is None
    assert result["tailored_resume_text"] == "Just prose"
