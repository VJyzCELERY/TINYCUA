# Makefile for tinycua -backend

.PHONY: install lint lint-fix test clean

install:
	uv sync

lint:
	uv run ruff check tinycua_backend tests
	uv run ruff format --check tinycua_backend tests

lint-fix:
	uv run ruff check tinycua_backend tests --fix
	uv run ruff format tinycua_backend tests

test:
	uv run pytest

clean:
	rm -rf .pytest_cache .ruff_cache .coverage coverage.xml dist build *.egg-info htmlcov/
