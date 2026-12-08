# Makefile for tinycua (runtime)

.PHONY: install lint lint-fix test clean

install:
	uv sync

lint:
	uv run ruff check tinycua tests
	uv run ruff format --check tinycua tests

lint-fix:
	uv run ruff check tinycua tests --fix
	uv run ruff format tinycua tests

test:
	uv run pytest

clean:
	rm -rf .pytest_cache .ruff_cache .coverage coverage.xml dist build *.egg-info htmlcov/
