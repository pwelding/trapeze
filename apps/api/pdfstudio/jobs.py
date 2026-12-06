"""In-process job queue for work that may outlast a synchronous request.

Conversions run on a bounded thread pool. A request waits up to settings.sync_job_limit_s;
if the job is not done by then it gets 202 and a job id to poll at GET /jobs/{id}.
Jobs live in memory, so the API must run as a single process (one uvicorn worker).
At most settings.max_pending_conversions jobs may be queued or running; beyond that, submit
refuses with 503 server_busy so a burst cannot fill the disk with waiting uploads.
"""

from __future__ import annotations

import threading
import time
import uuid
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Literal

from .errors import ApiError
from .settings import settings

Status = Literal["queued", "running", "done", "failed"]


@dataclass
class JobResult:
    data: bytes
    warnings: list[str]
    filename: str


@dataclass
class Job:
    id: str
    created: float = field(default_factory=time.monotonic)
    status: Status = "queued"
    result: JobResult | None = None
    error: ApiError | None = None
    future: Future[None] | None = None


class JobManager:
    def __init__(self, workers: int) -> None:
        self._pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="convert")
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()
        self._pending = 0

    @property
    def pending(self) -> int:
        """Jobs queued or running."""
        with self._lock:
            return self._pending

    def submit(self, fn: Callable[[], JobResult]) -> Job:
        """Queue fn. Raises 503 server_busy when the queue is full; the caller cleans up."""
        self._expire()
        job = Job(uuid.uuid4().hex)

        def run() -> None:
            job.status = "running"
            try:
                job.result = fn()
                job.status = "done"
            except ApiError as exc:
                job.error = exc
                job.status = "failed"
            except Exception:
                job.error = ApiError(500, "internal_error", "Conversion failed unexpectedly")
                job.status = "failed"
            finally:
                with self._lock:
                    self._pending -= 1

        with self._lock:
            if self._pending >= settings.max_pending_conversions:
                raise ApiError(
                    503,
                    "server_busy",
                    "Too many conversions are waiting; try again shortly",
                    headers={"Retry-After": "10"},
                )
            self._pending += 1
            self._jobs[job.id] = job
        job.future = self._pool.submit(run)
        return job

    def get(self, job_id: str) -> Job:
        self._expire()
        with self._lock:
            job = self._jobs.get(job_id)
        if job is None:
            raise ApiError(404, "job_not_found", "No such job (it may have expired)")
        return job

    def discard(self, job_id: str) -> None:
        with self._lock:
            self._jobs.pop(job_id, None)

    def _expire(self) -> None:
        cutoff = time.monotonic() - settings.job_ttl_s
        with self._lock:
            for jid in [
                j.id
                for j in self._jobs.values()
                if j.created < cutoff and j.status in ("done", "failed")
            ]:
                del self._jobs[jid]


jobs = JobManager(settings.max_concurrent_conversions)
