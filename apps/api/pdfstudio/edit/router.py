"""HTTP endpoints for the edit engine (spec F3): inspect, apply, render.

All three take the PDF as multipart `file` plus an optional `password`. apply also takes
`operations` (a JSON array) and `attachments` (files that operations refer to by index).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, File, Form, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from pydantic import ValidationError

from ..errors import ApiError
from ..responses import pdf_response
from ..settings import settings
from ..uploads import job_workspace, save_upload
from .engine import Engine, Output
from .inspect import inspect_source
from .models import operations_adapter
from .render import render_page
from .source import Source, load_source

router = APIRouter(prefix="/pdf/edit", tags=["edit"])

FileField = Annotated[UploadFile, File(description="The PDF")]
PasswordField = Annotated[str | None, Form(description="Password, if the PDF is encrypted")]


async def _load(work: Path, file: UploadFile, password: str | None, budget: list[int]) -> Source:
    path = await save_upload(file, work, 0, budget)
    return await run_in_threadpool(load_source, path, password)


@router.post("/inspect")
async def inspect(file: FileField, password: PasswordField = None) -> dict[str, Any]:
    with job_workspace() as work:
        src = await _load(work, file, password, [settings.max_upload_bytes])
        return await run_in_threadpool(inspect_source, src)


@router.post("/render", responses={200: {"content": {"image/png": {}}}})
async def render(
    file: FileField,
    page: Annotated[int, Form(ge=1)] = 1,
    scale: Annotated[float, Form()] = 1.0,
    password: PasswordField = None,
) -> Response:
    with job_workspace() as work:
        src = await _load(work, file, password, [settings.max_upload_bytes])
        png = await run_in_threadpool(render_page, src.data, page, scale)
    headers = {"X-Warnings": json.dumps(src.warnings)} if src.warnings else {}
    return Response(png, media_type="image/png", headers=headers)


def _parse_operations(raw: str) -> list[Any]:
    try:
        value = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ApiError(422, "invalid_operation", "operations must be a JSON array") from exc
    try:
        return operations_adapter.validate_python(value)
    except ValidationError as exc:
        first = exc.errors()[0]
        loc = first.get("loc", ())
        index = loc[0] if loc and isinstance(loc[0], int) else None
        op = (
            value[index].get("op") if index is not None and isinstance(value[index], dict) else None
        )
        # loc is (index, op tag, field, ...) for a field error inside an operation.
        where = ".".join(str(p) for p in loc[2:])
        if index is None:
            message = f"operations: {first['msg']}"
        else:
            message = f"Operation {index}: {first['msg']}" + (f" ({where})" if where else "")
        details = {
            "operation_index": index,
            "op": op,
            "errors": exc.errors(include_url=False, include_input=False, include_context=False),
        }
        raise ApiError(422, "invalid_operation", message, details) from exc


@router.post(
    "/apply",
    responses={
        200: {
            "content": {"application/pdf": {}, "application/zip": {}},
            "description": "The edited PDF, or a ZIP of PDFs when the last operation is split",
        }
    },
)
async def apply(
    file: FileField,
    operations: Annotated[str, Form(description="JSON array of edit operations")],
    attachments: Annotated[
        list[UploadFile] | None, File(description="Files referenced by index from operations")
    ] = None,
    password: PasswordField = None,
) -> Response:
    ops = _parse_operations(operations)
    with job_workspace() as work:
        budget = [settings.max_upload_bytes]
        src = await _load(work, file, password, budget)
        paths = [await save_upload(f, work, i + 1, budget) for i, f in enumerate(attachments or [])]
        out: Output = await run_in_threadpool(Engine(src, paths).apply, ops)
    if out.media_type == "application/pdf":
        return await run_in_threadpool(
            pdf_response, out.data, out.warnings, out.filename, False, out.password
        )
    headers = {"Content-Disposition": f'attachment; filename="{out.filename}"'}
    if out.warnings:
        headers["X-Warnings"] = json.dumps(out.warnings)
    return Response(out.data, media_type=out.media_type, headers=headers)
