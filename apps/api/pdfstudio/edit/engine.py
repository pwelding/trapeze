"""edit.apply: run a list of operations in order, atomically.

The working document is the normalised upload (see source.py), held as a pikepdf Pdf. Page,
overlay, annotation and metadata operations change it in place; object edits go through PDFium
and replace it. Nothing is written back to the upload. If any operation fails, the whole
request fails with the operation's index, and no output is produced.
"""

from __future__ import annotations

import io
import logging
import zipfile
from contextlib import ExitStack
from dataclasses import dataclass, field
from pathlib import Path

import pikepdf

from ..errors import ApiError
from ..settings import settings
from ..validate import validate_pdf
from . import annots, objedit, overlay, pages
from .models import (
    AddHighlight,
    AddImage,
    AddNote,
    AddShape,
    AddText,
    DeleteObject,
    DeletePages,
    ExtractPages,
    InsertPages,
    Merge,
    MoveObject,
    Operation,
    ReorderPages,
    ReplaceText,
    RotatePages,
    SetMetadata,
    SetPassword,
    Split,
    Watermark,
)
from .source import Source, open_pdf

log = logging.getLogger(__name__)

_PERMISSION_FIELDS = {
    "print": "print_lowres",
    "print_high_quality": "print_highres",
    "modify": "modify_other",
    "copy": "extract",
    "annotate": "modify_annotation",
    "fill_forms": "modify_form",
    "accessibility": "accessibility",
    "assemble": "modify_assembly",
}


@dataclass
class Output:
    data: bytes
    media_type: str  # application/pdf or application/zip
    filename: str
    warnings: list[str]
    password: str | None = None  # opens the output, for validation


@dataclass
class _State:
    pdf: pikepdf.Pdf
    warnings: list[str]
    encryption: pikepdf.Encryption | None = None
    open_password: str | None = None
    stack: ExitStack = field(default_factory=ExitStack)


class Engine:
    def __init__(self, src: Source, attachments: list[Path]) -> None:
        self.src = src
        self.attachments = attachments
        self._attached: dict[int, pikepdf.Pdf] = {}

    # ---- helpers ----------------------------------------------------------------------------
    def _attachment_path(self, ref: int) -> Path:
        if ref >= len(self.attachments):
            raise ApiError(
                422,
                "missing_attachment",
                f"File ref {ref} has no matching upload ({len(self.attachments)} attached)",
            )
        return self.attachments[ref]

    def _attached_pdf(self, st: _State, ref: int) -> pikepdf.Pdf:
        if ref not in self._attached:
            path = self._attachment_path(ref)
            pdf = st.stack.enter_context(open_pdf(path, None, f"Attachment {ref}"))
            if len(pdf.pages) > settings.max_pages:
                raise ApiError(422, "too_many_pages", f"Attachment {ref} has too many pages")
            self._attached[ref] = pdf
        return self._attached[ref]

    @staticmethod
    def _bytes(pdf: pikepdf.Pdf) -> bytes:
        buf = io.BytesIO()
        pdf.save(buf, deterministic_id=True)
        return buf.getvalue()

    def _reload(self, st: _State, data: bytes) -> None:
        st.pdf.close()
        st.pdf = pikepdf.open(io.BytesIO(data))

    @staticmethod
    def _page(st: _State, n: int) -> pikepdf.Page:
        pages.check_pages(st.pdf, [n])
        return st.pdf.pages[n - 1]

    # ---- operations ---------------------------------------------------------------------------
    def _run(self, st: _State, op: Operation) -> None:  # noqa: C901 (a dispatch table)
        w = st.warnings
        if isinstance(op, RotatePages):
            pages.rotate(st.pdf, op.pages, op.degrees)
        elif isinstance(op, DeletePages):
            pages.delete(st.pdf, op.pages, w)
        elif isinstance(op, ReorderPages):
            pages.reorder(st.pdf, op.order, w)
        elif isinstance(op, ExtractPages):
            pages.extract(st.pdf, op.pages, w)
        elif isinstance(op, InsertPages):
            if op.source == "blank":
                if op.pages is not None:
                    raise ApiError(422, "invalid_operation", "pages is only for a file source")
                pages.insert(st.pdf, op.at, None, None, "blank", w)
            else:
                src = self._attached_pdf(st, op.source)
                pages.insert(st.pdf, op.at, src, op.pages, f"attachment {op.source}", w)
        elif isinstance(op, Merge):
            sources = [(self._attached_pdf(st, f), f"attachment {f}") for f in op.files]
            pages.merge(st.pdf, sources, op.order, w)
        elif isinstance(op, AddText):
            overlay.add_text(
                st.pdf,
                self._page(st, op.page),
                op.x,
                op.y,
                op.text,
                op.font,
                op.size,
                op.color,
                op.rotation,
                w,
            )
        elif isinstance(op, AddImage):
            path = self._attachment_path(op.image)
            overlay.add_image(
                st.pdf,
                self._page(st, op.page),
                op.x,
                op.y,
                op.width,
                op.height,
                path,
                f"Attachment {op.image}",
                w,
            )
        elif isinstance(op, AddShape):
            overlay.add_shape(
                st.pdf,
                self._page(st, op.page),
                op.kind,
                op.x,
                op.y,
                op.w,
                op.h,
                op.stroke,
                op.fill,
                op.width,
            )
        elif isinstance(op, AddHighlight):
            annots.add_highlight(st.pdf, self._page(st, op.page), op.quads, op.color)
        elif isinstance(op, AddNote):
            annots.add_note(st.pdf, self._page(st, op.page), op.x, op.y, op.text)
        elif isinstance(op, Watermark):
            targets = op.pages or list(range(1, len(st.pdf.pages) + 1))
            pages.check_pages(st.pdf, targets)
            for n in targets:
                overlay.watermark(st.pdf, st.pdf.pages[n - 1], op.text, op.opacity, op.rotation)
        elif isinstance(op, SetMetadata):
            self._metadata(st, op)
        elif isinstance(op, SetPassword):
            self._password(st, op)
        elif isinstance(op, (ReplaceText, DeleteObject, MoveObject)):
            self._object_op(st, op)
        else:  # pragma: no cover - the models and this dispatch must stay in step
            raise ApiError(500, "edit_failed", f"Operation {op.op} is not implemented")

    def _object_op(self, st: _State, op: ReplaceText | DeleteObject | MoveObject) -> None:
        pages.check_pages(st.pdf, [op.page])
        data = self._bytes(st.pdf)
        fallback = None
        if isinstance(op, DeleteObject):
            data = objedit.delete_object(data, op.page, op.object_id)
        elif isinstance(op, MoveObject):
            data = objedit.move_object(data, op.page, op.object_id, op.dx, op.dy)
        else:
            data, fallback = objedit.replace_text(
                data, op.page, op.object_id, op.new_text, op.font, op.size, st.warnings
            )
        self._reload(st, data)
        if fallback is not None:
            overlay.add_text(
                st.pdf,
                st.pdf.pages[op.page - 1],
                0,
                0,
                fallback.text,
                fallback.family,
                fallback.size,
                fallback.color,
                None,
                st.warnings,
                matrix=fallback.matrix,
                style=fallback.style,
            )

    @staticmethod
    def _metadata(st: _State, op: SetMetadata) -> None:
        values = {
            "dc:title": op.title,
            "dc:creator": [op.author] if op.author is not None else None,
            "dc:description": op.subject,
            "pdf:Keywords": op.keywords,
        }
        with st.pdf.open_metadata(set_pikepdf_as_editor=False) as meta:
            for key, value in values.items():
                if value is not None:
                    meta[key] = value
        # Subject has no exact XMP twin in pikepdf's docinfo sync, so set the Info entries too.
        for key, value in (
            ("/Title", op.title),
            ("/Author", op.author),
            ("/Subject", op.subject),
            ("/Keywords", op.keywords),
        ):
            if value is not None:
                st.pdf.docinfo[key] = value

    @staticmethod
    def _password(st: _State, op: SetPassword) -> None:
        user, owner = op.user or "", op.owner or ""
        if not user and not owner:
            raise ApiError(422, "invalid_operation", "set_password needs a user or owner password")
        perms = set(op.permissions) if op.permissions is not None else set(_PERMISSION_FIELDS)
        if not owner and perms != set(_PERMISSION_FIELDS):
            raise ApiError(
                422,
                "invalid_operation",
                "Restricting permissions needs an owner password (otherwise anyone with the user "
                "password could lift them)",
            )
        allow = pikepdf.Permissions(
            **{fld: name in perms for name, fld in _PERMISSION_FIELDS.items()}
        )
        st.encryption = pikepdf.Encryption(user=user, owner=owner or user, R=6, allow=allow)
        st.open_password = user or owner

    # ---- driver -------------------------------------------------------------------------------
    def _save(self, st: _State, pdf: pikepdf.Pdf) -> bytes:
        buf = io.BytesIO()
        if st.encryption is not None:
            pdf.save(buf, encryption=st.encryption)
        else:
            pdf.save(buf, deterministic_id=True)
        return buf.getvalue()

    def apply(self, operations: list[Operation]) -> Output:
        if not self.src.may_modify:
            raise ApiError(
                403,
                "edit_not_permitted",
                "The document's permissions do not allow changes; supply the owner password",
            )
        for i, op in enumerate(operations):
            if isinstance(op, Split) and i != len(operations) - 1:
                raise ApiError(
                    422,
                    "invalid_operation",
                    "split must be the last operation",
                    {"operation_index": i, "op": op.op},
                )
        st = _State(pikepdf.open(io.BytesIO(self.src.data)), list(self.src.warnings))
        try:
            split: Split | None = None
            for i, op in enumerate(operations):
                if isinstance(op, Split):
                    split = op
                    break
                try:
                    self._run(st, op)
                except ApiError as exc:
                    details = {"operation_index": i, "op": op.op}
                    if isinstance(exc.details, dict):
                        details.update(exc.details)
                    raise ApiError(
                        exc.status, exc.code, f"Operation {i} ({op.op}): {exc.message}", details
                    ) from exc
                except (pikepdf.PdfError, ValueError, KeyError, TypeError) as exc:
                    log.exception("operation %d (%s) failed", i, op.op)
                    raise ApiError(
                        422,
                        "edit_failed",
                        f"Operation {i} ({op.op}) could not be applied to this document",
                        {"operation_index": i, "op": op.op},
                    ) from exc
            if self.src.encryption.get("encrypted") and st.encryption is None:
                st.warnings.append(
                    "The original was password-protected; the result is not. "
                    "Add set_password to protect it."
                )
            if split is not None:
                return self._split(st, split, len(operations) - 1)
            data = self._save(st, st.pdf)
            return Output(data, "application/pdf", "edited.pdf", st.warnings, st.open_password)
        finally:
            st.pdf.close()
            st.stack.close()

    def _split(self, st: _State, op: Split, index: int) -> Output:
        try:
            groups = pages.parse_ranges(op.ranges, len(st.pdf.pages))
        except ApiError as exc:
            raise ApiError(
                exc.status, exc.code, exc.message, {"operation_index": index, "op": op.op}
            ) from exc
        whole = self._bytes(st.pdf)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for n, group in enumerate(groups, start=1):
                with pikepdf.open(io.BytesIO(whole)) as part:
                    pages.set_pages(part, group, [])
                    data = self._save(st, part)
                validate_pdf(data, st.open_password)
                zf.writestr(f"part-{n:03d}.pdf", data)
        return Output(buf.getvalue(), "application/zip", "split.zip", st.warnings, st.open_password)
