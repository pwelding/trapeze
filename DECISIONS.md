# Decisions

Each entry: what was unclear, what was done, and whether it needs an answer. **Open** items need sign-off.

## D1. Banned-name check exempts spec.yaml and CLAUDE.md (Resolved: approved by Paul, 2026-12-05)
The rule bans three vendor words everywhere in the repo, but `spec.yaml` and `CLAUDE.md` must name them to state the rule.
`scripts/check_names.py` stores the words ROT13-encoded and exempts only those two files.

## D2. Dependency names count as "package names" (Done)
`@testing-library/jest-dom` pulls in a dev dependency whose npm scope is one of the banned words, which would put it in
`package-lock.json` and `THIRD_PARTY_LICENSES.md`. It was removed; tests use plain Vitest assertions instead.
The name check scans every tracked file, lockfiles included, so a future dependency like this fails CI.

## D3. Permissive licenses outside the spec's allow list (Resolved: approved by Paul, 2026-12-05)
Required components use licenses that are permissive but not on `constraints.license_policy.allowed`:

| Component | License | Why it is needed |
|---|---|---|
| Pillow (runtime) | MIT-CMU (an HPND variant; the spec says HPND) | listed in the spec stack |
| typing-extensions (runtime) | PSF-2.0 | required by FastAPI and Pydantic |
| Noto, Liberation fonts | OFL-1.1 | fonts mandated by the spec |
| DejaVu fonts | Bitstream-Vera | fonts mandated by the spec |
| CPython | Python-2.0 | runtime |
| Several dev-only npm packages | BlueOak-1.0.0, CC0-1.0, Python-2.0, CC-BY-4.0 | build and lint tooling only |

All of these are now in `allowed` in `scripts/license_policy.json`. Other permissive licenses that may appear later
(HPND, 0BSD, Unlicense, Zlib) sit in `allowed_pending_review` and show as **pending**; any runtime license outside both
lists fails CI, while dev-only ones fail only if forbidden.

## D4. LGPL treated as forbidden in all forms (Done, revisit if needed)
The spec forbids "LGPL-static-link". The policy forbids all LGPL for Python and npm dependencies, since nothing in phase 1
needs it. Note that the Debian LibreOffice packages in the API image bring OS libraries under various licenses
(including GPL/LGPL) as separate packages. `THIRD_PARTY_LICENSES.md` lists the top-level system components but does not
enumerate OS packages; the M5 license audit should add an image SBOM scan.

## D5. Health endpoint shape (Done)
`GET /api/v1/health` (under the spec's API base). It returns status, version, installed engine library versions, whether
LibreOffice is on PATH, and the upload/page limits. The error envelope `{error:{code,message,details?}}` is wired for
404/405/422/500 already.

## D6. PDF libraries installed in M0 (Done)
pikepdf, pypdfium2, reportlab and Pillow are installed now so the image, health check and license file reflect the real
stack. Frontend `pdfjs-dist` and `pdf-lib` are deferred to M4, where they are first used.

## D7. Serving and ports (Done)
`docker compose up` serves the built web app with nginx on http://localhost:8080, proxying `/api` to the API container.
`npm run dev` in `apps/web` uses Vite's proxy to `localhost:8000` for development. Python is pinned to 3.12.

## D8. ESLint 9 (Done, revisit)
`eslint-plugin-jsx-a11y` (used for the accessibility requirement) does not yet support ESLint 10, so ESLint is pinned to 9.

## D9. Docker image build not verified in the build sandbox (Resolved: CI builds and tests the images on every PR)
The sandbox where M0 was built cannot reach Debian mirrors from inside `docker build`, so the images were not built there.
`docker compose config` validates, and the API and web app were smoke-tested together outside Docker. The CI `docker`
job builds both images, starts them and checks `/api/v1/health` through nginx; the first CI run (or `make up` locally)
is the real check.

## D10. Repository (Resolved)
Home is `github.com/pwelding/trapeze`; Paul approved pushing M0 to `main` on 2026-12-05.

---

# M1: Create PDFs

## D11. CJK text uses a converted Noto Sans CJK (Done)
Debian's Noto Sans CJK has PostScript (CFF) outlines, which ReportLab cannot embed. The API converts the Simplified
Chinese face to TrueType outlines with fontTools (MIT) once, at Docker build time (about 30 s; cached in
`PDFSTUDIO_FONT_CACHE_DIR`). All CJK text uses that face, so Japanese and Korean text shows Simplified Chinese glyph
shapes for shared ideographs. Per-language CJK faces can be added later if needed.

## D12. Request fields beyond the spec (Done)
- `page_size: custom` needs dimensions the spec does not name: `width_mm` and `height_mm` (10 to 5000 mm).
- `orientation` is accepted by from-text too. Optional extras on from-text: `font_size` (default 11) and `title`
  (written to document metadata).
- Fonts are chosen by family name: Noto Sans (default), Noto Serif, Liberation Sans/Serif/Mono. Characters missing from
  the chosen font fall back to Noto Sans, then Noto Sans CJK, then DejaVu Sans. Characters no font covers are reported
  in `X-Warnings`.

## D13. Images-to-PDF page sizing (Done)
`page_size` defaults to `image`: each page matches its image at the image's DPI (72 dpi if the file has none, so
1 pixel = 1 point). With A4/Letter/Legal, `fit` applies (`fit` letterboxes, `fill` crops, `original` centres at native
size and warns if cropped) and `orientation` defaults to `auto` (follows the image). `custom` is not offered for images.
JPEGs are embedded byte-for-byte and EXIF rotation is applied as a page transform. CMYK JPEGs are re-encoded to RGB
with a warning because CMYK JPEG colour handling differs between viewers.

## D14. HTML and Markdown safety (Done)
Markdown raw HTML is shown as text, not interpreted. HTML goes through an allowlist: script-like elements are removed
with their content; unknown tags are unwrapped (text kept); event handlers and non-http(s)/mailto links are dropped.
Images must be inline `data:` PNG or JPEG; anything else is skipped. Every removal is reported in `X-Warnings`.

## D15. Every PDF is validated at request time (Resolved: Paul, 2026-12-05)
Before any PDF is returned, the API runs `qpdf --check` (no warnings allowed, 60 s timeout) and renders every page
with PDFium at low resolution. A failure returns 500 `output_validation_failed` and is logged; a server without qpdf
returns 500 `validator_unavailable`. The test suite additionally checks that all fonts are embedded, and CI opens samples
with pdf.js.

## D16. Playwright e2e deferred to M5 (Resolved: Paul agreed, 2026-12-05)
The spec lists Playwright happy-path tests with screenshot comparison. M1 covers the UI with Vitest component tests;
Playwright needs browser downloads and baseline images, which fit better with the M5 hardening work.

## D17. Create UI in M1 (Done)
M1 includes a working Create workspace: blank/text/images modes, drag-and-drop with type and size checks, upload
progress, error toasts, server warnings and a download link. An in-browser preview arrives with the pdf.js viewer in M4.

---

# M2: Office to PDF

## D18. Long conversions become polled jobs (Done)
`POST /pdf/convert/office` waits up to 30 s (`PDFSTUDIO_SYNC_JOB_LIMIT_S`). If the conversion is still running it returns
202 `{job_id, status, status_url}`. `GET /jobs/{id}` reports `queued|running|done|failed` (with `result_url` or `error`),
and `GET /jobs/{id}/result` returns the PDF once, then forgets it. Jobs are held in memory, so the API runs as a single
process; finished jobs expire after 15 minutes. At most 2 conversions run at once (`MAX_CONCURRENT_CONVERSIONS`); the
rest queue.

## D19. Error codes for bad input (Done)
All 4xx with the spec envelope: 415 `unsupported_media_type` (content is not a supported type, or does not match the
file extension), 422 `corrupt_file`, `password_protected`, `unsafe_file` (zip-bomb limits), `conversion_failed`,
`conversion_timeout` (60 s, whole process tree killed), `too_many_pages`. A timeout is treated as a client fault (the
document is too heavy) rather than a 5xx. Plain-text files must be UTF-8.

## D20. Isolation model (Done, with one caveat)
Each conversion gets its own temp dir and LibreOffice profile, a minimal environment, no shell, and its own process
group. The profile sets macro security to Very High with macros disabled, never updates links or fields, blocks
untrusted referer links, and turns off update checks. In Docker the API sits on an internal network with no route
out, which is what guarantees "no network" (LibreOffice has no reliable switch for it).

**Caveat:** the macro test uses a document whose OnLoad event runs a Basic macro, and checks the macro never runs.
In this LibreOffice version headless conversion does not fire document events at all, even with macros forced on, so
the test is a regression guard rather than proof that the profile settings alone would stop it. The link test is the
same: a section linked to a local file and an image linked to a local HTTP server are never fetched.

## D21. Missing-font reporting (Done)
Before converting, the API reads which font families the document actually uses (DOCX runs/styles/theme, XLSX styles,
PPTX slides/theme, ODF style references, RTF font table entries referenced in the body) by pattern-matching the raw
XML, never parsing it with entity expansion. Families not installed are reported in `X-Warnings` with the replacement
(LibreOffice's metric-compatible substitutes first: Calibri→Carlito, Cambria→Caladea, Arial→Liberation Sans, and so on;
otherwise fontconfig's choice). `.doc` and `.txt` are not inspected. The image adds Carlito and Caladea (OFL-1.1).

## D22. Fidelity limits (documented in README)
Page counts match exactly on the fixture set (tests require exact equality). Known limits: layout can shift when fonts
are substituted; complex Word features (SmartArt, some charts, form controls) may render differently; Excel prints by
sheet using each sheet's print settings; embedded video and audio are dropped.

## D23. MIT-0 allowed (Resolved: approved by Paul, 2026-12-05)
`cffi` (MIT-0, a permissive MIT variant) arrives as a dev-only dependency of `msoffcrypto-tool`, which the fixture
generator uses to make the password-protected fixture. It does not ship. MIT-0 is now on the allow list.

## D24. Edit API request shape (Done)
All three edit endpoints take multipart `file` and an optional `password`. `apply` takes `operations` as a JSON string
field and `attachments` as repeatable files; a "file ref" in the spec is a 0-based index into `attachments` (JSON array
style), while page numbers are 1-based like every viewer shows them. `merge.order` lists parts with 0 meaning the
document being edited and 1..n the files in `files` order. `insert_pages.at` is the position the first new page takes
(page count + 1 appends); a blank page copies the size of the page it lands before. `split` must be the last operation
and returns `application/zip` with `part-001.pdf` and so on.

## D25. Normalise before editing, never touch the upload (Done)
The upload is opened with pikepdf (which repairs damage and decrypts), then written out plain. Inspect, apply and render
all work on these normalised bytes, so object ids from inspect line up with apply. The upload itself is never written
to; outputs are always new files. If qpdf had to repair the file, a warning says so. Unreadable files are 422
`corrupt_file`; non-PDF bytes are 415.

## D26. Encryption handling (Done)
422 `password_required` when no password was given, 422 `invalid_password` for a wrong one, 422
`unsupported_encryption` for any security handler other than `/Standard`. A document whose permissions forbid changes
can be inspected and rendered, but `apply` returns 403 `edit_not_permitted` unless the owner password is supplied
(respects the author's restriction; ISO 32000-1, 7.6.3.2). The output of an encrypted input is not encrypted unless the
operations include `set_password`; a warning says so (the original owner password is usually unknown, so copying the old
protection is not possible). `set_password` always uses AES-256 (R6). Restricting permissions requires an owner
password; with only a user password the owner password is the same. Output validation opens encrypted results with
the password, passed to qpdf on standard input rather than on the command line.

## D27. Object ids and object edits (Done)
Ids are `p{page}-o{index}-{fingerprint}`: the top-level page object index from PDFium plus a hash of what the object is
(type and text and font, or image pixel size). If an earlier operation shifted indexes, the page is searched for the one
object with that fingerprint; if there is none or more than one, 409 `stale_object_id`. `delete_object` and
`move_object` work on any top-level object (text, image, path, form XObject). PDFium regenerates the content stream of
the edited page only.

## D28. replace_text font rule (Done)
The original font is reused only if it is embedded and every character of the new text maps through its ToUnicode
table to a code whose glyph exists in the embedded program; after insertion the text is read back and must match.
Otherwise the old run is removed and the new text is drawn at the same matrix, size and colour in an open font chosen
from the original's name (Liberation Mono for Courier-like names, Liberation Serif for Times-like, else Liberation
Sans, with bold/italic by name), with per-character fallback to Noto Sans, Noto Sans CJK and DejaVu Sans, and a
warning. If the request names a `font`, that font is used without a warning. Line breaks in `new_text` become spaces
(one run is one line). No reflow (spec).

## D29. How additions are drawn (Done)
`add_text`, `add_shape` and `watermark` are drawn with ReportLab (open fonts, embedded subsets, per-character
fallback like Create) and stamped as one form XObject per operation, so each addition is one object that inspect lists
and move/delete can target. `add_image` places an image object directly; JPEG data passes through unchanged and EXIF
orientation is honoured; multi-frame TIFFs use the first frame with a warning. `add_highlight` and `add_note` are real
annotations (Highlight with QuadPoints, Text) with their own appearance streams so all viewers draw them the same.
Watermark text is grey, sized to the page diagonal, at the requested opacity.

## D30. Removing pages cleans up references (Done)
`delete_pages`, `extract_pages` and `split` remove bookmarks that pointed to removed pages (their children move up),
link annotations to removed pages, named destinations, an open action, and form fields whose widgets were all on
removed pages. Each removal is counted in `X-Warnings`. Merged or inserted files bring their pages but not their
bookmarks or form structure; a warning says so.

## D31. PDFium is serialised (Done)
PDFium is not thread-safe, so every call into it (inspect, render, object edits and output validation, including
Create and Convert validation) holds one process-wide lock. Throughput for edits is therefore one PDFium task at a
time per API process; M5's load test will measure whether that matters.

## W1. Word add-in (Outside the spec; requested by Paul, 2026-12-05)
Paul asked to use PDF Studio from inside Microsoft Word. The spec has no Office integration, so this is an addition,
kept separate from the M0 to M5 milestones and numbered W1+ to avoid clashing with milestone decisions.
- v1 is a task pane add-in for Word (classic XML manifest, `apps/word-addin`). A PDF Studio button on the Home tab opens
  a panel with one action: send the open document (read with Office's File API as .docx) to
  `POST /api/v1/pdf/convert/office` (M2) and offer the validated PDF to save. Long conversions are polled through
  the M2 job endpoints. If the API reports no Office converter, the panel says so instead of offering the button.
- Runs locally only (Paul chose this over hosting, 2026-12-05). Word loads add-ins only over HTTPS, so an nginx
  container (Compose profile `word`) serves the panel on `https://localhost:3443`, published on 127.0.0.1 only, and
  proxies `/api` to the API, so the panel and API share one origin and the API's CORS setting needs no change. Documents never leave the computer.
- HTTPS certificate: created in the container on first start. A root that is name-constrained to `localhost` and
  `127.0.0.1` signs one server certificate, then its private key is deleted, so trusting the root cannot expose any
  other site. `scripts/word-addin/install.ps1` trusts it for the current Windows user only and registers the manifest
  under `HKCU\Software\Microsoft\Office\16.0\WEF\Developer` (the per-user developer sideload key that Microsoft's own
  tooling uses). No Node.js is needed on the Windows machine.
- The Office JavaScript API (`office.js`) is loaded at runtime from Microsoft's CDN, which Microsoft requires for
  add-ins. It is part of the Word platform, like Word itself: not bundled, redistributed or listed as a dependency.
  Only `@types/office-js` (MIT, dev-only) is installed. **Open: Paul to confirm this is acceptable under the license
  policy.**
- Saving the PDF uses a normal download link inside the panel. Word on Windows runs panels in Edge WebView2, which
  supports downloads, but this could not be tested from the build environment. **Open: confirm on Paul's machine.**
- Not in v1: Word on the web or Mac, and installing on other people's machines (that needs a
  hosted HTTPS server, sign-in and upload limits).

## D32. Editor applies every change on the server, one version per step (Done)
The spec lists pdf-lib for in-browser overlays "where feasible". The editor does not use it: every change goes to
`POST /pdf/edit/apply` straight away and comes back as a new file, which the editor inspects and shows. That keeps one
engine (the one with the fonts, validation and tests), makes the preview exactly what downloads, and keeps object ids
valid because they always come from the version on screen. Undo and redo step between kept versions without calling
the server (up to 30 versions in memory). Cost: each change is a round trip, typically well under a second for normal
documents. No new frontend dependency.

## D33. Editor layout and interaction (Done)
Original layout: tool strip on top (Select, Text, Image, Box, Oval, Line, Marker, Note; Undo/Redo; zoom with fit to
width; Download, Download with password, Close), page organizer on the left, the page in the middle, properties on the
right. pdf.js draws the page; an overlay of buttons marks text runs, images and added items from inspect (this is the
"text layer for selection": each run is selectable and editable). Text runs open in the properties panel for
replacement (font kept by default, or one of the open fonts, optional size). Objects can be dragged, nudged with the
arrow keys (several presses become one move after a short pause) or deleted. On rotated pages, added text is turned to
read upright. Highlights snap to the text runs under the drag. Keyboard: Ctrl/Cmd+Z undo, Ctrl/Cmd+Shift+Z or Ctrl+Y
redo, Ctrl/Cmd +/−/0 zoom, Delete, Escape, PageUp/PageDown, and single letters for tools (V T I R O L M N). Every
pointer action has a keyboard path: object buttons are in the tab order, and each tool's panel has "Place at exact
position". The organizer is a listbox: arrows, Shift to extend, Ctrl/Cmd-click, Alt+arrows to move pages, Delete to
remove, drag and drop to reorder.

## D34. Encrypted files in the editor (Done)
Opening a password-protected file asks for the password, then makes an unprotected working copy (an apply with an
empty `set_metadata`) and says so; "Download with password…" protects the result again (AES-256, optional
permissions password and allowed actions). Files that forbid changes ask for the permissions (owner) password. The
password is never stored beyond the request.

## D35. Hand-off from the Word add-in (Done)
`POST /api/v1/documents` stores a PDF (magic bytes checked, size limit applies) under a random 128-bit id for an hour
(`PDFSTUDIO_HANDOFF_TTL_S`, at most `PDFSTUDIO_MAX_HANDOFF_DOCUMENTS`=50, oldest dropped first) and returns
`edit_path: /edit?doc=<id>`. The web app routes `/create`, `/convert` and `/edit` to the matching workspace; `/edit?doc=`
loads that document. Documents can be re-read until they expire, so a page reload works. In-memory index, so the API
stays a single process (as for jobs).

## D36. Downloads that do not change the working copy (Done)
"Download with password…", "Download selected pages" and "Split into files…" run their operation on a copy and download
the result; they do not add an undo step.

## W2. Open in PDF Studio from Word (Done)
After a conversion, the Word panel offers **Open in PDF Studio to edit** next to Save. Paul asked for this
(2026-12-05) so that editing doesn't go to a paid third-party PDF app. The panel stores the PDF with
`POST /api/v1/documents` through its own `/api` proxy, then opens `http://localhost:8080` + `edit_path` in the default
browser (`Office.context.ui.openBrowserWindow`, falling back to `window.open`). The panel accepts only an `edit_path`
of the form `/edit?doc=<id>`, so the API response can't send the browser anywhere else. Clicking again reuses the
same stored copy, which the API keeps for about an hour. The editor runs at the web app's address (port 8080), not
on the add-in's HTTPS origin.

---

# M5: Hardening

## D37. Conversion queue has a waiting limit (Done)
The M2 queue ran 2 conversions at once but let any number wait, each holding its upload on disk. A burst could fill
`/tmp` (a 2 GB tmpfs in Docker). Now at most `PDFSTUDIO_MAX_PENDING_CONVERSIONS` (20) conversions may be waiting or
running; more get `503 server_busy` with `Retry-After: 10`, and their upload is deleted at once. The web app and the
Word panel show the message as an error; `scripts/load_test.py` retries after `Retry-After`. Measured results are in
`docs/load-test.md`.

## D38. Security headers (Done)
The API adds `Content-Security-Policy: default-src 'none'` (except on `/api/v1/docs`), `nosniff`, `no-store`,
`no-referrer` and `CORP: same-origin` to every response, including errors and size-limit refusals. The web app's
nginx adds a same-origin CSP, `nosniff`, `no-referrer`, a Permissions-Policy and COOP. `vite preview` reads the same
lines from `nginx.conf`, so the end-to-end tests run under the real policy. The Word panel keeps the CSP it already had
(W1); it gains nothing new because Word frames it and Office needs Microsoft's hosts.

## D39. Security tests cover every upload endpoint the same way (Done)
`apps/api/tests/test_security.py` runs the spec's list (oversize, wrong magic bytes, path traversal in file names)
plus temp-file cleanup against every endpoint that takes a file: create from images, inspect, render, apply (and its
image attachments), hand-off and office conversion. LibreOffice-specific checks (timeout kill, macros, links, zip
bombs, profile lock-down) stay in `test_convert.py`.

## D40. End-to-end tests (Done; resolves D16)
Playwright tests in `apps/web/e2e/` cover create (blank, Markdown with Greek, Cyrillic and CJK), convert, edit (replace
text, add text, rotate, undo/redo, draw a box with the mouse, encrypted file), the hand-off link, and the Word panel
(with a stand-in for Office.js that hands over a real .docx the way Word does). Screenshot comparison uses the API's
PDFium render of the downloaded output, compared with baselines in `e2e/__snapshots__/` (1% pixel tolerance).
Conversions are checked by page count and text instead of pixels, because LibreOffice output differs slightly between
LibreOffice versions. Every test also fails on a browser console error, a pdf.js warning or a CSP violation. CI runs
them against the built containers (docker job); `make e2e` runs them locally with `vite preview` and a local API.

## D41. Image license audit (Done)
`THIRD_PARTY_LICENSES.md` is built from the lock files, which does not cover what the Dockerfiles install. The CI
docker job now lists the Debian packages and Python distributions inside the API image and the Alpine packages in the
web and add-in images, and `scripts/image_audit.py` fails if any matches a forbidden package from the policy. Results
are in `docs/license-audit.md`.


## D42. LibreOffice pulled poppler into the API image (Open: Paul to choose; removal applied meanwhile)
The new image audit (D41) found `libpoppler126` in the API image, installed since M2 as a dependency of Debian's
`libreoffice-core`. The spec lists poppler as a forbidden package (it is GPL). LibreOffice uses it only to import PDFs
into Draw (`libpdfimportlo.so` and the `xpdfimport` helper); PDF Studio never asks LibreOffice to open a PDF, because
the converter accepts office formats only (a PDF upload gets 415). PDF Studio's own code never used poppler.
- Applied (recommended): the Dockerfile deletes those two LibreOffice files and purges the poppler library after
  installing, and the build fails if any remaining LibreOffice library then lacks a dependency. Conversions, the load
  test and the end-to-end tests in CI run against that image. Cost: the image's package database records a removed
  dependency, so later `apt-get install` steps in a derived image would need `--fix-broken` (none exist).
- Alternative: keep poppler as a documented exception (`system_exceptions` in `scripts/license_policy.json`), on the
  grounds that it is an unmodified Debian library used only by LibreOffice, in a separate process, for a feature PDF
  Studio never calls. Distributing the image would then carry GPL source-offer duties for that library.
