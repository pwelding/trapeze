# PDF Studio developer commands. Requires: uv, Node 22+, npm, docker (for `make up`).
API := apps/api
WEB := apps/web
ADDIN := apps/word-addin
UV_RUN := uv run --project $(API)

.PHONY: install install-api install-web install-addin lint lint-api lint-web lint-addin \
        test test-api test-web test-addin test-tooling \
        licenses licenses-check names check up down build validate-pdfjs e2e load-test

install: install-api install-web install-addin

install-api:
	uv sync --project $(API) --frozen

install-web:
	cd $(WEB) && npm ci --no-audit --no-fund

install-addin:
	cd $(ADDIN) && npm ci --no-audit --no-fund

lint: lint-api lint-web lint-addin names licenses-check

lint-api:
	cd $(API) && uv run ruff check . && uv run ruff format --check . && uv run mypy

lint-web:
	cd $(WEB) && npm run lint

lint-addin:
	cd $(ADDIN) && npm run lint

test: test-api test-web test-addin test-tooling

test-api:
	cd $(API) && uv run pytest -q

test-web:
	cd $(WEB) && npm test

test-addin:
	cd $(ADDIN) && npm test

test-tooling:
	$(UV_RUN) pytest -q tests

# Regenerate THIRD_PARTY_LICENSES.md; fails on a license-policy violation.
licenses:
	$(UV_RUN) python scripts/licenses.py

licenses-check:
	$(UV_RUN) python scripts/licenses.py --check

# Banned vendor names (spec ip_guardrails) in tracked files.
names:
	$(UV_RUN) python scripts/check_names.py

check: lint test

build:
	docker compose build

up:
	docker compose up --build

down:
	docker compose down

# Generate one PDF per creation path and open each with pdf.js; any pdf.js warning fails.
validate-pdfjs:
	rm -rf .pdf-samples
	$(UV_RUN) python $(API)/scripts/make_samples.py .pdf-samples
	node $(WEB)/scripts/pdfjs-check.mjs .pdf-samples

# Playwright end-to-end tests. Starts the API and `vite preview` of the web app and Word panel unless
# E2E_WEB_URL points at a running app (CI uses the containers). First run: npx playwright install chromium
e2e:
	cd $(WEB) && npx playwright test

# Load test of the conversion queue against a running app (default http://localhost:8080).
load-test:
	python3 scripts/load_test.py --base-url $(or $(BASE_URL),http://localhost:8080)

