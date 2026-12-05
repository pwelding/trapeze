# PDF Studio

A web app for creating, converting and editing PDFs, built only on open standards and permissively licensed components.
`spec.yaml` is the source of truth; `CLAUDE.md` holds the working rules; `DECISIONS.md` records open questions.

**Status:** milestone M0 (scaffold). No PDF features yet.

## Layout

```
apps/api/            FastAPI service (Python 3.12, uv)
  pdfstudio/create/  M1
  pdfstudio/convert/ M2
  pdfstudio/edit/    M3
apps/web/            React + Vite + TypeScript UI
tests/               repo-level tests (tooling); fixtures/ for M1+ sample files
scripts/             license generator, license policy, banned-name check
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

## Checks

| Command | What it does |
|---|---|
| `make lint` | ruff + mypy (API), ESLint + tsc (web), banned-name check, license file up to date |
| `make test` | pytest (API), Vitest (web), tooling tests |
| `make licenses` | Regenerate `THIRD_PARTY_LICENSES.md`; fails on a policy violation |

CI (`.github/workflows/ci.yml`) runs all of the above and also builds the images and checks health through the web proxy.

## Configuration

API settings come from `PDFSTUDIO_*` environment variables: `MAX_UPLOAD_MB` (50), `MAX_PAGES` (500),
`CONVERT_TIMEOUT_S` (60), `SOFFICE_PATH` (`soffice`), `CORS_ORIGINS`.

## Licensing

Run `make licenses` after any dependency change. The policy lives in `scripts/license_policy.json`;
system components (LibreOffice, fonts, qpdf, nginx) are listed in `scripts/system_components.json`.
Patent review by counsel is required before any commercial release.
