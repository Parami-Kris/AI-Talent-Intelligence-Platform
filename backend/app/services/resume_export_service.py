"""Renders a structured tailored resume (schemas.matches.TailoredResume, as a
plain dict) to plain text, .docx and .pdf.

All three read the same structure, so the on-screen preview, the Word file
and the PDF always contain exactly the same content. Pure functions, no I/O
beyond loading the bundled font - easy to test.
"""

import io
import re
from pathlib import Path
from typing import Any

_FONT_DIR = Path(__file__).resolve().parent.parent / "assets" / "fonts"
# DejaVu Sans rather than fpdf2's built-in core fonts: those are Latin-1 only,
# so a bullet, an en dash in "2021 – 2023" or any non-Latin character in a
# name would crash PDF generation. The Docker image has no system fonts.
_PDF_FONT_REGULAR = _FONT_DIR / "DejaVuSans.ttf"
_PDF_FONT_BOLD = _FONT_DIR / "DejaVuSans-Bold.ttf"

BULLET = "\u2022"


def _contact_line(resume: dict[str, Any]) -> str:
    return "  |  ".join(part for part in (resume.get("email"), resume.get("phone")) if part)


def _role_heading(job: dict[str, Any]) -> str:
    title_company = " - ".join(part for part in (job.get("job_title"), job.get("company")) if part)
    return title_company


def _education_line(entry: dict[str, Any]) -> str:
    main = ", ".join(part for part in (entry.get("degree"), entry.get("institution")) if part)
    return f"{main} ({entry['year']})" if entry.get("year") and main else (main or entry.get("year") or "")


def _project_heading(project: dict[str, Any]) -> str:
    name = project.get("name") or ""
    technologies = ", ".join(project.get("technologies") or [])
    if name and technologies:
        return f"{name} ({technologies})"
    return name or technologies


def _sections(resume: dict[str, Any]) -> list[tuple[str, list[dict[str, Any]]]]:
    """Format-neutral layout: a list of (section title, blocks), where each
    block is {"heading", "meta", "bullets", "text"} with any of those keys.
    Every renderer below walks this, so section order and which sections
    appear (empty ones are dropped) are decided in exactly one place.
    """
    sections: list[tuple[str, list[dict[str, Any]]]] = []

    if resume.get("summary"):
        sections.append(("Summary", [{"text": resume["summary"]}]))

    if resume.get("skills"):
        sections.append(("Skills", [{"text": ", ".join(resume["skills"])}]))

    experience_blocks = [
        {"heading": _role_heading(job), "meta": job.get("duration"), "bullets": job.get("bullets") or []}
        for job in resume.get("experience") or []
        if _role_heading(job) or job.get("bullets")
    ]
    if experience_blocks:
        sections.append(("Experience", experience_blocks))

    project_blocks = [
        {"heading": _project_heading(project), "bullets": project.get("bullets") or []}
        for project in resume.get("projects") or []
        if _project_heading(project) or project.get("bullets")
    ]
    if project_blocks:
        sections.append(("Projects", project_blocks))

    education_blocks = [{"text": line} for line in map(_education_line, resume.get("education") or []) if line]
    if education_blocks:
        sections.append(("Education", education_blocks))

    if resume.get("certifications"):
        sections.append(("Certifications", [{"bullets": resume["certifications"]}]))

    return sections


def render_resume_text(resume: dict[str, Any]) -> str:
    lines: list[str] = []
    if resume.get("name"):
        lines.append(resume["name"])
    if _contact_line(resume):
        lines.append(_contact_line(resume))

    for title, blocks in _sections(resume):
        if lines:
            lines.append("")
        lines.append(title.upper())
        for block in blocks:
            if block.get("heading"):
                meta = f" ({block['meta']})" if block.get("meta") else ""
                lines.append(f"{block['heading']}{meta}")
            if block.get("text"):
                lines.append(block["text"])
            lines.extend(f"{BULLET} {bullet}" for bullet in block.get("bullets") or [])

    return "\n".join(lines).strip()


def build_docx(resume: dict[str, Any]) -> bytes:
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Inches, Pt

    document = Document()
    for section in document.sections:
        section.top_margin = section.bottom_margin = Inches(0.7)
        section.left_margin = section.right_margin = Inches(0.8)

    normal = document.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(10.5)
    normal.paragraph_format.space_after = Pt(2)

    if resume.get("name"):
        name = document.add_paragraph()
        name.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = name.add_run(resume["name"])
        run.bold = True
        run.font.size = Pt(18)
    if _contact_line(resume):
        contact = document.add_paragraph(_contact_line(resume))
        contact.alignment = WD_ALIGN_PARAGRAPH.CENTER

    for title, blocks in _sections(resume):
        heading = document.add_heading(title, level=2)
        heading.paragraph_format.space_before = Pt(10)
        for block in blocks:
            if block.get("heading"):
                paragraph = document.add_paragraph()
                paragraph.paragraph_format.space_before = Pt(4)
                paragraph.add_run(block["heading"]).bold = True
                if block.get("meta"):
                    paragraph.add_run(f"  ({block['meta']})").italic = True
            if block.get("text"):
                document.add_paragraph(block["text"])
            for bullet in block.get("bullets") or []:
                document.add_paragraph(bullet, style="List Bullet")

    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def build_pdf(resume: dict[str, Any]) -> bytes:
    from fpdf import FPDF

    pdf = FPDF(format="A4")
    pdf.set_margins(left=18, top=16, right=18)
    pdf.set_auto_page_break(auto=True, margin=16)
    pdf.add_font("DejaVu", "", str(_PDF_FONT_REGULAR))
    pdf.add_font("DejaVu", "B", str(_PDF_FONT_BOLD))
    pdf.add_page()

    def write(text: str, *, size: float = 10, bold: bool = False, align: str = "L", indent: float = 0, gap: float = 0):
        pdf.set_font("DejaVu", "B" if bold else "", size)
        pdf.set_x(pdf.l_margin + indent)
        pdf.multi_cell(pdf.epw - indent, size * 0.5, text, align=align, new_x="LMARGIN", new_y="NEXT")
        if gap:
            pdf.ln(gap)

    if resume.get("name"):
        write(resume["name"], size=18, bold=True, align="C", gap=1)
    if _contact_line(resume):
        write(_contact_line(resume), size=9.5, align="C")

    for title, blocks in _sections(resume):
        pdf.ln(4)
        write(title.upper(), size=11, bold=True)
        # Rule under each section title.
        pdf.set_draw_color(160, 160, 160)
        pdf.line(pdf.l_margin, pdf.get_y() + 0.5, pdf.l_margin + pdf.epw, pdf.get_y() + 0.5)
        pdf.ln(2)
        for block in blocks:
            if block.get("heading"):
                heading = block["heading"] + (f"  ({block['meta']})" if block.get("meta") else "")
                write(heading, bold=True, gap=0.5)
            if block.get("text"):
                write(block["text"], gap=0.5)
            for bullet in block.get("bullets") or []:
                # Bullet in its own narrow cell, text in a multi_cell beside it,
                # so wrapped lines hang under the text rather than the bullet.
                pdf.set_font("DejaVu", "", 10)
                pdf.set_x(pdf.l_margin + 3)
                pdf.cell(4, 5, BULLET)
                pdf.multi_cell(pdf.epw - 7, 5, bullet, align="L", new_x="LMARGIN", new_y="NEXT")
            pdf.ln(1)

    return bytes(pdf.output())


def export_filename(resume: dict[str, Any], extension: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9]+", "-", resume.get("name") or "").strip("-")
    return f"{slug}-tailored-resume.{extension}" if slug else f"tailored-resume.{extension}"
