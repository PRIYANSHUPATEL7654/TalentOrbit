import os
import uuid
import zipfile
from io import BytesIO
from pathlib import Path


MAX_RESUME_SIZE = 10 * 1024 * 1024  # 10 MB

# Legacy location of resume files saved by earlier versions. New resumes are
# kept temporarily in the database instead (no persistent disk needed).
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


def save_resume_file(db, filename: str, file_data: bytes) -> dict:
    """
    Validate a resume and keep it temporarily in the database under a
    generated private name. The caller commits. Files are removed once
    processing is complete (data_retention.purge_processed_resume_data).
    """
    from app.models import ResumeFile

    file_info = validate_resume_file(filename, file_data)
    stored_filename = f"{uuid.uuid4().hex}{file_info['extension']}"
    db.add(ResumeFile(stored_filename=stored_filename, content=file_data))

    return {**file_info, "stored_filename": stored_filename}


def read_resume_file(db, stored_filename: str | None) -> bytes | None:
    """Return the temporarily stored resume bytes, or None if purged."""
    from sqlalchemy import select

    from app.models import ResumeFile

    if not stored_filename or Path(stored_filename).name != stored_filename:
        return None

    content = db.scalar(
        select(ResumeFile.content).where(ResumeFile.stored_filename == stored_filename)
    )
    if content is not None:
        return content

    # Files saved on disk by earlier versions (local installs only).
    legacy_path = RESUME_STORAGE_DIR / stored_filename
    return legacy_path.read_bytes() if legacy_path.is_file() else None


def delete_resume_file(db, stored_filename: str | None) -> None:
    """Remove stored resume bytes (database row and any legacy disk file)."""
    from sqlalchemy import delete

    from app.models import ResumeFile

    if not stored_filename or Path(stored_filename).name != stored_filename:
        return
    db.execute(delete(ResumeFile).where(ResumeFile.stored_filename == stored_filename))
    legacy_path = RESUME_STORAGE_DIR / stored_filename
    if legacy_path.is_file():
        legacy_path.unlink()
