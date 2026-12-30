import uuid
from pathlib import Path

from portal.settings import (
    EMPLOYEE_REQUEST_DOCUMENT_DIRECTORY,
    MAX_SUPPORT_BYTES,
    SUPPORT_DIRECTORY,
)


def valid_support_file(upload, support_directory: Path = SUPPORT_DIRECTORY):
    if upload is None or not upload.filename:
        return None

    suffix = Path(upload.filename).suffix.lower()
    if suffix not in {".pdf", ".jpg", ".jpeg", ".png"}:
        return None
    header = upload.stream.read(8)
    upload.stream.seek(0)
    matches_signature = (
        (suffix == ".pdf" and header.startswith(b"%PDF-"))
        or (suffix == ".png" and header.startswith(b"\x89PNG\r\n\x1a\n"))
        or (suffix in {".jpg", ".jpeg"} and header.startswith(b"\xff\xd8\xff"))
    )
    if not matches_signature:
        return None

    support_directory.mkdir(parents=True, exist_ok=True)
    stored_name = f"{uuid.uuid4().hex}{suffix}"
    stored_path = (support_directory / stored_name).resolve()
    if stored_path.parent != support_directory:
        raise ValueError("La ruta del soporte no es válida.")
    upload.save(stored_path)
    if stored_path.stat().st_size > MAX_SUPPORT_BYTES:
        stored_path.unlink()
        return None
    return upload.filename[:255], str(stored_path)


def save_pdf_document(upload):
    if upload is None or not upload.filename:
        return None
    if Path(upload.filename).suffix.lower() != ".pdf":
        return None
    if upload.stream.read(5) != b"%PDF-":
        return None
    upload.stream.seek(0)

    EMPLOYEE_REQUEST_DOCUMENT_DIRECTORY.mkdir(parents=True, exist_ok=True)
    stored_path = (
        EMPLOYEE_REQUEST_DOCUMENT_DIRECTORY / f"{uuid.uuid4().hex}.pdf"
    ).resolve()
    if stored_path.parent != EMPLOYEE_REQUEST_DOCUMENT_DIRECTORY:
        raise ValueError("La ruta del documento no es válida.")
    upload.save(stored_path)
    if stored_path.stat().st_size > MAX_SUPPORT_BYTES:
        stored_path.unlink()
        return None
    return upload.filename[:255], str(stored_path)
