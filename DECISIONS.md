# Decisions

Each entry: what was unclear, what was done, and whether it needs an answer. **Open** items need sign-off.

## D1. Banned-name check exempts spec.yaml and CLAUDE.md (Open)
The rule bans three vendor words everywhere in the repo, but `spec.yaml` and `CLAUDE.md` must name them to state the rule.
`scripts/check_names.py` stores the words ROT13-encoded and exempts only those two files.
**Question:** keep the exemption, or move both files out of the repo (or reword them) so the check has no exceptions?

## D2. Dependency names count as "package names" (Done)
`@testing-library/jest-dom` pulls in a dev dependency whose npm scope is one of the banned words, which would put it in
`package-lock.json` and `THIRD_PARTY_LICENSES.md`. It was removed; tests use plain Vitest assertions instead.
The name check scans every tracked file, lockfiles included, so a future dependency like this fails CI.

## D3. Permissive licenses outside the spec's allow list (Open)
Required components use licenses that are permissive but not on `constraints.license_policy.allowed`:

| Component | License | Why it is needed |
|---|---|---|
| Pillow (runtime) | MIT-CMU (an HPND variant; the spec says HPND) | listed in the spec stack |
| typing-extensions (runtime) | PSF-2.0 | required by FastAPI and Pydantic |
| Noto, Liberation fonts | OFL-1.1 | fonts mandated by the spec |
| DejaVu fonts | Bitstream-Vera | fonts mandated by the spec |
| CPython | Python-2.0 | runtime |
| Several dev-only npm packages | BlueOak-1.0.0, CC0-1.0, Python-2.0, CC-BY-4.0 | build and lint tooling only |

They are tracked in `scripts/license_policy.json` under `allowed_pending_review` and marked **pending** in the
generated file. Runtime licenses outside both lists fail CI; dev-only ones fail only if forbidden.
**Question:** approve these into the allow list?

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

## D10. Repository (Open)
The project points at `pwelding/trapreze`, which exists but is empty, and Claude's GitHub access cannot push to it.
`pwelding/trapeze` was not reachable. **Question:** which repository, and should Claude push M0 there?
