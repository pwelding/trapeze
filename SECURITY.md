# Security

PDF Studio is built for one person on their own computer, or a small trusted group on a private network (spec
assumption: no accounts in phase 1). It treats every uploaded file as hostile, because PDFs and office documents are
complex formats that attackers use to deliver exploits. This page lists what protects you, what the tests prove, and
what you must add yourself if you run it anywhere less trusted.

## Do not expose it to the internet as it is

There is no sign-in, no rate limit per user and no audit log. Anyone who can reach port 8080 can use every feature and
can open any handed-off document whose link they hold. If you need remote access, put it behind a reverse proxy that
adds authentication and TLS, or use a VPN. The Word add-in's HTTPS server listens on `127.0.0.1` only.

## How uploads are handled

| Risk | Control | Tested by |
|---|---|---|
| Huge uploads fill memory or disk | Every request body is capped at `PDFSTUDIO_MAX_UPLOAD_MB` (50 MB) while it streams, before parsing; nginx caps it too | `test_security.py::test_oversize_rejected` (every upload endpoint), `test_uploads.py` |
| A file pretends to be another type | Type is decided by magic bytes, never by name or `Content-Type`; office files are also checked inside the zip | `test_security.py::test_wrong_magic_bytes_rejected`, `test_convert.py::test_wrong_type_rejected` |
| File names with `../`, quotes or control characters | Client file names are never used as paths or in response headers; uploads are stored under generated names in a private temp dir | `test_security.py::test_hostile_file_names_are_never_used` |
| Leftover files | Each job has its own temp dir, deleted on success, failure, refusal and timeout | `test_security.py::test_temp_files_removed_after_success_and_failure`, `test_load.py` |
| Zip bombs, decompression bombs | Office zips are checked for entry count and uncompressed size; images over 150 M pixels are refused before decoding; page renders are capped at 40 M pixels | `test_convert.py::test_zip_bomb_rejected`, `test_create_images.py` |
| Very long documents | `PDFSTUDIO_MAX_PAGES` (500) on every input and output | `test_create_text.py`, `test_edit_open.py` |
| Malicious office documents | LibreOffice runs as a separate process with a fresh profile per job, macros disabled, links not followed, no network (internal Docker network), a hard timeout (60 s) that kills the whole process group | `test_convert.py` (macros, links, timeout kill, profile lock-down, concurrency) |
| A flood of conversions | At most 2 conversions run at once; at most 20 may wait. More get `503 server_busy` with `Retry-After` and their upload is deleted at once | `test_load.py`, `scripts/load_test.py` in CI |
| Shell injection | No shell is ever used; external programs get argument lists | code review; `test_convert.py::test_profile_and_command_are_locked_down` |
| Hostile PDF structure | PDFs are opened with pikepdf/qpdf (repairing what it can) and PDFium, serialised under one lock; every PDF the API returns is checked with `qpdf --check` and a PDFium render | `test_edit_open.py`, `test_validate.py` |
| Guessing someone's document | Hand-off ids are random 128-bit tokens; job ids are random UUIDs; ids are never used as paths | `test_security.py::test_ids_cannot_reach_other_files`, `test_handoff_ids_are_unguessable` |
| Error messages leak paths or internals | Unexpected errors return a fixed `internal_error` body | `test_security.py::test_internal_errors_leak_nothing` |

## Browser protections

- **API responses** carry `Content-Security-Policy: default-src 'none'`, `X-Content-Type-Options: nosniff`,
  `Cache-Control: no-store`, `Referrer-Policy: no-referrer` and `Cross-Origin-Resource-Policy: same-origin`, so a
  returned file can never run as a web page and documents are not kept in shared caches. The interactive API docs page
  (`/api/v1/docs`) has no CSP because it loads its own scripts.
- **The web app** (nginx) sends a strict CSP: scripts, workers, fonts and API calls only from its own origin, no
  framing (`frame-ancestors 'none'`), no plugins. The end-to-end tests run under the same headers and fail on any CSP
  violation.
- **CORS** allows only the origins in `PDFSTUDIO_CORS_ORIGINS` (default: the Vite dev server). The web app and the
  Word panel reach the API through their own proxies, on the same origin.
- **The Word panel** has its own CSP that allows Microsoft's Office JavaScript API, which Word requires (DECISIONS W1).
- pdf.js in the editor runs with document scripts disabled (its default): JavaScript inside a PDF never runs.

## Known gaps

- Overlays and deleted objects are not secure redaction (see README "Known limits").
- Edited copies of encrypted files are saved unencrypted unless you choose "Download with password…".
- Job results and handed-off documents are kept in the API's memory and temp storage for up to 15 minutes and 1 hour.
- Patent and legal review are still required before any commercial release.

## Reporting a problem

Open a private security advisory on the GitHub repository, or contact the maintainer directly. Please do not file
public issues for vulnerabilities.
