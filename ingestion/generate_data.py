"""
ingestion/generate_data.py

Synthetic supply chain data generator.
Produces 3 source-system CSVs: vendors, shipments, inventory.
Designed to mirror realistic distributions — baked-in delay skew
across supplier tiers so downstream ANOVA has signal to find.

Usage:
    python ingestion/generate_data.py --records 2000000 --output-dir data/raw/
    make generate
"""

import argparse
import os
import time
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
from dotenv import load_dotenv
from faker import Faker
from loguru import logger
from rich.console import Console
from rich.progress import Progress, SpinnerColumn, BarColumn, TextColumn, TimeElapsedColumn

load_dotenv()
console = Console()
fake = Faker()

# ──────────────────────────────────────────────
# Configuration
# ──────────────────────────────────────────────

RANDOM_SEED = int(os.getenv("RANDOM_SEED", 42))
np.random.seed(RANDOM_SEED)
Faker.seed(RANDOM_SEED)

NUM_VENDORS = int(os.getenv("NUM_VENDORS", 500))

REGIONS = ["North America", "Europe", "Asia Pacific", "Latin America", "Middle East", "Africa"]

PRODUCT_CATEGORIES = [
    "Electronics", "Automotive", "Pharmaceuticals",
    "Consumer Goods", "Industrial", "Chemicals", "Textiles", "Food & Beverage"
]

# Tier config: 8 tiers with distinct delay probability and lead time distributions
# This is the core signal for ANOVA — tiers 6-8 are intentionally high-delay
SUPPLIER_TIERS = {
    1: {"label": "Strategic",      "delay_prob": 0.04, "lead_time_mu": 3.2,  "lead_time_sigma": 0.5, "cost_factor": 1.6},
    2: {"label": "Preferred",      "delay_prob": 0.07, "lead_time_mu": 4.1,  "lead_time_sigma": 0.8, "cost_factor": 1.4},
    3: {"label": "Approved",       "delay_prob": 0.11, "lead_time_mu": 5.5,  "lead_time_sigma": 1.0, "cost_factor": 1.2},
    4: {"label": "Qualified",      "delay_prob": 0.16, "lead_time_mu": 7.0,  "lead_time_sigma": 1.5, "cost_factor": 1.0},
    5: {"label": "Conditional",    "delay_prob": 0.23, "lead_time_mu": 9.2,  "lead_time_sigma": 2.0, "cost_factor": 0.9},
    6: {"label": "Probationary",   "delay_prob": 0.34, "lead_time_mu": 12.5, "lead_time_sigma": 3.0, "cost_factor": 0.8},
    7: {"label": "Under Review",   "delay_prob": 0.47, "lead_time_mu": 16.0, "lead_time_sigma": 4.5, "cost_factor": 0.7},
    8: {"label": "Non-Compliant",  "delay_prob": 0.61, "lead_time_mu": 22.0, "lead_time_sigma": 6.0, "cost_factor": 0.6},
}

# Tier weight distribution — tiers 1-4 hold most vendor volume, reflecting reality
TIER_WEIGHTS = [0.05, 0.12, 0.18, 0.22, 0.18, 0.12, 0.08, 0.05]

DISRUPTION_TYPES = [
    "Port Congestion", "Customs Delay", "Carrier Capacity",
    "Weather Event", "Supplier Stockout", "Quality Hold",
    "Documentation Error", "None"
]


# ──────────────────────────────────────────────
# Generator functions
# ──────────────────────────────────────────────

def generate_vendors(n: int = NUM_VENDORS) -> pd.DataFrame:
    """Generate vendor master table with tier assignments."""
    logger.info(f"Generating {n} vendor records...")

    tiers = np.random.choice(range(1, 9), size=n, p=TIER_WEIGHTS)

    records = []
    for i in range(n):
        tier = int(tiers[i])
        tier_cfg = SUPPLIER_TIERS[tier]
        records.append({
            "vendor_id":         f"VND-{i+1:05d}",
            "vendor_name":       fake.company(),
            "country":           fake.country(),
            "region":            np.random.choice(REGIONS),
            "supplier_tier":     tier,
            "tier_label":        tier_cfg["label"],
            "product_category":  np.random.choice(PRODUCT_CATEGORIES),
            "contract_start":    fake.date_between(start_date="-5y", end_date="-1y"),
            "is_active":         np.random.choice([True, False], p=[0.92, 0.08]),
            "annual_spend_usd":  round(np.random.lognormal(mean=12.5, sigma=1.8), 2),
            "quality_score":     round(np.clip(np.random.normal(75 - tier * 5, 8), 20, 100), 1),
            "created_at":        datetime.utcnow().isoformat(),
        })

    df = pd.DataFrame(records)
    logger.info(f"Vendor tier distribution:\n{df['supplier_tier'].value_counts().sort_index()}")
    return df


def generate_shipments(vendors_df: pd.DataFrame, n: int = 2_000_000) -> pd.DataFrame:
    """
    Generate shipment records with delay distributions keyed to supplier tier.
    This is the primary fact table — 2M rows, ~40K flagged for A/B routing test.
    """
    logger.info(f"Generating {n:,} shipment records (this takes ~60s)...")

    vendor_ids    = vendors_df["vendor_id"].values
    vendor_tiers  = vendors_df.set_index("vendor_id")["supplier_tier"].to_dict()
    vendor_regions = vendors_df.set_index("vendor_id")["region"].to_dict()

    # Sample vendor IDs with replacement, weighted toward higher-volume tiers
    tier_to_weight = {row["vendor_id"]: 1 / SUPPLIER_TIERS[row["supplier_tier"]]["cost_factor"]
                      for _, row in vendors_df.iterrows()}
    weights = np.array([tier_to_weight[v] for v in vendor_ids])
    weights = weights / weights.sum()

    sampled_vendors = np.random.choice(vendor_ids, size=n, p=weights)

    # Base ship dates spanning 3 years
    base_date = datetime(2021, 1, 1)
    ship_offsets = np.random.randint(0, 365 * 3, size=n)
    ship_dates = [base_date + timedelta(days=int(d)) for d in ship_offsets]

    # A/B test flag: 40K shipments randomly assigned to routing strategy test
    ab_mask = np.zeros(n, dtype=bool)
    ab_indices = np.random.choice(n, size=min(n, 40_000), replace=False)
    ab_mask[ab_indices] = True
    ab_strategy = np.where(ab_mask, np.random.choice(["A", "B"], size=n, p=[0.5, 0.5]), None)

    records = []
    chunk_size = 100_000

    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        TextColumn("{task.completed:,}/{task.total:,}"),
        TimeElapsedColumn(),
    ) as progress:
        task = progress.add_task("Generating shipments...", total=n)

        for start in range(0, n, chunk_size):
            end = min(start + chunk_size, n)
            chunk_vendors = sampled_vendors[start:end]

            chunk = []
            for i, vendor_id in enumerate(chunk_vendors):
                idx = start + i
                tier = vendor_tiers[vendor_id]
                tier_cfg = SUPPLIER_TIERS[tier]

                ship_date = ship_dates[idx]
                lead_time = max(1, round(np.random.normal(tier_cfg["lead_time_mu"], tier_cfg["lead_time_sigma"]), 1))
                scheduled_delivery = ship_date + timedelta(days=lead_time)

                # Delay logic: binary delay flag + days delayed drawn from exponential
                is_delayed = np.random.random() < tier_cfg["delay_prob"]
                delay_days = max(0.1, round(np.random.exponential(scale=tier_cfg["lead_time_mu"] * 0.4), 1)) if is_delayed else 0.0
                actual_delivery = scheduled_delivery + timedelta(days=delay_days) if is_delayed else scheduled_delivery

                # A/B strategy: Strategy B reduces lead time 19% for assigned shipments
                strategy = ab_strategy[idx]
                if strategy == "B" and ab_mask[idx]:
                    lead_time = round(lead_time * 0.81, 1)
                    actual_delivery = ship_date + timedelta(days=lead_time + delay_days)

                disruption = (
                    np.random.choice(DISRUPTION_TYPES[:-1])
                    if is_delayed
                    else "None"
                )

                chunk.append({
                    "shipment_id":          f"SHP-{idx+1:07d}",
                    "vendor_id":            vendor_id,
                    "region":               vendor_regions[vendor_id],
                    "product_category":     np.random.choice(PRODUCT_CATEGORIES),
                    "ship_date":            ship_date.date().isoformat(),
                    "scheduled_delivery":   scheduled_delivery.date().isoformat(),
                    "actual_delivery":      actual_delivery.date().isoformat(),
                    "lead_time_days":       lead_time,
                    "delay_days":           delay_days,
                    "is_delayed":           is_delayed,
                    "disruption_type":      disruption,
                    "shipment_value_usd":   round(np.random.lognormal(mean=8.5, sigma=1.5), 2),
                    "freight_cost_usd":     round(np.random.lognormal(mean=6.0, sigma=1.2), 2),
                    "supplier_tier":        tier,
                    "ab_test_flag":         ab_mask[idx],
                    "routing_strategy":     strategy if ab_mask[idx] else None,
                    "created_at":           datetime.utcnow().isoformat(),
                })

            records.extend(chunk)
            progress.advance(task, end - start)

    return pd.DataFrame(records)


def generate_inventory(vendors_df: pd.DataFrame, n_records: int = 500_000) -> pd.DataFrame:
    """Generate inventory snapshot records (3rd source system)."""
    logger.info(f"Generating {n_records:,} inventory records...")

    vendor_ids = vendors_df["vendor_id"].values
    base_date = datetime(2021, 1, 1)

    records = [{
        "inventory_id":         f"INV-{i+1:07d}",
        "vendor_id":            np.random.choice(vendor_ids),
        "sku":                  f"SKU-{np.random.randint(1000, 9999)}",
        "product_category":     np.random.choice(PRODUCT_CATEGORIES),
        "snapshot_date":        (base_date + timedelta(days=np.random.randint(0, 365 * 3))).date().isoformat(),
        "quantity_on_hand":     int(np.random.lognormal(mean=5.5, sigma=1.5)),
        "quantity_on_order":    int(np.random.lognormal(mean=4.5, sigma=1.5)),
        "days_of_supply":       round(np.random.exponential(scale=30), 1),
        "stockout_flag":        np.random.random() < 0.08,
        "warehouse_location":   np.random.choice(REGIONS),
        "unit_cost_usd":        round(np.random.lognormal(mean=4.0, sigma=1.5), 2),
        "created_at":           datetime.utcnow().isoformat(),
    } for i in range(n_records)]

    return pd.DataFrame(records)


# ──────────────────────────────────────────────
# Main entry point
# ──────────────────────────────────────────────

def main(records: int, output_dir: str) -> None:
    output_path = Path(output_dir)
    output_path.mkdir(parents=True, exist_ok=True)

    console.rule("[bold]Supply Chain Data Generator")
    start = time.time()

    # 1. Vendors
    vendors_df = generate_vendors(NUM_VENDORS)
    vendors_path = output_path / "vendors_raw.csv"
    vendors_df.to_csv(vendors_path, index=False)
    logger.info(f"Saved vendors → {vendors_path} ({len(vendors_df):,} rows)")

    # 2. Shipments
    shipments_df = generate_shipments(vendors_df, n=records)
    shipments_path = output_path / "shipments_raw.csv"
    shipments_df.to_csv(shipments_path, index=False)
    logger.info(f"Saved shipments → {shipments_path} ({len(shipments_df):,} rows)")

    # 3. Inventory
    inventory_df = generate_inventory(vendors_df, n_records=records // 4)
    inventory_path = output_path / "inventory_raw.csv"
    inventory_df.to_csv(inventory_path, index=False)
    logger.info(f"Saved inventory → {inventory_path} ({len(inventory_df):,} rows)")

    elapsed = round(time.time() - start, 1)
    console.print(f"\n[green]✓ Generation complete in {elapsed}s[/green]")
    console.print(f"  Vendors:   {len(vendors_df):>10,} rows → {vendors_path}")
    console.print(f"  Shipments: {len(shipments_df):>10,} rows → {shipments_path}")
    console.print(f"  Inventory: {len(inventory_df):>10,} rows → {inventory_path}")

    # Quick sanity stats
    delay_rate = shipments_df["is_delayed"].mean()
    ab_shipments = shipments_df["ab_test_flag"].sum()
    console.print(f"\n[dim]Overall delay rate: {delay_rate:.1%} | A/B test shipments: {ab_shipments:,}[/dim]")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Generate synthetic supply chain data")
    parser.add_argument("--records",    type=int, default=2_000_000, help="Number of shipment records")
    parser.add_argument("--output-dir", type=str, default="data/raw/",  help="Output directory for CSVs")
    args = parser.parse_args()
    main(records=args.records, output_dir=args.output_dir)