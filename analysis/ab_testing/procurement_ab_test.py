"""
analysis/ab_testing/procurement_ab_test.py

A/B test: does procurement routing Strategy B reduce lead time vs Strategy A?

Framework:
  - Population: 40K shipments flagged with ab_test_flag = True
  - Treatment groups: routing_strategy ∈ {A, B}, balanced split
  - Primary metric: lead_time_days
  - Secondary metrics: delay_rate, freight_cost_usd
  - Tests: two-sample t-test, Mann-Whitney U, bootstrap CI
  - Power analysis: achieved power given observed effect

Outputs:
  - Console report: p-values, CIs, effect sizes, recommendation
  - data/exports/ab_test_results.csv
  - data/exports/ab_test_bootstrap_ci.csv

Usage:
    python analysis/ab_testing/procurement_ab_test.py
"""

from pathlib import Path

import numpy as np
import pandas as pd
import scipy.stats as stats
from statsmodels.stats.power import TTestIndPower
from dotenv import load_dotenv
from loguru import logger
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

load_dotenv()
console = Console()
OUTPUT_DIR = Path("data/exports")
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

ALPHA = 0.05
N_BOOTSTRAP = 10_000
RNG = np.random.default_rng(seed=42)


# ──────────────────────────────────────────────
# Data loading
# ──────────────────────────────────────────────

def load_ab_data() -> tuple[pd.Series, pd.Series]:
    """Load A/B flagged shipments and return (strategy_a, strategy_b) lead time series."""
    path = Path("data/raw/shipments_raw.csv")
    if not path.exists():
        raise FileNotFoundError("Run `make generate` first.")

    df = pd.read_csv(path, usecols=[
        "shipment_id", "vendor_id", "supplier_tier", "region",
        "lead_time_days", "delay_days", "is_delayed",
        "freight_cost_usd", "shipment_value_usd",
        "ab_test_flag", "routing_strategy"
    ])

    df["ab_test_flag"] = df["ab_test_flag"].astype(str).str.lower().isin(["true", "1"])
    ab_df = df[df["ab_test_flag"] == True].copy()

    logger.info(f"A/B shipments loaded: {len(ab_df):,} total")
    logger.info(f"Strategy A: {(ab_df['routing_strategy'] == 'A').sum():,} | "
                f"Strategy B: {(ab_df['routing_strategy'] == 'B').sum():,}")

    group_a = ab_df[ab_df["routing_strategy"] == "A"]
    group_b = ab_df[ab_df["routing_strategy"] == "B"]
    return group_a, group_b


# ──────────────────────────────────────────────
# Statistical tests
# ──────────────────────────────────────────────

def descriptive_stats(series: pd.Series, label: str) -> dict:
    return {
        "group":  label,
        "n":      len(series),
        "mean":   round(series.mean(), 3),
        "median": round(series.median(), 3),
        "std":    round(series.std(), 3),
        "p25":    round(series.quantile(0.25), 3),
        "p75":    round(series.quantile(0.75), 3),
        "min":    round(series.min(), 3),
        "max":    round(series.max(), 3),
    }


def two_sample_ttest(a: pd.Series, b: pd.Series) -> dict:
    """
    Welch's t-test (does not assume equal variance).
    H0: mean(lead_time_A) == mean(lead_time_B)
    """
    t_stat, p_value = stats.ttest_ind(a, b, equal_var=False, alternative="two-sided")
    return {
        "test":      "welch_t_test",
        "statistic": round(float(t_stat), 4),
        "p_value":   round(float(p_value), 8),
        "reject_h0": p_value < ALPHA,
    }


def mann_whitney_u(a: pd.Series, b: pd.Series) -> dict:
    """
    Non-parametric confirmation. Does not assume normality.
    """
    u_stat, p_value = stats.mannwhitneyu(a, b, alternative="two-sided")
    return {
        "test":      "mann_whitney_u",
        "statistic": round(float(u_stat), 4),
        "p_value":   round(float(p_value), 8),
        "reject_h0": p_value < ALPHA,
    }


def cohens_d(a: pd.Series, b: pd.Series) -> float:
    """
    Cohen's d effect size.
    0.2=small, 0.5=medium, 0.8=large.
    """
    pooled_std = np.sqrt((a.std() ** 2 + b.std() ** 2) / 2)
    d = (a.mean() - b.mean()) / pooled_std
    return round(float(d), 4)


def bootstrap_confidence_interval(
    a: pd.Series, b: pd.Series, n_iterations: int = N_BOOTSTRAP, ci: float = 0.95
) -> dict:
    """
    Bootstrap CI for the mean difference (A - B).
    More robust than parametric CI for non-normal distributions.
    """
    diffs = np.empty(n_iterations)
    for i in range(n_iterations):
        sample_a = RNG.choice(a.values, size=len(a), replace=True)
        sample_b = RNG.choice(b.values, size=len(b), replace=True)
        diffs[i] = sample_a.mean() - sample_b.mean()

    alpha_half = (1 - ci) / 2
    lower = np.percentile(diffs, alpha_half * 100)
    upper = np.percentile(diffs, (1 - alpha_half) * 100)
    return {
        "observed_diff": round(float(a.mean() - b.mean()), 4),
        "ci_lower":      round(float(lower), 4),
        "ci_upper":      round(float(upper), 4),
        "ci_level":      ci,
        "n_bootstrap":   n_iterations,
        "zero_excluded": not (lower <= 0 <= upper),  # True → statistically significant
    }


def compute_achieved_power(a: pd.Series, b: pd.Series) -> float:
    """
    Post-hoc power analysis: given observed effect and sample sizes,
    what power did the test achieve?
    """
    d = abs(cohens_d(a, b))
    n = min(len(a), len(b))
    analysis = TTestIndPower()
    power = analysis.solve_power(effect_size=d, nobs1=n, alpha=ALPHA, ratio=1.0)
    return round(float(power), 4)


def relative_reduction(a_mean: float, b_mean: float) -> float:
    """Percentage reduction from A to B."""
    return round((a_mean - b_mean) / a_mean * 100, 2)


# ──────────────────────────────────────────────
# Secondary metrics
# ──────────────────────────────────────────────

def compare_secondary_metrics(group_a: pd.DataFrame, group_b: pd.DataFrame) -> pd.DataFrame:
    """
    Run t-test on delay_rate and freight_cost_usd as secondary metrics.
    Apply Bonferroni correction for multiple comparisons.
    """
    metrics = {
        "delay_rate":      (group_a["is_delayed"].astype(float), group_b["is_delayed"].astype(float)),
        "freight_cost_usd": (group_a["freight_cost_usd"], group_b["freight_cost_usd"]),
    }
    n_comparisons = len(metrics)
    rows = []
    for metric, (a, b) in metrics.items():
        _, p = stats.ttest_ind(a, b, equal_var=False)
        p_bonferroni = min(p * n_comparisons, 1.0)
        rows.append({
            "metric":          metric,
            "mean_a":          round(float(a.mean()), 4),
            "mean_b":          round(float(b.mean()), 4),
            "raw_p":           round(float(p), 6),
            "bonferroni_p":    round(float(p_bonferroni), 6),
            "significant":     p_bonferroni < ALPHA,
            "relative_change": f"{relative_reduction(a.mean(), b.mean())}%",
        })
    return pd.DataFrame(rows)


# ──────────────────────────────────────────────
# Reporting
# ──────────────────────────────────────────────

def print_ab_report(
    desc_a: dict, desc_b: dict,
    ttest: dict, mwu: dict,
    d: float, power: float,
    bootstrap: dict,
    secondary: pd.DataFrame,
    lead_time_reduction_pct: float,
) -> None:
    console.print(Panel.fit(
        f"""[bold]Primary Metric: lead_time_days[/bold]

[cyan]Descriptive Statistics:[/cyan]
  Strategy A — n={desc_a['n']:,}  mean={desc_a['mean']}d  std={desc_a['std']}d  median={desc_a['median']}d
  Strategy B — n={desc_b['n']:,}  mean={desc_b['mean']}d  std={desc_b['std']}d  median={desc_b['median']}d
  Observed reduction: [bold green]{lead_time_reduction_pct}%[/bold green] (A→B)

[cyan]Welch's t-Test (primary):[/cyan]
  t = {ttest['statistic']}  |  p = {ttest['p_value']}
  {'✓ SIGNIFICANT — reject H0 (lead times differ)' if ttest['reject_h0'] else '✗ Not significant'}

[cyan]Mann-Whitney U (non-parametric confirmation):[/cyan]
  U = {mwu['statistic']}  |  p = {mwu['p_value']}
  {'✓ Confirms t-test result' if mwu['reject_h0'] else '— Does not confirm'}

[cyan]Effect Size:[/cyan]
  Cohen's d = {d}  →  {'Large' if abs(d) >= 0.8 else 'Medium' if abs(d) >= 0.5 else 'Small'} effect
  Achieved power = {power} (target ≥ 0.80)

[cyan]Bootstrap {int(bootstrap['ci_level']*100)}% CI for mean difference (A − B):[/cyan]
  [{bootstrap['ci_lower']}, {bootstrap['ci_upper']}]  |  n_bootstrap={bootstrap['n_bootstrap']:,}
  Zero excluded: {'✓ YES — significant' if bootstrap['zero_excluded'] else '✗ NO — not significant'}

[cyan]Recommendation:[/cyan]
  {'✓ ADOPT Strategy B — statistically significant lead time reduction of ' + str(lead_time_reduction_pct) + '%' if ttest['reject_h0'] and bootstrap['zero_excluded'] else '— Results inconclusive, do not adopt'}
""",
        title="[bold green]A/B Test Results — Procurement Routing Strategy",
        border_style="green",
    ))

    table = Table(title="Secondary Metrics (Bonferroni-corrected)", show_lines=True)
    for col in secondary.columns:
        table.add_column(col, justify="right")
    for _, row in secondary.iterrows():
        table.add_row(*[str(v) for v in row])
    console.print(table)


# ──────────────────────────────────────────────
# Main
# ──────────────────────────────────────────────

def main() -> None:
    console.rule("[bold]A/B Test — Procurement Routing Strategies")

    group_a, group_b = load_ab_data()

    lead_a = group_a["lead_time_days"]
    lead_b = group_b["lead_time_days"]

    # Descriptive
    desc_a = descriptive_stats(lead_a, "A")
    desc_b = descriptive_stats(lead_b, "B")

    # Tests
    ttest   = two_sample_ttest(lead_a, lead_b)
    mwu     = mann_whitney_u(lead_a, lead_b)
    d       = cohens_d(lead_a, lead_b)
    power   = compute_achieved_power(lead_a, lead_b)

    # Bootstrap CI
    logger.info(f"Running {N_BOOTSTRAP:,} bootstrap iterations...")
    bootstrap = bootstrap_confidence_interval(lead_a, lead_b)

    # Lead time reduction %
    lead_reduction = relative_reduction(desc_a["mean"], desc_b["mean"])

    # Secondary metrics
    secondary = compare_secondary_metrics(group_a, group_b)

    # Report
    print_ab_report(desc_a, desc_b, ttest, mwu, d, power, bootstrap, secondary, lead_reduction)

    # Export
    results_df = pd.DataFrame([
        {**ttest, "metric": "lead_time_days"},
        {**mwu,   "metric": "lead_time_days"},
        {"test": "cohens_d",          "statistic": d,     "p_value": None, "reject_h0": None, "metric": "lead_time_days"},
        {"test": "achieved_power",    "statistic": power, "p_value": None, "reject_h0": power >= 0.80, "metric": "lead_time_days"},
        {"test": "lead_reduction_pct","statistic": lead_reduction, "p_value": None, "reject_h0": None, "metric": "lead_time_days"},
    ])
    results_df.to_csv(OUTPUT_DIR / "ab_test_results.csv", index=False)

    bootstrap_df = pd.DataFrame([bootstrap])
    bootstrap_df.to_csv(OUTPUT_DIR / "ab_test_bootstrap_ci.csv", index=False)
    secondary.to_csv(OUTPUT_DIR / "ab_test_secondary_metrics.csv", index=False)

    logger.info(f"Exported A/B results → {OUTPUT_DIR}/ab_test_results.csv")
    console.print("\n[green]✓ A/B test analysis complete[/green]")


if __name__ == "__main__":
    main()