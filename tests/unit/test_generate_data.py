"""
tests/unit/test_generate_data.py

Unit tests for the synthetic data generator.
Tests data shape, distributions, referential integrity, and A/B flag coverage.
"""

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).parents[2]))
from ingestion.generate_data import (
    generate_vendors,
    generate_shipments,
    generate_inventory,
    SUPPLIER_TIERS,
    NUM_VENDORS,
)

np.random.seed(42)


# ──────────────────────────────────────────────
# Fixtures
# ──────────────────────────────────────────────

@pytest.fixture(scope="module")
def vendors_df():
    return generate_vendors(n=200)


@pytest.fixture(scope="module")
def shipments_df(vendors_df):
    return generate_shipments(vendors_df, n=10_000)


@pytest.fixture(scope="module")
def inventory_df(vendors_df):
    return generate_inventory(vendors_df, n_records=2_000)


# ──────────────────────────────────────────────
# Vendor tests
# ──────────────────────────────────────────────

class TestVendors:
    def test_row_count(self, vendors_df):
        assert len(vendors_df) == 200

    def test_no_null_vendor_ids(self, vendors_df):
        assert vendors_df["vendor_id"].isnull().sum() == 0

    def test_vendor_ids_unique(self, vendors_df):
        assert vendors_df["vendor_id"].nunique() == len(vendors_df)

    def test_vendor_id_format(self, vendors_df):
        assert vendors_df["vendor_id"].str.startswith("VND-").all()

    def test_supplier_tiers_valid(self, vendors_df):
        assert vendors_df["supplier_tier"].isin(range(1, 9)).all()

    def test_all_8_tiers_represented(self, vendors_df):
        # With 200 vendors, all 8 tiers should appear
        assert vendors_df["supplier_tier"].nunique() == 8

    def test_quality_score_range(self, vendors_df):
        assert vendors_df["quality_score"].between(0, 100).all()

    def test_annual_spend_positive(self, vendors_df):
        assert (vendors_df["annual_spend_usd"] > 0).all()

    def test_tier_label_matches_tier(self, vendors_df):
        for tier, cfg in SUPPLIER_TIERS.items():
            mask = vendors_df["supplier_tier"] == tier
            assert (vendors_df.loc[mask, "tier_label"] == cfg["label"]).all()


# ──────────────────────────────────────────────
# Shipment tests
# ──────────────────────────────────────────────

class TestShipments:
    def test_row_count(self, shipments_df):
        assert len(shipments_df) == 10_000

    def test_no_null_shipment_ids(self, shipments_df):
        assert shipments_df["shipment_id"].isnull().sum() == 0

    def test_shipment_ids_unique(self, shipments_df):
        assert shipments_df["shipment_id"].nunique() == len(shipments_df)

    def test_all_vendor_ids_in_shipments(self, shipments_df, vendors_df):
        orphans = ~shipments_df["vendor_id"].isin(vendors_df["vendor_id"])
        assert orphans.sum() == 0

    def test_delay_days_non_negative(self, shipments_df):
        assert (shipments_df["delay_days"] >= 0).all()

    def test_lead_time_positive(self, shipments_df):
        assert (shipments_df["lead_time_days"] > 0).all()

    def test_delayed_flag_consistent(self, shipments_df):
        # is_delayed=True should have delay_days > 0
        delayed_mask = shipments_df["is_delayed"].astype(str).str.lower() == "true"
        assert (shipments_df.loc[delayed_mask, "delay_days"] > 0).all()

    def test_ab_flag_present(self, shipments_df):
        ab_count = shipments_df["ab_test_flag"].astype(str).str.lower().isin(["true", "1"]).sum()
        # With 10K records, roughly 200 should be flagged (40K/2M * 10K)
        assert ab_count > 0

    def test_tier_delay_rates_increase_with_tier(self, shipments_df):
        """Higher tier number should have higher delay rate — validates generator logic."""
        delay_by_tier = (
            shipments_df.groupby("supplier_tier")["is_delayed"]
            .apply(lambda x: x.astype(str).str.lower().isin(["true", "1"]).mean())
            .sort_index()
        )
        # Each tier should have higher delay rate than the previous (allow small tolerance)
        for i in range(len(delay_by_tier) - 1):
            assert delay_by_tier.iloc[i] <= delay_by_tier.iloc[i + 1] + 0.05, (
                f"Tier {delay_by_tier.index[i]} delay rate {delay_by_tier.iloc[i]:.3f} "
                f"exceeds tier {delay_by_tier.index[i+1]} rate {delay_by_tier.iloc[i+1]:.3f}"
            )

    def test_shipment_values_positive(self, shipments_df):
        assert (shipments_df["shipment_value_usd"] > 0).all()

    def test_freight_costs_positive(self, shipments_df):
        assert (shipments_df["freight_cost_usd"] > 0).all()

    def test_disruption_type_on_delayed_only(self, shipments_df):
        """Non-delayed shipments should have disruption_type = 'None'."""
        not_delayed = shipments_df[
            shipments_df["is_delayed"].astype(str).str.lower() == "false"
        ]
        assert (not_delayed["disruption_type"] == "None").all()


# ──────────────────────────────────────────────
# Inventory tests
# ──────────────────────────────────────────────

class TestInventory:
    def test_row_count(self, inventory_df):
        assert len(inventory_df) == 2_000

    def test_inventory_ids_unique(self, inventory_df):
        assert inventory_df["inventory_id"].nunique() == len(inventory_df)

    def test_vendor_referential_integrity(self, inventory_df, vendors_df):
        orphans = ~inventory_df["vendor_id"].isin(vendors_df["vendor_id"])
        assert orphans.sum() == 0

    def test_quantity_on_hand_non_negative(self, inventory_df):
        assert (inventory_df["quantity_on_hand"] >= 0).all()

    def test_days_of_supply_non_negative(self, inventory_df):
        assert (inventory_df["days_of_supply"] >= 0).all()

    def test_unit_cost_positive(self, inventory_df):
        assert (inventory_df["unit_cost_usd"] > 0).all()