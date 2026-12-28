"""Check files a member attaches when filing. Pure functions: no database, no I/O.

Uploaded files are untrusted data (CLAUDE.md rule 7). The real type comes from the file's first
bytes ("magic numbers"), never from its name or the browser. Names are cleaned before saving.
"""

import base64
import binascii
import hashlib
import re
from dataclasses import dataclass

from services.rules.config_loader import AttachmentConfig

# First bytes of each file type the server recognises (KNOWN_FILE_TYPES in config_loader).
_SIGNATURES: dict[str, tuple[bytes, ...]] = {
    "application/pdf": (b"%PDF-",),
    "image/png": (b"\x89PNG\r\n\x1a\n",),
    "image/jpeg": (b"\xff\xd8\xff",),
}

TYPE_LABELS = {"application/pdf": "PDF", "image/png": "PNG", "image/jpeg": "JPEG"}

FILENAME_MAX = 100
_UNSAFE = re.compile(r"[^A-Za-z0-9._ ()-]+")


class AttachmentError(ValueError):
    """A file the rules refuse. `code` is stable for the app."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code, self.message = code, message


@dataclass(frozen=True)
class UploadedFile:
    filename: str
    data_base64: str


@dataclass(frozen=True)
class CheckedFile:
    filename: str
    content_type: str
    size_bytes: int
    sha256: str
    data: bytes

    def audit_summary(self) -> dict[str, object]:
        """What the audit log keeps: never the file itself."""
        return {
            "filename": self.filename,
            "content_type": self.content_type,
            "size_bytes": self.size_bytes,
            "sha256": self.sha256,
        }


def detect_type(data: bytes) -> str | None:
    for content_type, signatures in _SIGNATURES.items():
        if any(data.startswith(sig) for sig in signatures):
            return content_type
    return None


def clean_filename(name: str) -> str:
    """Drop any folder path and unusual characters; keep it short. Never empty."""
    base = re.split(r"[\\/]", name)[-1]
    cleaned = _UNSAFE.sub("_", base).strip(" .")
    if len(cleaned) > FILENAME_MAX:
        stem, dot, ext = cleaned.rpartition(".")
        keep_ext = dot and len(ext) <= 10
        cleaned = (stem[: FILENAME_MAX - len(ext) - 1] + "." + ext) if keep_ext else cleaned
        cleaned = cleaned[:FILENAME_MAX]
    return cleaned or "file"


def check_files(files: list[UploadedFile], config: AttachmentConfig) -> list[CheckedFile]:
    if len(files) > config.max_files:
        raise AttachmentError(
            "TOO_MANY_ATTACHMENTS", f"You can attach at most {config.max_files} files."
        )
    return [_check_one(f, config) for f in files]


def _check_one(f: UploadedFile, config: AttachmentConfig) -> CheckedFile:
    name = clean_filename(f.filename)
    # Refuse an obviously oversized upload before decoding it (base64 is 4 chars per 3 bytes).
    if len(f.data_base64) > (config.max_bytes_per_file + 2) // 3 * 4 + 4:
        raise _too_large(name, config)
    try:
        data = base64.b64decode(f.data_base64, validate=True)
    except (binascii.Error, ValueError):
        raise AttachmentError("ATTACHMENT_UNREADABLE", f"{name} could not be read.") from None
    if not data:
        raise AttachmentError("ATTACHMENT_EMPTY", f"{name} is empty.")
    if len(data) > config.max_bytes_per_file:
        raise _too_large(name, config)
    content_type = detect_type(data)
    if content_type is None or content_type not in config.allowed_types:
        allowed = " or ".join(TYPE_LABELS[t] for t in config.allowed_types)
        raise AttachmentError("ATTACHMENT_TYPE_NOT_ALLOWED", f"{name} is not a {allowed} file.")
    return CheckedFile(
        filename=name,
        content_type=content_type,
        size_bytes=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        data=data,
    )


def _too_large(name: str, config: AttachmentConfig) -> AttachmentError:
    mb = config.max_bytes_per_file / (1024 * 1024)
    return AttachmentError("ATTACHMENT_TOO_LARGE", f"{name} is larger than {mb:g} MB.")
