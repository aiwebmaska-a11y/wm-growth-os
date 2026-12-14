from growth_os.math_stats import (
    aggregate_metrics,
    bayesian_prob_cpa_below,
    bayesian_prob_rate_above,
    compute_linear_slope,
    compute_mer,
)
from growth_os.models import DailyMetric, Platform


def test_bayesian_rate_above():
    # 200 clicks on 10,000 impressions = 2.0% CTR; high probability > 1.2%
    p_high = bayesian_prob_rate_above(200, 10000, 0.012)
    assert p_high > 0.95
    # Low probability > 3.0%
    p_low = bayesian_prob_rate_above(200, 10000, 0.030)
    assert p_low < 0.05


def test_bayesian_cpa_below():
    # Spend 3000 with 15 leads => CPL 200 vs target 350 => strong confidence
    p_good = bayesian_prob_cpa_below(3000.0, 15, 350.0)
    assert p_good > 0.90

    # Spend 3000 with 2 leads => CPL 1500 vs target 350 => very low confidence
    p_bad = bayesian_prob_cpa_below(3000.0, 2, 350.0)
    assert p_bad < 0.10


def test_aggregate_and_mer_and_slope():
    rows = [
        DailyMetric(entity_id="e1", platform=Platform.META, date="2026-12-01", spend=1000, impressions=10000, reach=8000, link_clicks=200, leads=5, revenue=3500),
        DailyMetric(entity_id="e1", platform=Platform.META, date="2026-12-02", spend=1000, impressions=10000, reach=7000, link_clicks=150, leads=4, revenue=2500),
        DailyMetric(entity_id="e1", platform=Platform.META, date="2026-12-03", spend=1000, impressions=10000, reach=6000, link_clicks=100, leads=3, revenue=1500),
    ]
    agg = aggregate_metrics("e1", rows, window_days=3)
    assert agg.spend == 3000.0
    assert agg.leads == 12
    assert agg.cpl == 250.0
    assert agg.roas == 2.5
    assert compute_mer(7500.0, 3000.0) == 2.5
    assert compute_linear_slope([0.02, 0.015, 0.01]) < 0
