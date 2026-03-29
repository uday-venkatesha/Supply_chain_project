-include .env
export

.PHONY: help generate validate load run-dbt analyze test lint format clean

help:
	@echo ""
	@echo "Supply Chain Project — available commands:"
	@echo ""
	@echo "  make generate     Generate 2M+ synthetic supply chain records"
	@echo "  make validate     Run data quality checks on raw CSVs"
	@echo "  make load         Bulk load raw data into PostgreSQL"
	@echo "  make run-dbt      Run full dbt pipeline (staging → marts)"
	@echo "  make test-dbt     Run dbt schema + custom tests"
	@echo "  make analyze      Run statistical analysis (ANOVA + A/B test)"
	@echo "  make test         Run all Python unit + integration tests"
	@echo "  make lint         Run ruff + mypy"
	@echo "  make format       Auto-format with black"
	@echo "  make clean        Remove generated data files"
	@echo ""

generate:
	@echo ">> Generating synthetic supply chain data..."
	python ingestion/generate_data.py --records 2000000 --output-dir data/raw/

validate:
	@echo ">> Validating raw data schemas and quality..."
	python ingestion/validate_data.py --input-dir data/raw/

load:
	@echo ">> Loading data into PostgreSQL raw schema..."
	python ingestion/load_postgres.py --input-dir data/raw/

run-dbt:
	@echo ">> Running dbt pipeline..."
	cd dbt_project && dbt deps && dbt run --profiles-dir ../config/

test-dbt:
	@echo ">> Running dbt tests..."
	cd dbt_project && dbt deps && dbt test --profiles-dir ../config/

analyze:
	@echo ">> Running ANOVA hypothesis tests..."
	python analysis/hypothesis_testing/anova_supplier_tiers.py
	@echo ">> Running A/B test framework..."
	python analysis/ab_testing/procurement_ab_test.py

test:
	@echo ">> Running unit tests..."
	pytest tests/unit/ -v --cov=ingestion --cov=analysis --cov-report=term-missing
	@echo ">> Running integration tests..."
	pytest tests/integration/ -v

lint:
	ruff check ingestion/ analysis/ tests/
	mypy ingestion/ analysis/

format:
	black ingestion/ analysis/ tests/ orchestration/

clean:
	rm -f data/raw/*.csv data/processed/*.csv data/exports/*.csv
	@echo ">> Cleaned generated data files"