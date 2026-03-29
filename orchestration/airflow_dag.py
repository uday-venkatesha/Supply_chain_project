"""
orchestration/airflow_dag.py

End-to-end supply chain pipeline DAG.
Runs daily — validates → loads → transforms (dbt) → analyzes.

DAG graph:
  generate_data
       ↓
  validate_data
       ↓
  load_to_postgres
       ↓
   dbt_staging
       ↓
  dbt_intermediate
       ↓
    dbt_marts
    ↙        ↘
anova_test  ab_test
       ↓
  export_report
"""

from datetime import datetime, timedelta

from airflow import DAG
from airflow.operators.bash import BashOperator
from airflow.operators.python import PythonOperator
from airflow.utils.dates import days_ago

# ──────────────────────────────────────────────
# DAG defaults
# ──────────────────────────────────────────────

default_args = {
    "owner":            "data-engineering",
    "depends_on_past":  False,
    "email_on_failure": True,
    "email_on_retry":   False,
    "retries":          2,
    "retry_delay":      timedelta(minutes=5),
    "execution_timeout": timedelta(hours=3),
}

PROJECT_DIR = "/opt/supply_chain_project"
VENV_PYTHON = f"{PROJECT_DIR}/.venv/bin/python"
DBT_DIR     = f"{PROJECT_DIR}/dbt_project"
DBT_PROFILES = f"{PROJECT_DIR}/config"

dag = DAG(
    dag_id="supply_chain_pipeline",
    description="End-to-end supply chain disruption analysis pipeline",
    default_args=default_args,
    schedule_interval="@daily",
    start_date=days_ago(1),
    catchup=False,
    tags=["supply-chain", "analytics", "dbt"],
    doc_md="""
    ## Supply Chain Pipeline
    Orchestrates: data generation → validation → PostgreSQL load →
    dbt transformations → statistical analysis → export.
    """,
)

# ──────────────────────────────────────────────
# Tasks
# ──────────────────────────────────────────────

with dag:

    generate_data = BashOperator(
        task_id="generate_data",
        bash_command=(
            f"cd {PROJECT_DIR} && "
            f"{VENV_PYTHON} ingestion/generate_data.py "
            f"--records 2000000 --output-dir data/raw/"
        ),
        doc_md="Generate 2M+ synthetic supply chain records across 3 source systems",
    )

    validate_data = BashOperator(
        task_id="validate_data",
        bash_command=(
            f"cd {PROJECT_DIR} && "
            f"{VENV_PYTHON} ingestion/validate_data.py --input-dir data/raw/"
        ),
        doc_md="Run pre-load data quality checks. Fails DAG on critical violations.",
    )

    load_postgres = BashOperator(
        task_id="load_to_postgres",
        bash_command=(
            f"cd {PROJECT_DIR} && "
            f"{VENV_PYTHON} ingestion/load_postgres.py "
            f"--input-dir data/raw/ --mode truncate"
        ),
        doc_md="Bulk-load validated CSVs into PostgreSQL raw schema via COPY.",
    )

    dbt_deps = BashOperator(
        task_id="dbt_deps",
        bash_command=(
            f"cd {DBT_DIR} && "
            f"dbt deps --profiles-dir {DBT_PROFILES}"
        ),
    )

    dbt_staging = BashOperator(
        task_id="dbt_staging",
        bash_command=(
            f"cd {DBT_DIR} && "
            f"dbt run --select staging --profiles-dir {DBT_PROFILES}"
        ),
        doc_md="Run staging layer: stg_vendors, stg_shipments, stg_inventory",
    )

    dbt_staging_test = BashOperator(
        task_id="dbt_staging_test",
        bash_command=(
            f"cd {DBT_DIR} && "
            f"dbt test --select staging --profiles-dir {DBT_PROFILES}"
        ),
    )

    dbt_intermediate = BashOperator(
        task_id="dbt_intermediate",
        bash_command=(
            f"cd {DBT_DIR} && "
            f"dbt run --select intermediate --profiles-dir {DBT_PROFILES}"
        ),
        doc_md="Run intermediate layer: int_vendor_performance, int_delay_attribution",
    )

    dbt_marts = BashOperator(
        task_id="dbt_marts",
        bash_command=(
            f"cd {DBT_DIR} && "
            f"dbt run --select marts --profiles-dir {DBT_PROFILES}"
        ),
        doc_md="Run marts: mart_vendor_scorecard, mart_delivery_metrics",
    )

    dbt_marts_test = BashOperator(
        task_id="dbt_marts_test",
        bash_command=(
            f"cd {DBT_DIR} && "
            f"dbt test --select marts --profiles-dir {DBT_PROFILES}"
        ),
    )

    run_anova = BashOperator(
        task_id="anova_test",
        bash_command=(
            f"cd {PROJECT_DIR} && "
            f"{VENV_PYTHON} analysis/hypothesis_testing/anova_supplier_tiers.py"
        ),
        doc_md="ANOVA across 8 supplier tiers — identifies delay variance drivers",
    )

    run_ab_test = BashOperator(
        task_id="ab_test",
        bash_command=(
            f"cd {PROJECT_DIR} && "
            f"{VENV_PYTHON} analysis/ab_testing/procurement_ab_test.py"
        ),
        doc_md="A/B test for procurement routing Strategy A vs B on 40K shipments",
    )

    export_report = BashOperator(
        task_id="export_report",
        bash_command=(
            f"echo 'Pipeline complete. Exports in {PROJECT_DIR}/data/exports/'"
        ),
        doc_md="Final step — confirm exports written for Looker pickup.",
    )

    # ──────────────────────────────────────────────
    # Dependencies
    # ──────────────────────────────────────────────

    generate_data >> validate_data >> load_postgres >> dbt_deps
    dbt_deps >> dbt_staging >> dbt_staging_test >> dbt_intermediate
    dbt_intermediate >> dbt_marts >> dbt_marts_test
    dbt_marts_test >> [run_anova, run_ab_test]
    [run_anova, run_ab_test] >> export_report