# Load test of the conversion queue (M5)

## What is tested

Office conversion is the only slow, resource-hungry path: each request starts a LibreOffice process. The API runs
`PDFSTUDIO_MAX_CONCURRENT_CONVERSIONS` (2) at once, lets up to `PDFSTUDIO_MAX_PENDING_CONVERSIONS` (20) wait or run,
and answers `503 server_busy` with `Retry-After: 10` beyond that (DECISIONS D37). A request waits up to
`PDFSTUDIO_SYNC_JOB_LIMIT_S` (30 s) for its result, then gets `202` and a job to poll.

Two layers of tests:

1. **Queue behaviour** (`apps/api/tests/test_load.py`, every CI run). A stand-in converter records how many copies run
   at once and which profile each got. Checks: a burst of 16 never runs more than 2 converters and every job gets its
   own LibreOffice profile; a full queue answers 503 with `Retry-After`, deletes the refused uploads, and accepts work
   again once it drains; polling 10 running jobs works; no temp directories are left behind.
2. **Real conversions** (`scripts/load_test.py`). Sends conversions of the office fixtures (docx, docx with tables
   and images, odt, xlsx, pptx, in turn) from many parallel clients, follows 202 job polling, retries 503 after
   `Retry-After`, and checks every result is a PDF. It fails if any conversion fails. CI runs it in the docker job
   through nginx (40 requests, 12 clients) and keeps `load-test.json` in the `hardening-reports` artifact.

Run it yourself against a running app:

```
make load-test                                   # 24 requests, 8 clients, http://localhost:8080
python3 scripts/load_test.py --requests 60 --concurrency 30 --base-url http://localhost:8080 --json
```

## Results

Build sandbox (4 CPUs, LibreOffice 24.2 on Ubuntu, API run directly with uvicorn, default settings), 2026-12-06:

| Requests | Clients | Failed | Wall time | Throughput | p50 | p95 | Max | 503 retries |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 24 | 8 | 0 | 5.0 s | 289 / min | 1.6 s | 1.7 s | 1.7 s | 0 |
| 60 | 30 | 0 | 12.9 s | 279 / min | 4.2 s | 12.1 s | 12.9 s | 20 |

After both runs: no `pdfstudio-job-*` directories left and no `soffice` processes running.

CI (GitHub-hosted runner, the Docker images with LibreOffice 7.4 from Debian 12, through nginx), 2026-12-06:

| Requests | Clients | Failed | Wall time | Throughput | p50 | p95 | Max | 503 retries |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 40 | 12 | 0 | 20.4 s | 118 / min | 6.0 s | 6.1 s | 6.3 s | 0 |

Every CI run repeats this and keeps `load-test.json` in the `hardening-reports` artifact.

## Reading the numbers

- Throughput is set by `MAX_CONCURRENT_CONVERSIONS`; more parallel clients only make requests wait longer. With 2
  workers, small documents convert at roughly 4 to 5 per second; a large spreadsheet or presentation takes seconds
  each.
- With 30 clients, 20 requests were refused once with `503` and succeeded on retry, which is the intended
  back-pressure: the API never held more than 20 uploads at a time.
- To serve more people, raise `PDFSTUDIO_MAX_CONCURRENT_CONVERSIONS` to about the number of CPU cores (each
  LibreOffice process needs a few hundred MB of memory), and raise `PDFSTUDIO_MAX_PENDING_CONVERSIONS` only if
  `/tmp` has room for that many uploads (50 MB each at most; the Docker setup gives `/tmp` 2 GB).
