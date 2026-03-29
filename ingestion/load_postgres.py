"""
ingestion/load_postgres.py

Bulk-loads raw CSVs into PostgreSQL raw schema.
- Creates raw schema + tables if not present
- Uses COPY for high-speed bulk load (vs row-by-row INSERT)
- Logs row counts and load times per table
- Idempotent: truncate-then-load by default, append with --mode append

Usage:
    python ingestion/load_postgres.py --input-dir data/raw/
    make load
"""

import argparse
import io
import os
import time
from pathlib import Path

import pandas as pd
import psycopg2
from dotenv import load_dotenv
from loguru import logger
from rich.console import Console

load_dotenv()
console = Console()


# ──────────────────────────────────────────────
# Schema definitions (DDL)
# ──────────────────────────────────────────────

DDL = """
CREATE SCHEMA IF NOT EXISTS raw;

CREATE TABLE IF NOT EXISTS raw.vendors (
    vendor_id           TEXT PRIMARY KEY,
    vendor_name         TEXT NOT NULL,
    country             TEXT,
    region              TEXT,
    supplier_tier       INTEGER,
    tier_label          TEXT,
    product_category    TEXT,
    contract_start      DATE,
    is_active           BOOLEAN,
    annual_spend_usd    NUMERIC(18,2),
    quality_score       NUMERIC(5,1),
    created_at          TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS raw.shipments (
    shipment_id         TEXT PRIMARY KEY,
    vendor_id           TEXT REFERENCES raw.vendors(vendor_id),
    region              TEXT,
    product_category    TEXT,
    ship_date           DATE,
    scheduled_delivery  DATE,
    actual_delivery     DATE,
    lead_time_days      NUMERIC(6,1),
    delay_days          NUMERIC(6,1),
    is_delayed          BOOLEAN,
    disruption_type     TEXT,
    shipment_value_usd  NUMERIC(18,2),
    freight_cost_usd    NUMERIC(18,2),
    supplier_tier       INTEGER,
    ab_test_flag        BOOLEAN,
    routing_strategy    TEXT,
    created_at          TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS raw.inventory (
    inventory_id        TEXT PRIMARY KEY,
    vendor_id           TEXT REFERENCES raw.vendors(vendor_id),
    sku                 TEXT,
    product_category    TEXT,
    snapshot_date       DATE,
    quantity_on_hand    INTEGER,
    quantity_on_order   INTEGER,
    days_of_supply      NUMERIC(6,1),
    stockout_flag       BOOLEAN,
    warehouse_location  TEXT,
    unit_cost_usd       NUMERIC(12,2),
    created_at          TIMESTAMPTZ DEFAULT NOW()
);

-- Indexes for dbt model performance
CREATE INDEX IF NOT EXISTS idx_shipments_vendor_id    ON raw.shipments(vendor_id);
CREATE INDEX IF NOT EXISTS idx_shipments_ship_date    ON raw.shipments(ship_date);
CREATE INDEX IF NOT EXISTS idx_shipments_supplier_tier ON raw.shipments(supplier_tier);
CREATE INDEX IF NOT EXISTS idx_shipments_ab_flag      ON raw.shipments(ab_test_flag);
CREATE INDEX IF NOT EXISTS idx_inventory_vendor_id    ON raw.inventory(vendor_id);
CREATE INDEX IF NOT EXISTS idx_inventory_snapshot     ON raw.inventory(snapshot_date);
"""


# ──────────────────────────────────────────────
# Connection
# ──────────────────────────────────────────────

def get_connection() -> psycopg2.extensions.connection:
    return psycopg2.connect(
        host=os.getenv("POSTGRES_HOST", "localhost"),
        port=int(os.getenv("POSTGRES_PORT", 5432)),
        dbname=os.getenv("POSTGRES_DB", "supply_chain"),
        user=os.getenv("POSTGRES_USER", "postgres"),
        password=os.getenv("POSTGRES_PASSWORD", ""),
    )


# ──────────────────────────────────────────────
# Loader
# ──────────────────────────────────────────────

def setup_schema(conn: psycopg2.extensions.connection) -> None:
    """Create raw schema and tables."""
    with conn.cursor() as cur:
        cur.execute(DDL)
    conn.commit()
    logger.info("Raw schema and tables created/verified")


def bulk_load_table(
    conn: psycopg2.extensions.connection,
    csv_path: Path,
    table: str,
    mode: str = "truncate",
) -> int:
    """
    Load CSV into table using COPY (fastest PostgreSQL bulk load method).
    Returns number of rows loaded.
    """
    logger.info(f"Loading {csv_path.name} → {table} (mode={mode})")
    start = time.time()

    df = pd.read_csv(csv_path)
    n_rows = len(df)

    with conn.cursor() as cur:
        if mode == "truncate":
            cur.execute(f"TRUNCATE TABLE {table} CASCADE;")
            logger.debug(f"Truncated {table}")

        # Write DataFrame to in-memory CSV buffer → COPY
        buffer = io.StringIO()
        df.to_csv(buffer, index=False, header=True)
        buffer.seek(0)

        cur.copy_expert(
            f"COPY {table} FROM STDIN WITH CSV HEADER NULL ''",
            buffer,
        )

    conn.commit()
    elapsed = round(time.time() - start, 1)
    rate = round(n_rows / elapsed / 1000, 1) if elapsed > 0 else 0
    logger.info(f"✓ {table}: {n_rows:,} rows loaded in {elapsed}s ({rate}K rows/s)")
    return n_rows


# ──────────────────────────────────────────────
# Main
# ──────────────────────────────────────────────

TABLE_MAP = {
    "vendors_raw.csv":   "raw.vendors",
    "shipments_raw.csv": "raw.shipments",
    "inventory_raw.csv": "raw.inventory",
}


def main(input_dir: str, mode: str = "truncate") -> None:
    input_path = Path(input_dir)
    console.rule("[bold]PostgreSQL Bulk Loader")

    conn = get_connection()
    logger.info("Connected to PostgreSQL")

    setup_schema(conn)

    total_rows = 0
    total_start = time.time()

    # Load in dependency order: vendors first (FK parent)
    for filename, table in TABLE_MAP.items():
        csv_path = input_path / filename
        if not csv_path.exists():
            logger.error(f"File not found: {csv_path}. Run `make generate` first.")
            continue
        n = bulk_load_table(conn, csv_path, table, mode=mode)
        total_rows += n

    conn.close()
    total_elapsed = round(time.time() - total_start, 1)
    console.print(f"\n[green]✓ Load complete: {total_rows:,} total rows in {total_elapsed}s[/green]")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--input-dir", type=str, default="data/raw/")
    parser.add_argument("--mode", choices=["truncate", "append"], default="truncate")
    args = parser.parse_args()
    main(input_dir=args.input_dir, mode=args.mode)