# PDF Studio

Source of truth: `spec.yaml` in this directory. Read it fully before writing code.

## Rules
- Build milestones in order (M0 to M5). Finish and test each before starting the next.
- Respect `constraints.license_policy` and `constraints.ip_guardrails`. Never add a forbidden package.
- Never use the words Adobe, Acrobat or Reader in code, strings, docs or package names.
- Treat all uploaded files as untrusted (see `constraints.security`).
- Every feature needs tests using the fixtures listed under `testing`.
- Validate every generated PDF with `qpdf --check` and a PDFium render.
- If the spec is ambiguous or a requirement is infeasible, note it in `DECISIONS.md` and ask rather than silently changing scope.
- Update `THIRD_PARTY_LICENSES.md` whenever dependencies change.

## Commands (create these in M0)
- `docker compose up` runs the app
- `make test` runs backend and frontend tests
- `make lint` runs linters
