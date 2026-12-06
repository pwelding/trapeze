"""Opening uploaded PDFs: magic bytes, passwords, repair, page limit.

Every edit starts from a *normalised* copy: the upload opened with pikepdf (which repairs
damage and decrypts) and written back out plain. Inspect, apply and render all work on the
same normalised bytes, so object ids from inspect stay valid for apply.
"""

from __future__ import annotations

import io
import logging
from dataclasses import dataclass, field
from pathlib import Path

import pikepdf

from ..errors import ApiError
from ..settings import settings
from ..uploads import sniff

log = logging.getLogger(__name__)

# The PDF header may follow a little junk (ISO 32000-1, 7.5.2 notes that readers accept it).
_HEADER_WINDOW = 1024


@dataclass
class Source:
    data: bytes  # normalised, unencrypted
    warnings: list[str] = field(default_factory=list)
    encryption: dict[str, object] = field(default_factory=dict)
    may_modify: bool = True


def check_magic(path: Path, label: str) -> None:
    with path.open("rb") as fh:
        head = fh.read(_HEADER_WINDOW)
    if sniff(head) != "pdf" and b"%PDF-" not in head:
        raise ApiError(415, "unsupported_media_type", f"{label} is not a PDF")


def open_pdf(path: Path, password: str | None, label: str = "The file") -> pikepdf.Pdf:
    """Open with pikepdf, mapping failures to API errors."""
    check_magic(path, label)
    try:
        return pikepdf.open(path, password=password or "")
    except pikepdf.PasswordError as exc:
        if password:
            raise ApiError(
                422, "invalid_password", f"{label}: the password is not correct"
            ) from exc
        raise ApiError(
            422, "password_required", f"{label} is encrypted; supply its password"
        ) from exc
    except pikepdf.PdfError as exc:
        msg = str(exc)
        if "encryption" in msg and ("unsupported" in msg or "unknown" in msg):
            raise ApiError(
                422,
                "unsupported_encryption",
                f"{label} uses an encryption method that is not supported "
                "(only the standard password security handler is)",
            ) from exc
        log.info("unreadable PDF: %s", msg)
        raise ApiError(
            422, "corrupt_file", f"{label} is damaged and could not be repaired"
        ) from exc


def _encryption_info(pdf: pikepdf.Pdf) -> dict[str, object]:
    if not pdf.is_encrypted:
        return {"encrypted": False}
    enc = pdf.encryption
    method = {"aesv3": "AES-256", "aes": "AES-128", "rc4": "RC4"}.get(
        enc.stream_method.name, "none"
    )
    allow = pdf.allow
    return {
        "encrypted": True,
        "method": method,
        "revision": enc.R,
        "opened_with": "owner" if pdf.owner_password_matched else "user",
        "permissions": {
            "print": bool(allow.print_lowres),
            "print_high_quality": bool(allow.print_highres),
            "modify": bool(allow.modify_other),
            "copy": bool(allow.extract),
            "annotate": bool(allow.modify_annotation),
            "fill_forms": bool(allow.modify_form),
            "accessibility": bool(allow.accessibility),
            "assemble": bool(allow.modify_assembly),
        },
    }


def load_source(path: Path, password: str | None) -> Source:
    with open_pdf(path, password) as pdf:
        warnings: list[str] = []
        if pdf.get_warnings():
            warnings.append(
                "The file was damaged and has been repaired; check the result carefully"
            )
        n = len(pdf.pages)
        if n == 0:
            raise ApiError(422, "corrupt_file", "The file has no pages")
        if n > settings.max_pages:
            raise ApiError(
                422, "too_many_pages", f"The file has {n} pages; the limit is {settings.max_pages}"
            )
        enc = _encryption_info(pdf)
        may_modify = (
            not pdf.is_encrypted or pdf.owner_password_matched or bool(pdf.allow.modify_other)
        )
        buf = io.BytesIO()
        try:
            pdf.save(buf, encryption=False, deterministic_id=True)
        except pikepdf.PdfError as exc:
            raise ApiError(
                422, "corrupt_file", "The file is damaged and could not be repaired"
            ) from exc
    return Source(buf.getvalue(), warnings, enc, may_modify)
