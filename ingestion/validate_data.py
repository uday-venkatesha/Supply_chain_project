"""
ingestion/validate_data.py

Pre-load data quality validation.
Checks schema, nulls, referential integrity, value ranges.
Fails loudly on critical violations — never load dirty data.

Usage:
    python ingestion/validate_data.py --input-dir data/raw/
    make validate
"""

import argparse
import sys
from pathlib import Path
from dataclasses import dataclass, field
from typing import Any

import pandas as pd
from loguru import logger
from rich.console import Console
from rich.table import Table

console = Console()


# ──────────────────────────────────────────────
# Expectation framework (lightweight GE-style)
# ──────────────────────────────────────────────

@dataclass
class CheckResult:
    name: str
    passed: bool
    detail: str
    critical: bool = True


@dataclass
class ValidationReport:
    dataset: str
    checks: list[CheckResult] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return all(c.passed for c in self.checks if c.critical)

    @property
    def n_failed(self) -> int:
        return sum(1 for c in self.checks if not c.passed)


def expect_no_nulls(df: pd.DataFrame, col: str, critical: bool = True) -> CheckResult:
    null_count = df[col].isnull().sum()
    return CheckResult(
        name=f"no_nulls:{col}",
        passed=null_count == 0,
        detail=f"{null_count:,} nulls found" if null_count else "OK",
        critical=critical,
    )


def expect_unique(df: pd.DataFrame, col: str) -> CheckResult:
    dupes = df[col].duplicated().sum()
    return CheckResult(
        name=f"unique:{col}",
        passed=dupes == 0,
        detail=f"{dupes:,} duplicates found" if dupes else "OK",
    )


def expect_values_in_set(df: pd.DataFrame, col: str, valid_values: set, critical: bool = True) -> CheckResult:
    invalid = ~df[col].isin(valid_values)
    n_invalid = invalid.sum()
    return CheckResult(
        name=f"values_in_set:{col}",
        passed=n_invalid == 0,
        detail=f"{n_invalid:,} invalid values: {df.loc[invalid, col].unique()[:5].tolist()}" if n_invalid else "OK",
        critical=critical,
    )


def expect_range(df: pd.DataFrame, col: str, min_val: Any, max_val: Any, critical: bool = True) -> CheckResult:
    out = ((df[col] < min_val) | (df[col] > max_val)).sum()
    return CheckResult(
        name=f"range:{col}",
        passed=out == 0,
        detail=f"{out:,} values outside [{min_val}, {max_val}]" if out else "OK",
        critical=critical,
    )


def expect_referential_integrity(
    df: pd.DataFrame, fk_col: str, ref_df: pd.DataFrame, pk_col: str
) -> CheckResult:
    orphans = ~df[fk_col].isin(ref_df[pk_col])
    n_orphans = orphans.sum()
    return CheckResult(
        name=f"fk_integrity:{fk_col}→{pk_col}",
        passed=n_orphans == 0,
        detail=f"{n_orphans:,} orphaned foreign keys" if n_orphans else "OK",
    )


def expect_row_count(df: pd.DataFrame, min_rows: int, max_rows: int) -> CheckResult:
    n = len(df)
    passed = min_rows <= n <= max_rows
    return CheckResult(
        name="row_count",
        passed=passed,
        detail=f"{n:,} rows (expected {min_rows:,}–{max_rows:,})",
    )


# ──────────────────────────────────────────────
# Dataset-specific validations
# ──────────────────────────────────────────────

VALID_TIERS = {1, 2, 3, 4, 5, 6, 7, 8}
VALID_REGIONS = {"North America", "Europe", "Asia Pacific", "Latin America", "Middle East", "Africa"}
VALID_STRATEGIES = {"A", "B", None}
VALID_DISRUPTIONS = {
    "Port Congestion", "Customs Delay", "Carrier Capacity",
    "Weather Event", "Supplier Stockout", "Quality Hold",
    "Documentation Error", "None"
}


def validate_vendors(df: pd.DataFrame) -> ValidationReport:
    report = ValidationReport(dataset="vendors_raw")
    report.checks.extend([
        expect_row_count(df, min_rows=100, max_rows=10_000),
        expect_unique(df, "vendor_id"),
        expect_no_nulls(df, "vendor_id"),
        expect_no_nulls(df, "vendor_name"),
        expect_no_nulls(df, "supplier_tier"),
        expect_values_in_set(df, "supplier_tier", VALID_TIERS),
        expect_values_in_set(df, "region", VALID_REGIONS),
        expect_range(df, "quality_score", 0, 100),
        expect_range(df, "annual_spend_usd", 0, 1e9),
    ])
    return report


def validate_shipments(df: pd.DataFrame, vendors_df: pd.DataFrame) -> ValidationReport:
    report = ValidationReport(dataset="shipments_raw")
    report.checks.extend([
        expect_row_count(df, min_rows=100_000, max_rows=10_000_000),
        expect_unique(df, "shipment_id"),
        expect_no_nulls(df, "shipment_id"),
        expect_no_nulls(df, "vendor_id"),
        expect_no_nulls(df, "ship_date"),
        expect_no_nulls(df, "is_delayed"),
        expect_referential_integrity(df, "vendor_id", vendors_df, "vendor_id"),
        expect_values_in_set(df, "supplier_tier", VALID_TIERS),
        expect_values_in_set(df, "disruption_type", VALID_DISRUPTIONS, critical=False),
        expect_range(df, "delay_days", 0, 365),
        expect_range(df, "lead_time_days", 0, 120),
        expect_range(df, "shipment_value_usd", 0, 1e7),
        CheckResult(
            name="ab_test_coverage",
            passed=df["ab_test_flag"].sum() >= 10_000,
            detail=f"A/B flagged: {df['ab_test_flag'].sum():,}",
            critical=False,
        ),
    ])
    return report


def validate_inventory(df: pd.DataFrame, vendors_df: pd.DataFrame) -> ValidationReport:
    report = ValidationReport(dataset="inventory_raw")
    report.checks.extend([
        expect_row_count(df, min_rows=10_000, max_rows=5_000_000),
        expect_unique(df, "inventory_id"),
        expect_no_nulls(df, "inventory_id"),
        expect_no_nulls(df, "vendor_id"),
        expect_referential_integrity(df, "vendor_id", vendors_df, "vendor_id"),
        expect_range(df, "quantity_on_hand", 0, 1_000_000),
        expect_range(df, "days_of_supply", 0, 365, critical=False),
        expect_range(df, "unit_cost_usd", 0, 100_000),
    ])
    return report


# ──────────────────────────────────────────────
# Reporting
# ──────────────────────────────────────────────

def print_report(report: ValidationReport) -> None:
    table = Table(title=f"[bold]{report.dataset}[/bold]", show_lines=True)
    table.add_column("Check", style="dim")
    table.add_column("Status", justify="center")
    table.add_column("Detail")
    table.add_column("Critical", justify="center")

    for check in report.checks:
        status = "[green]PASS[/green]" if check.passed else "[red]FAIL[/red]"
        critical = "●" if check.critical else "○"
        table.add_row(check.name, status, check.detail, critical)

    console.print(table)

    if report.passed:
        console.print(f"[green]✓ {report.dataset}: all critical checks passed[/green]\n")
    else:
        console.print(f"[red]✗ {report.dataset}: {report.n_failed} checks failed[/red]\n")


# ──────────────────────────────────────────────
# Main
# ──────────────────────────────────────────────

def main(input_dir: str) -> None:
    input_path = Path(input_dir)
    console.rule("[bold]Data Quality Validation")

    # Load
    logger.info("Loading raw CSVs...")
    vendors_df   = pd.read_csv(input_path / "vendors_raw.csv")
    shipments_df = pd.read_csv(input_path / "shipments_raw.csv")
    inventory_df = pd.read_csv(input_path / "inventory_raw.csv")

    # Validate
    reports = [
        validate_vendors(vendors_df),
        validate_shipments(shipments_df, vendors_df),
        validate_inventory(inventory_df, vendors_df),
    ]

    # Print results
    for report in reports:
        print_report(report)

    # Exit code for CI
    all_passed = all(r.passed for r in reports)
    if not all_passed:
        console.print("[bold red]VALIDATION FAILED — do not proceed with load[/bold red]")
        sys.exit(1)
    else:
        console.print("[bold green]All validations passed — safe to load[/bold green]")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--input-dir", type=str, default="data/raw/")
    args = parser.parse_args()
    main(input_dir=args.input_dir)