
import os
import re
from io import BytesIO
from pathlib import Path
from docx import Document
from pypdf import PdfReader
import pymupdf
import pytesseract
from PIL import Image

# Use TESSERACT_CMD when set, otherwise the default Windows install location
# if present, otherwise rely on tesseract being on PATH.
_DEFAULT_WINDOWS_TESSERACT = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
_tesseract_cmd = os.getenv("TESSERACT_CMD") or (
    _DEFAULT_WINDOWS_TESSERACT if os.path.isfile(_DEFAULT_WINDOWS_TESSERACT) else None
)
if _tesseract_cmd:
    pytesseract.pytesseract.tesseract_cmd = _tesseract_cmd

SKILL_KEYWORDS = [
    "python", "java", "sql", "mysql", "postgresql",
    "machine learning", "deep learning", "artificial intelligence",
    "generative ai", "llm", "langchain", "langgraph",
    "crewai", "rag", "prompt engineering",
    "fastapi", "flask", "django", "react",
    "javascript", "typescript", "html", "css",
    "pandas", "numpy", "scikit-learn", "tensorflow",
    "pytorch", "keras", "opencv", "nlp",
    "computer vision", "data science", "data analysis",
    "statistics", "matplotlib", "seaborn",
    "docker", "kubernetes", "aws", "azure",
    "git", "github", "firebase", "mongodb",
    "postgres", "rest api", "api development",
    "excel", "power bi", "tableau",
]

def extract_text_with_ocr(content: bytes) -> str:
    """Extract text from scanned PDF pages using Tesseract OCR."""

    extracted_pages = []

    with pymupdf.open(stream=content, filetype="pdf") as document:
        # Limit OCR to the first 10 pages to control processing time.
        for page_number, page in enumerate(document):
            if page_number >= 10:
                break

            # Render the PDF page at 2x resolution for better OCR accuracy.
            pixmap = page.get_pixmap(
                matrix=pymupdf.Matrix(2, 2),
                alpha=False,
            )

            image = Image.open(BytesIO(pixmap.tobytes("png")))

            page_text = pytesseract.image_to_string(
                image,
                lang="eng",
                timeout=20,
            )

            if page_text.strip():
                extracted_pages.append(page_text)

    return "\n".join(extracted_pages)

def extract_text(filename: str, content: bytes) -> str:
    """Extract text from a PDF or DOCX resume."""

    extension = Path(filename).suffix.lower()

    if extension == ".pdf":
        reader = PdfReader(BytesIO(content))

        if reader.is_encrypted:
            raise ValueError("Password-protected PDFs are not supported.")

        text = "\n".join(
            page.extract_text() or "" for page in reader.pages
        )

        # Use OCR only when normal PDF extraction finds no readable text.
        if not text.strip():
            text = extract_text_with_ocr(content)

    elif extension == ".docx":
        document = Document(BytesIO(content))

        paragraphs = [
            paragraph.text
            for paragraph in document.paragraphs
            if paragraph.text.strip()
        ]

        table_text = [
            cell.text
            for table in document.tables
            for row in table.rows
            for cell in row.cells
        ]

        text = "\n".join(paragraphs + table_text)

    else:
        raise ValueError("Only PDF and DOCX resumes are supported.")

    # Remove NUL characters that PostgreSQL cannot store in text fields.
    text = text.replace("\x00", "")

    if not text.strip():
        raise ValueError(
            "No readable text found. The resume may be scanned or image-based."
        )

    return text


def extract_email(text: str) -> str | None:
    match = re.search(
        r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b",
        text,
    )
    return match.group(0).lower() if match else None


def extract_phone(text: str) -> str | None:
    match = re.search(
        r"(?<!\d)(?:\+?\d{1,3}[-.\s]?)?[6-9]\d{9}(?!\d)",
        text,
    )
    return match.group(0) if match else None


def extract_name(text: str) -> str:
    """Use the first plausible non-empty line as a name candidate."""

    for line in text.splitlines():
        line = line.strip()

        if (
            line
            and len(line) <= 70
            and not re.search(r"@|https?://|www\.|resume|curriculum vitae", line, re.I)
            and not re.search(r"\d", line)
        ):
            return line

    return "Unknown Candidate"


def extract_skills(text: str) -> list[str]:
    normalized_text = text.lower()
    found = []

    for skill in SKILL_KEYWORDS:
        pattern = r"(?<![a-z0-9])" + re.escape(skill) + r"(?![a-z0-9])"

        if re.search(pattern, normalized_text):
            found.append(skill)

    return sorted(set(found))


def extract_experience(text: str) -> float | None:
    patterns = [
        r"(\d+(?:\.\d+)?)\+?\s*(?:years?|yrs?)\s+(?:of\s+)?experience",
        r"experience\s*[:\-]?\s*(\d+(?:\.\d+)?)\s*(?:years|yrs)",
    ]

    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            return float(match.group(1))

    return None


def extract_education(text: str) -> str | None:
    education_terms = [
        "b.tech", "bachelor of technology",
        "b.e.", "bachelor of engineering",
        "b.sc", "bachelor of science",
        "bca", "mca", "m.tech",
        "master of technology",
        "master of science", "m.sc",
        "phd", "diploma",
    ]

    lines = text.splitlines()

    for line in lines:
        if any(term in line.lower() for term in education_terms):
            return line.strip()[:500]

    return None


SECTION_HEADINGS = {
    "experience": (
        "work experience", "professional experience", "experience",
        "employment history", "internships", "internship",
    ),
    "projects": ("projects", "academic projects", "personal projects", "key projects"),
    "certifications": ("certifications", "certificates", "licenses & certifications", "courses"),
    "achievements": ("achievements", "awards", "honors", "honours", "accomplishments"),
    "education": ("education", "academic background", "qualifications"),
    "skills": ("skills", "technical skills", "core competencies"),
}

_HEADING_LOOKUP = {
    heading: section
    for section, headings in SECTION_HEADINGS.items()
    for heading in headings
}

MAX_SECTION_ITEMS = 25


def _normalize_heading(line: str) -> str | None:
    candidate = re.sub(r"[^a-z& ]", "", line.strip().lower()).strip()
    if not candidate or len(candidate) > 40:
        return None
    return _HEADING_LOOKUP.get(candidate)


def extract_sections(text: str) -> dict[str, list[str]]:
    """
    Split resume text into common sections using heading heuristics.

    Returns short, de-duplicated line items per section. Content is never
    invented: every item is a line copied from the resume.
    """

    sections: dict[str, list[str]] = {name: [] for name in SECTION_HEADINGS}
    current: str | None = None

    for raw_line in text.splitlines():
        line = raw_line.strip(" \t\u2022-*\u25cf\u25aa")
        if not line:
            continue

        heading = _normalize_heading(line)
        if heading:
            current = heading
            continue

        if current and len(sections[current]) < MAX_SECTION_ITEMS:
            item = line[:300]
            if item not in sections[current]:
                sections[current].append(item)

    return {
        "experience": sections["experience"],
        "projects": sections["projects"],
        "certifications": sections["certifications"],
        "achievements": sections["achievements"],
        "education_details": sections["education"],
    }


def normalize_email(value: str | None) -> str | None:
    if not value:
        return None
    value = value.strip().lower()
    return value if re.fullmatch(r"[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}", value) else None


def parse_resume(filename: str, content: bytes) -> dict:
    """Extract structured candidate information from a resume."""

    text = extract_text(filename, content)

    return {
        "full_name": extract_name(text),
        "email": normalize_email(extract_email(text)),
        "phone": extract_phone(text),
        "skills": extract_skills(text),
        "experience_years": extract_experience(text),
        "education": extract_education(text),
        "sections": extract_sections(text),
    }


def calculate_ats_score(
    candidate_skills: list[str],
    candidate_experience: float | None,
    required_skills: list[str],
    minimum_experience: float,
) -> dict:
    """Calculate an explainable ATS score out of 100."""

    candidate_set = {skill.lower() for skill in candidate_skills}
    required_set = {skill.lower() for skill in required_skills}

    matched = sorted(candidate_set.intersection(required_set))
    missing = sorted(required_set - candidate_set)

    if required_set:
        skill_points = (len(matched) / len(required_set)) * 80
    else:
        skill_points = 80

    experience = candidate_experience or 0

    if minimum_experience <= 0:
        experience_points = 20
    else:
        experience_points = min(
            experience / minimum_experience, 1
        ) * 20

    score = round(skill_points + experience_points, 2)

    return {
        "ats_score": score,
        "matched_skills": matched,
        "missing_skills": missing,
        "status": "shortlisted" if score >= 70 else "review",
    }
