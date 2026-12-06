# PDF Studio

A web app for creating, converting and editing PDFs, built only on open standards and permissively licensed components.
`spec.yaml` is the source of truth; `CLAUDE.md` holds the working rules; `DECISIONS.md` records open questions.

**Status:** phase 1 complete (M0 to M5): creating PDFs (blank, text/Markdown/HTML, images), converting office
documents, editing PDFs (edit API and the editor), a Word add-in, and hardening (security tests, a load-tested
conversion queue, end-to-end tests, a license audit of the images). See [SECURITY.md](SECURITY.md) before running it
anywhere other than your own computer.

## Layout

```
apps/api/            FastAPI service (Python 3.12, uv)
  pdfstudio/create/  M1
  pdfstudio/convert/ M2
  pdfstudio/edit/    M3 (edit engine)
apps/web/            React + Vite + TypeScript UI (src/edit/ is the M4 editor, e2e/ the Playwright tests)
apps/word-addin/     Word task pane add-in (TypeScript, Office.js); see "Use in Word"
tests/               repo-level tests (tooling); fixtures/ for M1+ sample files
scripts/             license generator and policy, image audit, banned-name check, load test, word-addin/ installers
docs/                load-test results, license audit
```

## Run

```
docker compose up --build      # http://localhost:8080, API health at /api/v1/health
```

Local development needs [uv](https://docs.astral.sh/uv/) and Node 22+:

```
make install
cd apps/api && uv run uvicorn pdfstudio.main:app --reload   # :8000
cd apps/web && npm run dev                                   # :5173, proxies /api to :8000
```

## Use in Word (Windows)

A PDF Studio button on Word's Home tab opens a panel that converts the open document to PDF with PDF Studio running
on your computer. Nothing is uploaded anywhere else. Needs desktop Word (Microsoft 365 or Office 2021+) on Windows,
Docker Desktop, and Git. It uses the Office converter (M2).

1. Clone the repository, open PowerShell in the folder, and run:
   ```
   powershell -ExecutionPolicy Bypass -File scripts\word-addin\install.ps1
   ```
   This starts PDF Studio with `docker compose --profile word up`, trusts a certificate that only works for
   `localhost` (Windows asks you to confirm; choose Yes), and registers the add-in with Word for your user.
2. Close and reopen Word. Choose **Home > PDF Studio**. If the button is missing, choose **Home > Add-ins >
   More Add-ins > My Add-ins > Developer Add-ins > PDF Studio**.
3. In the panel, choose **Convert to PDF**. Then choose **Save**, or **Open in PDF Studio to edit** to open the PDF in
   PDF Studio's editor in your browser.

PDF Studio must be running in Docker Desktop while you use the panel. To remove the add-in, close Word and run
`scripts\word-addin\uninstall.ps1`.

If your Word does not offer Developer Add-ins, use a shared folder catalog instead: share a folder holding
`apps/word-addin/manifest.xml`, add it under **File > Options > Trust Center > Trust Center Settings > Trusted Add-in
Catalogs**, then pick PDF Studio under **My Add-ins > Shared Folder**.

## Checks

| Command | What it does |
|---|---|
| `make lint` | ruff + mypy (API), ESLint + tsc (web), banned-name check, license file up to date |
| `make test` | pytest (API), Vitest (web), tooling tests |
| `make validate-pdfjs` | Generate sample PDFs and open each with pdf.js; any warning fails |
| `make licenses` | Regenerate `THIRD_PARTY_LICENSES.md`; fails on a policy violation |
| `make e2e` | Playwright end-to-end tests (create, convert, edit, Word panel) with screenshot comparison |
| `make load-test` | Send 24 conversions from 8 clients to a running app and report timings (`BASE_URL=...`) |

CI (`.github/workflows/ci.yml`) runs all of the above. Its docker job also builds the images, starts them (with the
Word panel), checks the security headers, lists every package inside the images against the license policy
(`scripts/image_audit.py`), runs the load test with real LibreOffice, and runs the end-to-end tests against the
containers. Reports are kept as the `hardening-reports` artifact.

To update screenshot baselines after an intended visual change, delete the file in `apps/web/e2e/__snapshots__/` and
run `make e2e` once; check the new image before committing it.

## API

Base path `/api/v1`. Interactive reference at `/api/v1/docs` (OpenAPI JSON at `/api/v1/openapi.json`).
Errors are JSON `{"error": {"code", "message", "details?"}}`. PDF responses carry an `X-Warnings` header (JSON array)
when something was changed or skipped.

Common error codes: `invalid_request` (422), `payload_too_large` (413), `unsupported_media_type` (415, decided by the
file's content), `too_many_pages` and `corrupt_file` (422), `password_required` / `invalid_password` / `unsupported_encryption` (422),
`edit_not_permitted` (403), `stale_object_id` (409),
`conversion_timeout` and `conversion_failed` (422), `server_busy` (503 with `Retry-After`; too many conversions waiting),
`internal_error` (500, no details).

| Endpoint | Body |
|---|---|
| `GET /health` | |
| `POST /pdf/create/blank` | JSON `{page_size: A4\|Letter\|Legal\|custom, width_mm?, height_mm?, orientation, pages: 1-500}` |
| `POST /pdf/create/from-text` | JSON `{format: plain\|markdown\|html, content, font?, font_size?, margins_mm?, title?, page_size, ...}` |
| `POST /pdf/convert/office` | multipart `file`: .docx .doc .odt .rtf .txt .xlsx .ods .pptx .odp. 200 with the PDF, or 202 with a job to poll |
| `GET /jobs/{id}` / `GET /jobs/{id}/result` | Job status, then the PDF (handed out once) |
| `POST /pdf/create/from-images` | multipart `files` (JPEG/PNG/TIFF, repeatable), `fit`, `page_size` (`image` or a named size), `orientation` |
| `POST /pdf/edit/inspect` | multipart `file`, `password?`. JSON: pages (size, rotation, text runs with id/bbox/font/size, images, other objects, annotations), form fields, encryption, metadata, bookmark count |
| `POST /pdf/edit/apply` | multipart `file`, `operations` (JSON array), `attachments?` (repeatable), `password?`. The edited PDF, or a ZIP when the last operation is `split` |
| `POST /pdf/edit/render` | multipart `file`, `page` (1-based), `scale` (0.1 to 4), `password?`. PNG |
| `POST /documents` / `GET /documents/{id}` | Hand a PDF to the editor: returns `{id, url, edit_path: "/edit?doc=<id>", expires_in_s}`; the PDF can be fetched until it expires (1 hour) |

#### Edit operations

Applied in order and atomically: if one fails, nothing is returned except an error whose `details` hold
`operation_index` and `op`. Pages are 1-based. A file ref is a 0-based index into `attachments`. Coordinates are PDF
points from the bottom-left of the page. Object ids come from inspect (`p{page}-o{index}-{fingerprint}`).

| Operation | Arguments |
|---|---|
| `rotate_pages` | `pages`, `degrees` (90, 180, 270; added to the current rotation) |
| `delete_pages` / `extract_pages` | `pages` (extract keeps those pages in the given order) |
| `reorder_pages` | `order`: every page exactly once |
| `insert_pages` | `at` (position of the first new page; page count + 1 appends), `source` (`"blank"` or file ref), `pages?` |
| `merge` | `files` (file refs), `order?` (0 is the document being edited, 1..n are `files`) |
| `split` | `ranges` like `"1-3"`, `"4"`; must be last; returns a ZIP of `part-001.pdf`... |
| `add_text` | `page, x, y, text, font?, size?, color? (#RRGGBB), rotation?`; `\n` starts a new line |
| `add_image` | `page, x, y, width, height, image` (file ref: JPEG, PNG or TIFF) |
| `add_shape` | `page, kind (rect, ellipse, line), x, y, w, h, stroke?, fill?, width?` (a line runs from x,y to x+w,y+h) |
| `add_highlight` | `page, quads` (8 numbers each: top-left, top-right, bottom-left, bottom-right), `color?` |
| `add_note` | `page, x, y, text` (x, y is the bottom-left of the note icon) |
| `replace_text` | `page, object_id, new_text, font?, size?` |
| `delete_object` / `move_object` | `page, object_id` (+ `dx, dy`) |
| `set_metadata` | `title?, author?, subject?, keywords?` |
| `watermark` | `text, opacity?, rotation?, pages?` |
| `set_password` | `user?, owner?, permissions?` (print, print_high_quality, modify, copy, annotate, fill_forms, accessibility, assemble); AES-256 |

Interactive docs: `/api/v1/docs`.

### Editor (web app)

Open the Edit workspace (or `/edit`), drop a PDF, and edit. Each change is applied by the API and shown at once; Undo
and Redo step between versions. Left: page organizer (rotate, delete, move, drag to reorder, insert blank or another
PDF, append, download selected pages, split into a ZIP). Centre: the page, with Select, Text, Image, Box, Oval, Line,
Marker and Note tools. Right: properties for the selection or tool, document properties and watermark. Download as is,
or with a password.

| Keys | Action |
|---|---|
| Ctrl/Cmd+Z, Ctrl/Cmd+Shift+Z or Ctrl+Y | Undo, redo |
| Ctrl/Cmd + / − / 0 | Zoom in, out, fit width |
| V T I R O L M N | Select, Text, Image, Box, Oval, Line, Marker, Note |
| Arrows (Shift for 10 pt), Delete, Escape | Nudge, delete, deselect the selected object |
| PageUp / PageDown | Previous / next page |
| In the page list: arrows, Shift+arrows, Alt+arrows, Delete, Ctrl/Cmd+A | Move, extend selection, move pages, delete pages, select all |

`/edit?doc=<id>` opens a document handed over with `POST /api/v1/documents` (used by the Word add-in).

### Known limits and fidelity caveats
- Text layout is left-to-right only; complex scripts (Arabic, Indic shaping) are not shaped in phase 1.
- CJK text uses Simplified Chinese glyph forms for all Han characters (DECISIONS.md D11).
- HTML is a small safe subset; no CSS, no remote images (D14).
- Office conversion uses LibreOffice. Layout can shift where fonts are substituted (reported in `X-Warnings`);
  SmartArt, some charts and form controls may differ from the original; spreadsheets print per sheet using their own
  print settings; embedded audio and video are dropped. Password-protected files are refused. Macros never run.
- The API keeps conversion jobs in memory, so run it as a single process. It runs 2 conversions at a time and lets
  20 wait; beyond that it answers `503 server_busy` with `Retry-After` (see `docs/load-test.md`).
- The editor's on-screen preview (pdf.js) draws fonts that are not embedded in the PDF with a browser font, so it can
  look slightly different from the downloaded file; the download is always the server's result.
- The editor keeps up to 30 versions for undo in browser memory; very large files use a lot of it.
- Editing changes one text run at a time; paragraphs do not reflow. When the original font is not embedded or lacks
  characters of the new text, the new text uses an open font (Liberation Sans, Serif or Mono by the original's name) and
  `X-Warnings` says so. Overlays and deleted objects are **not** secure redaction: removed text may remain elsewhere in
  the file (for example in form XObjects or metadata).
- Scanned pages have no editable text (OCR is phase 2). Text inside form XObjects is listed as one `form` object, not
  as text runs.
- Edited output of an encrypted input is not encrypted unless the operations include `set_password` (a warning says so).

## Configuration

API settings come from `PDFSTUDIO_*` environment variables: `MAX_UPLOAD_MB` (50), `MAX_PAGES` (500),
`MAX_IMAGE_PIXELS` (150M), `CONVERT_TIMEOUT_S` (60), `SYNC_JOB_LIMIT_S` (30), `MAX_CONCURRENT_CONVERSIONS` (2),
`MAX_PENDING_CONVERSIONS` (20), `JOB_TTL_S` (900), `HANDOFF_TTL_S` (3600),
`MAX_HANDOFF_DOCUMENTS` (50), `SOFFICE_PATH` (`soffice`), `CORS_ORIGINS`,
`FONT_DIRS`, `FONT_CACHE_DIR`.

Tests need `qpdf` and the fonts on the host: `apt-get install qpdf fonts-noto-core fonts-noto-cjk fonts-liberation2 fonts-dejavu-core fonts-crosextra-carlito fonts-crosextra-caladea libreoffice-core libreoffice-writer libreoffice-calc libreoffice-impress`.
Office fixtures are regenerated with `tests/fixtures/office/generate_fixtures.py`, PDF fixtures with
`tests/fixtures/pdf/generate_fixtures.py`.

## Licensing

Run `make licenses` after any dependency change. The policy lives in `scripts/license_policy.json`;
system components (LibreOffice, fonts, qpdf, nginx) are listed in `scripts/system_components.json`. CI also audits the
packages actually installed in the images; the latest audit is summarised in [docs/license-audit.md](docs/license-audit.md).
Patent review by counsel is required before any commercial release.
