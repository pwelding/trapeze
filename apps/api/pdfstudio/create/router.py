"""HTTP endpoints for PDF creation (spec F1)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, File, Form, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response

from ..errors import ApiError
from ..responses import pdf_response
from ..settings import settings
from ..uploads import job_workspace, save_upload
from .blank import BlankRequest, create_blank
from .images import Fit, ImageOrientation, ImagePageSize, create_from_images
from .text import TextRequest, create_from_text

router = APIRouter(prefix="/pdf/create", tags=["create"])

PDF_RESPONSE = {200: {"content": {"application/pdf": {}}, "description": "The created PDF"}}


@router.post("/blank", responses=PDF_RESPONSE)  # type: ignore[arg-type]
def blank(req: BlankRequest) -> Response:
    if req.pages > settings.max_pages:
        raise ApiError(422, "too_many_pages", f"pages must be at most {settings.max_pages}")
    return pdf_response(create_blank(req), [], "blank.pdf")


@router.post("/from-text", responses=PDF_RESPONSE)  # type: ignore[arg-type]
def from_text(req: TextRequest) -> Response:
    data, warnings = create_from_text(req)
    return pdf_response(data, warnings, "document.pdf")


@router.post("/from-images", responses=PDF_RESPONSE)  # type: ignore[arg-type]
async def from_images(
    files: Annotated[list[UploadFile], File(description="JPEG, PNG or TIFF images, one or more")],
    fit: Annotated[Fit, Form()] = "fit",
    page_size: Annotated[ImagePageSize, Form()] = "image",
    orientation: Annotated[ImageOrientation, Form()] = "auto",
) -> Response:
    if len(files) > settings.max_pages:
        raise ApiError(422, "too_many_pages", f"At most {settings.max_pages} files")
    with job_workspace() as work:
        budget = [settings.max_upload_bytes]
        paths = []
        for i, upload in enumerate(files):
            path = await save_upload(upload, work, i, budget)
            paths.append((path, f"Image {i + 1}"))
        data, warnings = await run_in_threadpool(
            create_from_images, paths, fit, page_size, orientation
        )
    return await run_in_threadpool(pdf_response, data, warnings, "images.pdf")
