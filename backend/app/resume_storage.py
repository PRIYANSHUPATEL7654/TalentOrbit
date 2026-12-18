import os
import uuid
import zipfile
from io import BytesIO
from pathlib import Path


MAX_RESUME_SIZE = 10 * 1024 * 1024  # 10 MB

# Hosted deployments point this at a persistent disk (e.g. /var/data/resumes);
# container filesystems are otherwise wiped on every deploy.
RESUME_STORAGE_DIR = Path(
    os.getenv("RESUME_STORAGE_DIR")
    or Path(__file__).resolve().parents[1] / "storage" / "resumes"
)


def validate_resume_file(filename: str, file_data: bytes) -> dict:
    """Validate a PDF or DOCX resume using its actual file contents."""

    if not file_data:
        raise ValueError("The resume file is empty.")

    if len(file_data) > MAX_RESUME_SIZE:
        raise ValueError("Resume file exceeds the 10 MB size limit.")

    extension = Path(filename).suffix.lower()

    if extension == ".pdf":
        if not file_data.startswith(b"%PDF-"):
            raise ValueError("Invalid PDF file content.")

        return {
            "filename": filename,
            "extension": extension,
            "size": len(file_data),
            "mime_type": "application/pdf",
        }

    if extension == ".docx":
        try:
            with zipfile.ZipFile(BytesIO(file_data)) as docx_file:
                if "word/document.xml" not in docx_file.namelist():
                    raise ValueError("Invalid DOCX document structure.")

                if docx_file.testzip() is not None:
                    raise ValueError("DOCX file contains corrupted data.")

        except zipfile.BadZipFile:
            raise ValueError("Invalid DOCX file content.") from None

        return {
            "filename": filename,
            "extension": extension,
            "size": len(file_data),
            "mime_type": (
                "application/vnd.openxmlformats-officedocument."
                "wordprocessingml.document"
            ),
        }

    raise ValueError("Only PDF and DOCX resume files are supported.")


def save_resume_file(filename: str, file_data: bytes) -> dict:
    """Validate and save a resume using a generated private filename."""

    file_info = validate_resume_file(filename, file_data)

    RESUME_STORAGE_DIR.mkdir(parents=True, exist_ok=True)

    stored_filename = f"{uuid.uuid4().hex}{file_info['extension']}"
    file_path = RESUME_STORAGE_DIR / stored_filename

    with file_path.open("xb") as resume_file:
        resume_file.write(file_data)

    return {
        **file_info,
        "stored_filename": stored_filename,
        "storage_path": str(file_path),
    }
