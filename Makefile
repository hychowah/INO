.PHONY: test lint format test-ui test-e2e build-ui dev-ui run-api run-bot dev-all

test:
	python -m pytest

lint:
	ruff check .
	ruff format --check .

format:
	ruff check --fix .
	ruff format .

test-ui:
	cd frontend && npm run test

test-e2e:
	cd frontend && npm run test:e2e

build-ui:
	cd frontend && npm run build

dev-ui:
	cd frontend && npm run dev

run-api:
	python api.py

run-bot:
	python bot.py

dev-all:
	python scripts/dev_all.py
