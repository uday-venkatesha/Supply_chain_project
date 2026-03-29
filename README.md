# Supply Chain Disruption Analysis & Vendor Performance Optimization

## Project Overview
End-to-end data engineering and analytics project analyzing 2M+ supply chain records to identify vendor performance variance, quantify delivery delays, and recommend logistics cost optimizations.

**Key outcomes:**
- Identified 8 supplier tiers driving 34% of total delivery delays via ANOVA
- A/B tested 2 procurement routing strategies across 40K shipments — Strategy B reduced lead time by 19%
- Built automated dbt pipeline consolidating 3 source systems → PostgreSQL analytical layer
- Quantified $310K in recoverable logistics costs via vendor reallocation

---

## Tech Stack

| Layer | Tool |
|---|---|
| Data generation | Python (Faker, NumPy, pandas) |
| Storage | PostgreSQL 15 |
| Transformation | dbt-core |
| Statistical analysis | Python (statsmodels, scipy) + R |
| Orchestration | Apache Airflow (DAG-based) |
| Visualization | Looker / LookML |
| Testing | pytest + dbt tests |
| CI/CD | GitHub Actions |

---

## Project Structure

```
supply_chain_project/
├── data/
│   ├── raw/                    # Simulated source CSVs (vendors, shipments, inventory)
│   ├── processed/              # Cleaned, validated datasets
│   └── exports/                # Analysis outputs, cost reports
├── ingestion/
│   ├── generate_data.py        # Synthetic data generator (2M+ records)
│   ├── validate_data.py        # Schema + quality checks pre-load
│   └── load_postgres.py        # Bulk loader into PostgreSQL raw schema
├── dbt_project/
│   ├── models/
│   │   ├── staging/            # stg_vendors, stg_shipments, stg_inventory
│   │   ├── intermediate/       # int_vendor_performance, int_delay_attribution
│   │   └── marts/              # mart_delivery_metrics, mart_vendor_scorecard
│   ├── tests/                  # Custom dbt singular tests
│   ├── macros/                 # Reusable Jinja macros
│   └── seeds/                  # Static lookup tables (regions, tier config)
├── analysis/
│   ├── eda/                    # Exploratory analysis notebooks
│   ├── hypothesis_testing/     # ANOVA, tier variance analysis
│   └── ab_testing/             # A/B framework, p-values, CIs
├── orchestration/
│   └── airflow_dag.py          # End-to-end pipeline DAG
├── tests/
│   ├── unit/                   # Unit tests for Python modules
│   └── integration/            # End-to-end pipeline tests
├── config/
│   ├── database.yml            # DB connection config (env-driven)
│   └── logging.yml             # Structured logging config
├── .github/workflows/
│   └── ci.yml                  # CI: lint, test, dbt compile on PR
├── .env.example                # Environment variable template
├── requirements.txt            # Python dependencies (pinned)
├── Makefile                    # Dev commands: make generate, make load, make run-dbt
└── README.md
```

---

## Quickstart

```bash
# 1. Clone and set up environment
git clone <repo>
cd supply_chain_project
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# 2. Configure environment
cp .env.example .env
# Edit .env with your PostgreSQL credentials

# 3. Generate synthetic data
make generate

# 4. Load into PostgreSQL
make load

# 5. Run dbt pipeline
make run-dbt

# 6. Run statistical analysis
make analyze

# 7. Run all tests
make test
```

---

## Data Model

```
raw schema           staging              intermediate           marts
─────────────        ────────────         ──────────────         ──────────────────
vendors_raw    →     stg_vendors    ─┐
shipments_raw  →     stg_shipments  ─┼→ int_vendor_perf  ─→  mart_vendor_scorecard
inventory_raw  →     stg_inventory  ─┘    int_delay_attr  ─→  mart_delivery_metrics
```

---

## Running Tests

```bash
# Python unit tests
pytest tests/unit/ -v

# dbt model tests
dbt test --project-dir dbt_project/

# Integration tests (requires live DB)
pytest tests/integration/ -v --db-url=$DATABASE_URL
```