.PHONY: lint format test test-rust test-all build clean preflight safety-gate

lint:
	ruff check src/ tests/
	cd fluctara-rs && cargo clippy --all-targets -- -D warnings

format:
	ruff format src/ tests/
	cd fluctara-rs && cargo fmt --all

test:
	pytest tests/ --tb=short -q

test-rust:
	cd fluctara-rs && cargo test --all

test-all: test test-rust

build:
	cd fluctara-rs && maturin build --release -m crates/fluctara-python/Cargo.toml

clean:
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	rm -rf .pytest_cache build dist *.egg-info
	cd fluctara-rs && cargo clean

preflight: format lint test-rust test
	@echo "Preflight complete — ready to commit"

coverage:
	pytest tests/ --cov=fluctara --cov-report=term-missing --cov-fail-under=97.00

serve:
	uvicorn fluctara.server:create_app --factory --reload --host 0.0.0.0 --port 8000

migrate:
	alembic upgrade head

safety-gate:
	fluctara ops sqlite-safety-gate \
		--reason premigration \
		--backup-root "$${FLUCTARA_BACKUP_ROOT:?set FLUCTARA_BACKUP_ROOT}" \
		--staging-root "$${FLUCTARA_STAGING_ROOT:?set FLUCTARA_STAGING_ROOT}" \
		--database app="$${FLUCTARA_DB_PATH:?set FLUCTARA_DB_PATH}" \
		--migration-command "alembic upgrade head"
