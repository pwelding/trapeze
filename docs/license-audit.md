# License audit (M5)

Date: 2026-12-06. Scope: everything PDF Studio ships or uses to build, against `constraints.license_policy` in
`spec.yaml` and the approvals recorded in `DECISIONS.md` (D3, D4, D23). This is an engineering audit, not legal
advice; counsel review is still required before any commercial release (spec `ip_guardrails`).

## How it is checked (all in CI)

| Check | What it covers | Where |
|---|---|---|
| `make licenses-check` | Every Python and npm package in the lock files (API, web app, Word add-in), runtime and dev, plus the system components listed in `scripts/system_components.json`. Fails on a forbidden license, a forbidden package, a runtime license not on the allow list, or an out-of-date `THIRD_PARTY_LICENSES.md` | policy job |
| `scripts/image_audit.py` | The packages actually installed in the built images: Debian packages and Python distributions in the API image, Alpine packages in the web and Word add-in images. Fails on any forbidden package name | docker job |
| `make names` | No banned vendor names in any tracked file (spec `ip_guardrails`; D1) | policy job |

## Results

**Dependencies from the lock files** (`THIRD_PARTY_LICENSES.md`, 643 entries): all **allowed**; none pending,
none forbidden, none unknown.

| | Runtime | Dev (build, lint, test only) |
|---|---:|---:|
| Python | 33 | 22 |
| npm (web app) | 5 | 375 |
| npm (Word add-in) | 0 | 198 |
| System components | 10 | |

Runtime licenses: MIT (22), BSD-3-Clause (9), Apache-2.0 (5), OFL-1.1 (3, fonts), MPL-2.0 (2: pikepdf and
LibreOffice, used unmodified as the spec allows), and one each of BSD-2-Clause, MIT-CMU (Pillow), PSF-2.0,
Python-2.0, Bitstream-Vera (DejaVu fonts), Apache-2.0 OR BSD-2-Clause, BSD-3-Clause AND Apache-2.0 (pypdfium2).
The Word add-in ships no npm code at run time; its build output is plain TypeScript compiled by Vite.

**Installed in the images** (CI; the API row shows the first run and the run after the fix below):

| Image | Packages | Forbidden matches |
|---|---:|---|
| API, Debian packages | 274, then 273 | `libpoppler126` (see below), then none |
| API, Python distributions | 34 | none |
| Web (nginx, Alpine) | 72 | none |
| Word add-in (nginx, Alpine) | 73 | none |

**Finding: poppler inside the API image.** Debian's `libreoffice-core` depends on `libpoppler126`, so it has been in
the image since M2 although no PDF Studio code uses it. LibreOffice uses it only to import PDFs into Draw, which PDF
Studio never asks it to do. The Dockerfile now removes LibreOffice's PDF import files and the library, and the build
fails if LibreOffice is left with a missing dependency (DECISIONS D42; Paul to confirm this over keeping it as an
exception). The image audit in CI keeps this from coming back.

**Forbidden packages from the spec** (pymupdf, mupdf, fitz, itext, ghostscript, poppler, pdftk, xpdf, plus
pdf2image, pdftotext and python-poppler from the policy file): none in any lock file; none in any image after the fix.

## Notes and open items

- **Office JavaScript API** (`office.js`): the Word panel loads it from Microsoft's CDN at run time because Word
  requires that; it is not bundled or redistributed. Only `@types/office-js` (MIT, dev) is installed. **Open since W1:
  Paul to confirm this is acceptable.**
- **Fonts**: only open fonts are installed or embedded (Noto, Liberation, DejaVu, Carlito, Caladea).
- **LGPL** is treated as forbidden in every form (D4); no LGPL package is used.
- **Base images**: `python:3.12-slim-bookworm`, `node:22-slim` (build stage only) and `nginx:1.29-alpine` carry
  their distributions' own packages; the image audit lists all of them on every CI run (`hardening-reports`
  artifact).
- **CI runner**: the `api` job installs LibreOffice (and with it poppler) on the GitHub runner to run tests. That
  machine is not shipped, so it is outside the policy.
