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

## D15. Where validation runs (Open)
Every PDF produced in the test suite passes `qpdf --check`, renders every page with PDFium, and has all fonts
embedded. CI also opens one sample per creation path with pdf.js and fails on any warning. The API does **not**
re-validate each PDF at request time. **Question:** is test-time validation enough, or should the API also check each
output before returning it (adds latency)?

## D16. Playwright e2e deferred to M5 (Open)
The spec lists Playwright happy-path tests with screenshot comparison. M1 covers the UI with Vitest component tests;
Playwright needs browser downloads and baseline images, which fit better with the M5 hardening work.
**Question:** OK to add Playwright in M5, or do you want it now?

## D17. Create UI in M1 (Done)
M1 includes a working Create workspace: blank/text/images modes, drag-and-drop with type and size checks, upload
progress, error toasts, server warnings and a download link. An in-browser preview arrives with the pdf.js viewer in M4.
