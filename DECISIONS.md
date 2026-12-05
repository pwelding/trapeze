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

## D9. Docker image build not verified in the build sandbox (Open)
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
- Not in v1: editing PDFs from Word, Word on the web or Mac, and installing on other people's machines (that needs a
  hosted HTTPS server, sign-in and upload limits).
