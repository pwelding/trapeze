"""Load test of the office conversion queue against a running PDF Studio.

Sends N conversions from C parallel clients, follows 202 job polling, retries 503 server_busy
after Retry-After, and checks every result is a PDF. Prints a summary (and JSON with --json).
Exits 1 if any conversion failed, so CI can run it as a check.

    python scripts/load_test.py --base-url http://localhost:8080 --requests 24 --concurrency 8

Standard library only, so it runs anywhere Python 3.11+ does.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path

FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "office"
DEFAULT_FILES = [
    "simple.docx",
    "tables-images.docx",
    "report.odt",
    "budget.xlsx",
    "slides.pptx",
]


@dataclass
class Outcome:
    file: str
    ok: bool
    seconds: float
    status: int
    went_async: bool = False
    busy_retries: int = 0
    error: str = ""


@dataclass
class Summary:
    requests: int
    concurrency: int
    ok: int
    failed: int
    wall_s: float
    throughput_per_min: float
    p50_s: float
    p95_s: float
    max_s: float
    went_async: int
    busy_retries: int
    errors: list[str] = field(default_factory=list)


def _multipart(name: str, data: bytes) -> tuple[bytes, str]:
    boundary = uuid.uuid4().hex
    head = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
        "Content-Type: application/octet-stream\r\n\r\n"
    ).encode()
    return head + data + f"\r\n--{boundary}--\r\n".encode(), boundary


def _request(
    url: str, body: bytes | None = None, ctype: str | None = None, timeout: float = 180
):
    req = urllib.request.Request(
        url, data=body, method="POST" if body is not None else "GET"
    )
    if ctype:
        req.add_header("Content-Type", ctype)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            return res.status, dict(res.headers), res.read()
    except urllib.error.HTTPError as err:
        return err.code, dict(err.headers), err.read()


def convert_one(base: str, path: Path, max_busy_retries: int = 30) -> Outcome:
    started = time.monotonic()
    body, boundary = _multipart(path.name, path.read_bytes())
    retries = 0
    while True:
        status, headers, data = _request(
            f"{base}/api/v1/pdf/convert/office",
            body,
            f"multipart/form-data; boundary={boundary}",
        )
        if status != 503 or retries >= max_busy_retries:
            break
        retries += 1
        time.sleep(float(headers.get("Retry-After", "5")))
    went_async = status == 202
    if went_async:
        job = json.loads(data)
        while True:
            time.sleep(0.5)
            _, _, raw = _request(base + job["status_url"])
            info = json.loads(raw)
            if info["status"] in ("done", "failed"):
                break
        status, _, data = _request(base + job["status_url"] + "/result")
    elapsed = time.monotonic() - started
    ok = status == 200 and data.startswith(b"%PDF-")
    error = "" if ok else f"{path.name}: HTTP {status} {data[:200]!r}"
    return Outcome(path.name, ok, elapsed, status, went_async, retries, error)


def run(base: str, files: list[Path], requests: int, concurrency: int) -> Summary:
    work = [files[i % len(files)] for i in range(requests)]
    started = time.monotonic()
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        outcomes = list(pool.map(lambda p: convert_one(base, p), work))
    wall = time.monotonic() - started
    times = sorted(o.seconds for o in outcomes)
    p95 = times[min(len(times) - 1, round(0.95 * (len(times) - 1)))]
    ok = sum(o.ok for o in outcomes)
    return Summary(
        requests=requests,
        concurrency=concurrency,
        ok=ok,
        failed=requests - ok,
        wall_s=round(wall, 2),
        throughput_per_min=round(ok / wall * 60, 1),
        p50_s=round(statistics.median(times), 2),
        p95_s=round(p95, 2),
        max_s=round(times[-1], 2),
        went_async=sum(o.went_async for o in outcomes),
        busy_retries=sum(o.busy_retries for o in outcomes),
        errors=[o.error for o in outcomes if not o.ok],
    )


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--base-url", default="http://localhost:8080")
    ap.add_argument("--requests", type=int, default=24)
    ap.add_argument("--concurrency", type=int, default=8)
    ap.add_argument(
        "--files",
        nargs="*",
        default=DEFAULT_FILES,
        help="names in tests/fixtures/office",
    )
    ap.add_argument("--json", action="store_true", help="print the summary as JSON")
    args = ap.parse_args()
    files = [FIXTURES / f for f in args.files]
    summary = run(args.base_url.rstrip("/"), files, args.requests, args.concurrency)
    if args.json:
        print(json.dumps(asdict(summary), indent=2))
    else:
        for key, value in asdict(summary).items():
            if key != "errors":
                print(f"{key:>20}: {value}")
        for err in summary.errors:
            print("ERROR", err)
    return 0 if summary.failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
