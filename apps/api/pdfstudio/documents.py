"""Short-lived hand-off of a PDF to the editor (for example from the Word add-in).

POST /documents stores a PDF and returns an id; the editor opens /edit?doc=<id> and
fetches GET /documents/{id}. Documents live in a private temp dir, expire after
settings.handoff_ttl_s, and at most settings.max_handoff_documents are kept (oldest go first).
Ids are random 128-bit tokens, so one document cannot be guessed from another.
"""

from __future__ import annotations

import secrets
import shutil
import tempfile
import threading
import time
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, File, UploadFile
from fastapi.responses import FileResponse

from .errors import ApiError
from .settings import settings
from .uploads import save_upload, sniff

router = APIRouter(tags=["documents"])


class DocumentStore:
    def __init__(self) -> None:
        self._dir: Path | None = None
        self._items: dict[str, tuple[Path, float]] = {}
        self._lock = threading.Lock()

    def _root(self) -> Path:
        if self._dir is None or not self._dir.is_dir():
            self._dir = Path(tempfile.mkdtemp(prefix="pdfstudio-handoff-"))
        return self._dir

    def _expire(self) -> None:
        now = time.monotonic()
        for doc_id, (path, created) in list(self._items.items()):
            if now - created > settings.handoff_ttl_s:
                self._items.pop(doc_id)
                path.unlink(missing_ok=True)
        while len(self._items) > settings.max_handoff_documents:
            oldest = min(self._items, key=lambda k: self._items[k][1])
            self._items.pop(oldest)[0].unlink(missing_ok=True)

    def new_path(self) -> tuple[str, Path]:
        with self._lock:
            return secrets.token_urlsafe(16), self._root() / f"{secrets.token_hex(8)}.pdf"

    def add(self, doc_id: str, path: Path) -> None:
        with self._lock:
            self._items[doc_id] = (path, time.monotonic())
            self._expire()

    def get(self, doc_id: str) -> Path:
        with self._lock:
            self._expire()
            item = self._items.get(doc_id)
        if item is None:
            raise ApiError(404, "document_not_found", "No such document (it may have expired)")
        return item[0]

    def clear(self) -> None:
        with self._lock:
            self._items.clear()
            if self._dir is not None:
                shutil.rmtree(self._dir, ignore_errors=True)
                self._dir = None


store = DocumentStore()


@router.post("/documents", status_code=201)
async def create_document(
    file: Annotated[UploadFile, File(description="A PDF to open in the editor")],
) -> dict[str, object]:
    doc_id, path = store.new_path()
    work = Path(tempfile.mkdtemp(prefix="upload-", dir=path.parent))
    try:
        tmp = await save_upload(file, work, 0, [settings.max_upload_bytes])
        with tmp.open("rb") as fh:
            if sniff(fh.read(8)) != "pdf":
                raise ApiError(415, "unsupported_media_type", "Only PDF files can be handed off")
        tmp.replace(path)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    store.add(doc_id, path)
    return {
        "id": doc_id,
        "url": f"/api/v1/documents/{doc_id}",
        "edit_path": f"/edit?doc={doc_id}",
        "expires_in_s": settings.handoff_ttl_s,
    }


@router.get("/documents/{doc_id}", responses={200: {"content": {"application/pdf": {}}}})
def get_document(doc_id: str) -> FileResponse:
    return FileResponse(store.get(doc_id), media_type="application/pdf", filename="document.pdf")
