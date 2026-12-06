"""HTTP endpoints for office conversion (spec F2) and job polling."""

from __future__ import annotations

import asyncio
import shutil
import tempfile
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, File, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response

from ..errors import ApiError
from ..jobs import Job, jobs
from ..responses import pdf_response
from ..settings import settings
from ..uploads import save_upload
from .detect import detect, extension_of
from .pipeline import run_conversion

router = APIRouter(tags=["convert"])

PDF_OR_JOB = {
    200: {"content": {"application/pdf": {}}, "description": "The converted PDF"},
    202: {"description": "Still converting; poll status_url"},
}


def _job_body(job: Job) -> dict[str, object]:
    body: dict[str, object] = {
        "job_id": job.id,
        "status": job.status,
        "status_url": f"/api/v1/jobs/{job.id}",
    }
    if job.status == "done":
        body["result_url"] = f"/api/v1/jobs/{job.id}/result"
    if job.error is not None:
        body["error"] = {"code": job.error.code, "message": job.error.message}
    return body


@router.post("/pdf/convert/office", responses=PDF_OR_JOB)  # type: ignore[arg-type]
async def convert_office(
    file: Annotated[UploadFile, File(description="Office document")],
) -> Response:
    work = Path(tempfile.mkdtemp(prefix="pdfstudio-job-"))
    try:
        ext = extension_of(file.filename)
        src = await save_upload(file, work, 0, [settings.max_upload_bytes])
        det = await run_in_threadpool(detect, src, file.filename)
        # LibreOffice picks its import filter from the extension, so name the copy by detected kind.
        named = src.with_name(f"input.{ext if ext else det.kind}")
        src.rename(named)
    except BaseException:
        shutil.rmtree(work, ignore_errors=True)
        raise
    try:
        job = jobs.submit(lambda: run_conversion(work, named, det))
    except ApiError:
        shutil.rmtree(work, ignore_errors=True)
        raise
    assert job.future is not None  # noqa: S101
    done, _ = await asyncio.wait(
        {asyncio.wrap_future(job.future)}, timeout=settings.sync_job_limit_s
    )
    if done:
        jobs.discard(job.id)
        if job.error is not None:
            raise job.error
        assert job.result is not None  # noqa: S101
        return pdf_response(
            job.result.data, job.result.warnings, job.result.filename, validated=True
        )
    return JSONResponse(status_code=202, content=_job_body(job))


@router.get("/jobs/{job_id}")
def job_status(job_id: str) -> dict[str, object]:
    return _job_body(jobs.get(job_id))


@router.get("/jobs/{job_id}/result", responses={200: {"content": {"application/pdf": {}}}})
def job_result(job_id: str) -> Response:
    job = jobs.get(job_id)
    if job.status == "failed" and job.error is not None:
        jobs.discard(job_id)
        raise job.error
    if job.status != "done" or job.result is None:
        raise ApiError(409, "job_not_ready", "The job has not finished yet")
    jobs.discard(job_id)
    return pdf_response(job.result.data, job.result.warnings, job.result.filename, validated=True)
