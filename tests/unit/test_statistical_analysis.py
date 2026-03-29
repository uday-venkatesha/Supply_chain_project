"""
tests/unit/test_statistical_analysis.py

Unit tests for ANOVA and A/B test statistical functions.
Uses controlled synthetic data with known properties to verify correctness.
"""

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import scipy.stats as stats

sys.path.insert(0, str(Path(__file__).parents[2]))
from analysis.hypothesis_testing.anova_supplier_tiers import (
    compute_tier_summary,
    run_one_way_anova,
    run_kruskal_wallis,
    compute_eta_squared,
    identify_high_delay_tiers,
)
from analysis.ab_testing.procurement_ab_test import (
    descriptive_stats,
    two_sample_ttest,
    mann_whitney_u,
    cohens_d,
    bootstrap_confidence_interval,
    relative_reduction,
)

RNG = np.random.default_rng(seed=42)


# ──────────────────────────────────────────────
# ANOVA tests
# ──────────────────────────────────────────────

class TestANOVA:

    @pytest.fixture
    def clearly_different_groups(self):
        """Three groups with very different means — ANOVA must be significant."""
        return [
            pd.Series(RNG.normal(loc=2.0,  scale=0.5, size=500)),
            pd.Series(RNG.normal(loc=8.0,  scale=0.5, size=500)),
            pd.Series(RNG.normal(loc=15.0, scale=0.5, size=500)),
        ]

    @pytest.fixture
    def identical_groups(self):
        """Three groups from same distribution — ANOVA should not be significant."""
        local_rng = np.random.default_rng(seed=123)
        return [
            pd.Series(local_rng.normal(loc=5.0, scale=1.0, size=500)),
            pd.Series(local_rng.normal(loc=5.0, scale=1.0, size=500)),
            pd.Series(local_rng.normal(loc=5.0, scale=1.0, size=500)),
        ]

    def test_anova_detects_significant_difference(self, clearly_different_groups):
        f_stat, p_value = run_one_way_anova(clearly_different_groups)
        assert p_value < 0.001, f"Expected p < 0.001, got {p_value}"
        assert f_stat > 1.0

    def test_anova_accepts_null_for_identical_groups(self, identical_groups):
        _, p_value = run_one_way_anova(identical_groups)
        assert p_value > 0.05, f"Expected p > 0.05, got {p_value}"

    def test_kruskal_wallis_significant(self, clearly_different_groups):
        h_stat, p_value = run_kruskal_wallis(clearly_different_groups)
        assert p_value < 0.001
        assert h_stat > 0

    def test_eta_squared_large_effect(self, clearly_different_groups):
        df = pd.concat([
            g.rename("delay_days").to_frame().assign(supplier_tier=i)
            for i, g in enumerate(clearly_different_groups)
        ])
        eta_sq = compute_eta_squared(df, "supplier_tier", "delay_days")
        assert eta_sq >= 0.14, f"Expected large effect (η²≥0.14), got {eta_sq}"

    def test_eta_squared_small_effect(self, identical_groups):
        df = pd.concat([
            g.rename("delay_days").to_frame().assign(supplier_tier=i)
            for i, g in enumerate(identical_groups)
        ])
        eta_sq = compute_eta_squared(df, "supplier_tier", "delay_days")
        assert eta_sq < 0.06, f"Expected small effect (η²<0.06), got {eta_sq}"

    def test_eta_squared_range(self):
        """η² must always be between 0 and 1."""
        for _ in range(10):
            groups = [pd.Series(RNG.normal(size=100)) for _ in range(4)]
            df = pd.concat([
                g.rename("val").to_frame().assign(group=i)
                for i, g in enumerate(groups)
            ])
            eta_sq = compute_eta_squared(df, "group", "val")
            assert 0.0 <= eta_sq <= 1.0

    def test_compute_tier_summary_columns(self):
        df = pd.DataFrame({
            "shipment_id":  [f"S{i}" for i in range(100)],
            "supplier_tier": RNG.integers(1, 9, size=100),
            "is_delayed":    RNG.choice([True, False], size=100),
            "delay_days":    RNG.exponential(scale=3, size=100),
            "lead_time_days": RNG.normal(loc=7, scale=2, size=100),
        })
        summary = compute_tier_summary(df)
        required_cols = ["supplier_tier", "n_shipments", "delay_rate_pct",
                         "delay_share_pct", "cumulative_delay_share"]
        for col in required_cols:
            assert col in summary.columns, f"Missing column: {col}"

    def test_identify_high_delay_tiers_returns_list(self):
        summary = pd.DataFrame({
            "supplier_tier":   [1, 2, 3, 4],
            "delay_share_pct": [10.0, 15.0, 35.0, 40.0],
            "total_delayed":   [100, 150, 350, 400],
        })
        tiers = identify_high_delay_tiers(summary, threshold_pct=40.0)
        assert isinstance(tiers, list)
        assert len(tiers) >= 1


# ──────────────────────────────────────────────
# A/B test tests
# ──────────────────────────────────────────────

class TestABTest:

    @pytest.fixture
    def different_groups(self):
        a = pd.Series(RNG.normal(loc=10.0, scale=2.0, size=5_000))
        b = pd.Series(RNG.normal(loc=8.1,  scale=2.0, size=5_000))  # 19% less
        return a, b

    @pytest.fixture
    def same_groups(self):
        a = pd.Series(RNG.normal(loc=10.0, scale=2.0, size=5_000))
        b = pd.Series(RNG.normal(loc=10.0, scale=2.0, size=5_000))
        return a, b

    def test_ttest_detects_difference(self, different_groups):
        a, b = different_groups
        result = two_sample_ttest(a, b)
        assert result["reject_h0"] == True
        assert result["p_value"] < 0.05

    def test_ttest_accepts_null_for_same(self, same_groups):
        a, b = same_groups
        result = two_sample_ttest(a, b)
        assert result["reject_h0"] == False

    def test_mann_whitney_detects_difference(self, different_groups):
        a, b = different_groups
        result = mann_whitney_u(a, b)
        assert result["reject_h0"] == True

    def test_cohens_d_sign(self, different_groups):
        a, b = different_groups
        d = cohens_d(a, b)
        # a has higher mean, so d should be positive
        assert d > 0

    def test_cohens_d_magnitude(self, different_groups):
        a, b = different_groups
        d = cohens_d(a, b)
        # ~1.9 / 2 = ~0.95 → large effect
        assert abs(d) >= 0.5

    def test_bootstrap_ci_excludes_zero_for_different_groups(self, different_groups):
        a, b = different_groups
        result = bootstrap_confidence_interval(a, b, n_iterations=1_000)
        assert result["zero_excluded"] is True

    def test_bootstrap_ci_includes_zero_for_same_groups(self, same_groups):
        a, b = same_groups
        result = bootstrap_confidence_interval(a, b, n_iterations=1_000)
        assert result["zero_excluded"] is False

    def test_bootstrap_ci_observed_diff_correct(self, different_groups):
        a, b = different_groups
        result = bootstrap_confidence_interval(a, b, n_iterations=500)
        expected = round(a.mean() - b.mean(), 4)
        assert abs(result["observed_diff"] - expected) < 0.01

    def test_relative_reduction_positive(self):
        assert relative_reduction(10.0, 8.1) == pytest.approx(19.0, abs=0.1)

    def test_relative_reduction_zero(self):
        assert relative_reduction(10.0, 10.0) == 0.0

    def test_descriptive_stats_keys(self):
        s = pd.Series(RNG.normal(size=100))
        d = descriptive_stats(s, "test")
        for key in ["group", "n", "mean", "median", "std", "p25", "p75", "min", "max"]:
            assert key in d

    def test_descriptive_stats_n(self):
        s = pd.Series(range(250))
        d = descriptive_stats(s, "A")
        assert d["n"] == 250