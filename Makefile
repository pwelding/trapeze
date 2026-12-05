# PDF Studio developer commands. Requires: uv, Node 22+, npm, docker (for `make up`).
API := apps/api
WEB := apps/web
UV_RUN := uv run --project $(API)

.PHONY: install install-api install-web lint lint-api lint-web test test-api test-web test-tooling \
        licenses licenses-check names check up down build

install: install-api install-web

install-api:
	uv sync --project $(API) --frozen

install-web:
	cd $(WEB) && npm ci --no-audit --no-fund

lint: lint-api lint-web names licenses-check

lint-api:
	cd $(API) && uv run ruff check . && uv run ruff format --check . && uv run mypy

lint-web:
	cd $(WEB) && npm run lint

test: test-api test-web test-tooling

test-api:
	cd $(API) && uv run pytest -q

test-web:
	cd $(WEB) && npm test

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
