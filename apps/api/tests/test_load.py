"""M5 load tests of the conversion queue, with a stand-in converter.

A small script plays LibreOffice: it records how many copies run at once and which profile
directory each one got, waits a little, then writes a known PDF. That makes the queue's
behaviour under a burst measurable and fast, without depending on LibreOffice's speed.
The real converter under load is exercised by scripts/load_test.py against the running app
(CI docker job); see docs/load-test.md.
"""

from __future__ import annotations

import json
import stat
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from pdfstudio.jobs import jobs
from pdfstudio.settings import settings
from tests.editkit import FIXTURES as PDF_FIXTURES
from tests.office import FIXTURES, post_file

DOCX = (FIXTURES / "simple.docx").read_bytes()

FAKE = """#!{python}
import os, shutil, sys, time
log = {log!r}
args = sys.argv[1:]
profile = next(a for a in args if a.startswith("-env:UserInstallation="))
outdir = args[args.index("--outdir") + 1]
me = os.path.join(log, "running-%d" % os.getpid())
open(me, "w").close()
running = len([n for n in os.listdir(log) if n.startswith("running-")])
with open(os.path.join(log, "events"), "a") as fh:
    fh.write("%d %s\\n" % (running, profile))
time.sleep({delay})
shutil.copy({pdf!r}, os.path.join(outdir, "input.pdf"))
os.remove(me)
"""


@pytest.fixture
def fake_soffice(tmp_path, monkeypatch):
    def make(delay: float) -> Path:
        log = tmp_path / "log"
        log.mkdir(exist_ok=True)
        script = tmp_path / "soffice"
        script.write_text(
            FAKE.format(
                python=sys.executable,
                log=str(log),
                delay=delay,
                pdf=str(PDF_FIXTURES / "simple.pdf"),
            )
        )
        script.chmod(script.stat().st_mode | stat.S_IEXEC)
        monkeypatch.setattr(settings, "soffice_path", str(script))
        return log / "events"

    return make


def _events(path: Path) -> list[tuple[int, str]]:
    rows = [line.split(" ", 1) for line in path.read_text().splitlines()]
    return [(int(n), p) for n, p in rows]


def _job_dirs() -> set[Path]:
    return set(Path(tempfile.gettempdir()).glob("pdfstudio-job-*"))


def _wait_idle(timeout: float = 30) -> None:
    end = time.monotonic() + timeout
    while jobs.pending and time.monotonic() < end:
        time.sleep(0.05)
    assert jobs.pending == 0


def test_burst_is_queued_within_the_worker_limit(client, fake_soffice) -> None:
    events = fake_soffice(delay=0.3)
    burst = 16
    before = _job_dirs()
    started = time.monotonic()
    with ThreadPoolExecutor(max_workers=burst) as pool:
        results = list(pool.map(lambda _: post_file(client, "simple.docx", DOCX), range(burst)))
    elapsed = time.monotonic() - started

    assert [r.status_code for r in results] == [200] * burst
    assert all(r.content.startswith(b"%PDF-") for r in results)
    seen = _events(events)
    assert len(seen) == burst
    workers = settings.max_concurrent_conversions
    assert max(n for n, _ in seen) <= workers  # never more converters than workers
    assert len({p for _, p in seen}) == burst  # a fresh profile for every job
    # The burst is served by `workers` converters in turn, not all at once.
    assert elapsed >= burst * 0.3 / workers * 0.9
    _wait_idle()
    assert _job_dirs() == before


def test_full_queue_answers_503_and_recovers(client, fake_soffice, monkeypatch) -> None:
    fake_soffice(delay=1.0)
    monkeypatch.setattr(settings, "max_pending_conversions", 3)
    monkeypatch.setattr(settings, "sync_job_limit_s", 0)  # answer 202 at once
    before = _job_dirs()

    first = [post_file(client, "simple.docx", DOCX) for _ in range(3)]
    assert [r.status_code for r in first] == [202] * 3
    refused = [post_file(client, "simple.docx", DOCX) for _ in range(3)]
    for r in refused:
        assert r.status_code == 503
        assert r.json()["error"]["code"] == "server_busy"
        assert r.headers["retry-after"] == "10"

    for r in first:
        url = r.json()["status_url"]
        for _ in range(200):
            status = client.get(url).json()
            if status["status"] in ("done", "failed"):
                break
            time.sleep(0.05)
        assert status["status"] == "done", status
        assert client.get(status["result_url"]).content.startswith(b"%PDF-")
    _wait_idle()
    assert _job_dirs() == before  # refused uploads were not left on disk

    again = post_file(client, "simple.docx", DOCX)
    assert again.status_code == 202


def test_polling_many_jobs_while_they_run(client, fake_soffice, monkeypatch) -> None:
    fake_soffice(delay=0.2)
    monkeypatch.setattr(settings, "sync_job_limit_s", 0)
    ids = [post_file(client, "simple.docx", DOCX).json()["job_id"] for _ in range(10)]
    states: dict[str, str] = {}
    end = time.monotonic() + 30
    while len(states) < len(ids) and time.monotonic() < end:
        for jid in ids:
            body = client.get(f"/api/v1/jobs/{jid}").json()
            assert body["status"] in ("queued", "running", "done")
            if body["status"] == "done":
                states[jid] = json.dumps(body)
        time.sleep(0.05)
    assert len(states) == len(ids)
    for jid in ids:
        assert client.get(f"/api/v1/jobs/{jid}/result").status_code == 200
    _wait_idle()
