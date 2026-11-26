# Development commands (install on TrueNAS as a Custom App, see deploy/truenas/CUSTOM_APP.md).
PY ?= .venv/bin/python
IMAGE ?= leon-tv:dev

.PHONY: venv lint test e2e image

venv:
	python3.12 -m venv .venv && $(PY) -m pip install -q -e apps/api ruff pytest pytest-asyncio

lint:
	$(PY) -m ruff check apps/api && $(PY) -m ruff format --check apps/api/src

test:
	$(PY) -m pytest -q apps/api/tests

e2e:
	$(PY) -m pytest -q apps/api/tests/test_e2e.py

image:
	docker build -f deploy/allinone/Dockerfile -t $(IMAGE) .
