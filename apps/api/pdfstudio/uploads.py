"""Handling of untrusted uploads: size limits, magic-byte sniffing, per-job temp dirs."""

from __future__ import annotations

import shutil
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from fastapi import UploadFile
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .errors import ApiError, error_body
from .settings import settings

_CHUNK = 1024 * 1024

# (prefix, kind). Checked in order; first match wins.
_MAGIC: tuple[tuple[bytes, str], ...] = (
    (b"\xff\xd8\xff", "jpeg"),
    (b"\x89PNG\r\n\x1a\n", "png"),
    (b"II*\x00", "tiff"),
    (b"MM\x00*", "tiff"),
    (b"%PDF-", "pdf"),
    (b"PK\x03\x04", "zip"),
    (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", "ole"),
    (b"{\\rtf", "rtf"),
)


def sniff(head: bytes) -> str | None:
    """Identify a file by its leading bytes. Returns None if unrecognised."""
    for prefix, kind in _MAGIC:
        if head.startswith(prefix):
            return kind
    return None


@contextmanager
def job_workspace() -> Iterator[Path]:
    """A private temp dir for one job, always deleted afterwards."""
    path = Path(tempfile.mkdtemp(prefix="pdfstudio-job-"))
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


async def save_upload(upload: UploadFile, dest_dir: Path, index: int, budget: list[int]) -> Path:
    """Copy an upload into dest_dir under a generated name (client file names are never used
    as paths). `budget` is a one-item list of remaining bytes shared by all files in a request."""
    dest = dest_dir / f"upload-{index:04d}.bin"
    with dest.open("wb") as out:
        while chunk := await upload.read(_CHUNK):
            budget[0] -= len(chunk)
            if budget[0] < 0:
                raise ApiError(
                    413, "payload_too_large", f"Upload exceeds {settings.max_upload_mb} MB"
                )
            out.write(chunk)
    return dest


class BodySizeLimitMiddleware:
    """Reject request bodies over the configured limit, by header or by counting the stream."""

    def __init__(self, app: ASGIApp, max_bytes: int | None = None) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        # Multipart overhead allowance on top of the file payload limit.
        limit = (self.max_bytes or settings.max_upload_bytes) + 64 * 1024
        headers = dict(scope.get("headers") or [])
        declared = headers.get(b"content-length")
        if declared is not None and declared.isdigit() and int(declared) > limit:
            await _send_413(send)
            return

        received = 0
        started = False

        async def counting_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    raise _TooLargeError
            return message

        async def tracking_send(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, counting_receive, tracking_send)
        except _TooLargeError:
            if not started:
                await _send_413(send)
        except BaseExceptionGroup as group:
            if group.subgroup(_TooLargeError) is None:
                raise
            if not started:
                await _send_413(send)


class _TooLargeError(BaseException):  # noqa: N818
    # BaseException so framework code that catches Exception while parsing a body
    # (and would turn it into a 400) lets it through to this middleware.
    pass


async def _send_413(send: Send) -> None:
    import json

    body = json.dumps(
        error_body("payload_too_large", f"Request exceeds {settings.max_upload_mb} MB")
    ).encode()
    await send(
        {
            "type": "http.response.start",
            "status": 413,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})
