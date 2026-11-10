.PHONY: run test lint format test-ui test-e2e build-ui dev-ui

run:
	python main.py

test:
	python -m pytest

lint:
	ruff check .
	ruff format --check .

format:
	ruff check --fix .
	ruff format .

build-ui:
	cd frontend && npm run build

dev-ui:
	cd frontend && npm run dev

test-ui:
	cd frontend && npm run test

test-e2e:
	cd frontend && npm run test:e2e
