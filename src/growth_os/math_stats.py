"""Statistical confidence, Bayesian probability, MER, and aggregation math.

Uses exact pure-Python Beta-Binomial and Gamma-Poisson posteriors so we never
scale or kill campaigns on noisy small-sample fluctuations.
"""

from __future__ import annotations

import math
from typing import Iterable

from growth_os.models import AggregatedMetrics, DailyMetric


def aggregate_metrics(
    entity_id: str,
    rows: Iterable[DailyMetric],
    window_days: int,
) -> AggregatedMetrics:
    """Aggregate normalized DailyMetric rows over a window into KPI ratios."""
    ordered = sorted(rows, key=lambda r: r.date, reverse=True)[:window_days]
    if not ordered:
        return AggregatedMetrics(entity_id=entity_id, window_days=window_days)

    spend = sum(r.spend for r in ordered)
    impressions = sum(r.impressions for r in ordered)
    reach = sum(r.reach for r in ordered)
    clicks = sum(r.clicks for r in ordered)
    link_clicks = sum(r.link_clicks for r in ordered)
    lpv = sum(r.landing_page_views for r in ordered)
    v3s = sum(r.video_3s_views for r in ordered)
    thruplays = sum(r.thruplays for r in ordered)
    engagements = sum(r.total_engagements for r in ordered)
    leads = sum(r.leads for r in ordered)
    q_leads = sum(r.qualified_leads for r in ordered)
    purchases = sum(r.purchases for r in ordered)
    revenue = sum(r.revenue for r in ordered)

    eff_clicks = link_clicks if link_clicks > 0 else clicks
    freq = (impressions / reach) if reach > 0 else 1.0
    ctr = (eff_clicks / impressions) if impressions > 0 else 0.0
    lpv_rate = (lpv / link_clicks) if link_clicks > 0 else 0.0
    hook_rate = (v3s / impressions) if impressions > 0 else 0.0
    hold_rate = (thruplays / v3s) if v3s > 0 else 0.0
    cpm = (spend * 1000.0 / impressions) if impressions > 0 else 0.0
    cpc = (spend / eff_clicks) if eff_clicks > 0 else 0.0
    cpl = (spend / leads) if leads > 0 else None
    cpql = (spend / q_leads) if q_leads > 0 else None
    cpe = (spend / engagements) if engagements > 0 else None
    roas = (revenue / spend) if spend > 0 else 0.0
    q_rate = (q_leads / leads) if leads > 0 else 0.0

    return AggregatedMetrics(
        entity_id=entity_id,
        window_days=window_days,
        spend=round(spend, 2),
        impressions=impressions,
        reach=reach,
        clicks=clicks,
        link_clicks=link_clicks,
        landing_page_views=lpv,
        video_3s_views=v3s,
        thruplays=thruplays,
        engagements=engagements,
        leads=leads,
        qualified_leads=q_leads,
        purchases=purchases,
        revenue=round(revenue, 2),
        frequency=round(freq, 3),
        ctr=round(ctr, 6),
        lpv_rate=round(lpv_rate, 4),
        hook_rate=round(hook_rate, 4),
        hold_rate=round(hold_rate, 4),
        cpm=round(cpm, 2),
        cpc=round(cpc, 2),
        cpl=round(cpl, 2) if cpl is not None else None,
        cpql=round(cpql, 2) if cpql is not None else None,
        cpe=round(cpe, 2) if cpe is not None else None,
        roas=round(roas, 4),
        qualified_lead_rate=round(q_rate, 4),
    )


def _beta_cdf(x: float, alpha: float, beta: float, steps: int = 200) -> float:
    """Compute regularized Beta CDF I_x(alpha, beta) via midpoint quadrature in log-space."""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    log_norm = math.lgamma(alpha + beta) - math.lgamma(alpha) - math.lgamma(beta)
    dx = x / steps
    total = 0.0
    for i in range(steps):
        t = (i + 0.5) * dx
        log_pdf = log_norm + (alpha - 1.0) * math.log(t) + (beta - 1.0) * math.log(1.0 - t)
        total += math.exp(log_pdf)
    return min(max(total * dx, 0.0), 1.0)


def bayesian_prob_rate_above(
    successes: int,
    trials: int,
    threshold: float,
    prior_alpha: float = 1.0,
    prior_beta: float = 49.0,
) -> float:
    """Posterior P(true_rate > threshold | successes, trials) using Beta-Binomial model."""
    if trials <= 0 or threshold <= 0.0:
        return 0.5
    if threshold >= 1.0:
        return 0.0
    post_a = prior_alpha + max(successes, 0)
    post_b = prior_beta + max(trials - successes, 0)
    return round(1.0 - _beta_cdf(threshold, post_a, post_b), 4)


def _upper_gamma_reg(a: float, x: float) -> float:
    """Regularized upper incomplete gamma Q(a, x) = P(Gamma(a, 1) >= x)."""
    if x <= 0.0:
        return 1.0
    # Series expansion for lower gamma P(a, x) when x < a + 1
    if x < a + 1.0:
        ap = a
        term = 1.0 / a
        summation = term
        for _ in range(300):
            ap += 1.0
            term *= x / ap
            summation += term
            if abs(term) < abs(summation) * 1e-12:
                break
        lower = summation * math.exp(-x + a * math.log(x) - math.lgamma(a))
        return max(0.0, min(1.0, 1.0 - lower))

    # Lentz continued fraction for upper gamma Q(a, x)
    tiny = 1e-30
    b = x + 1.0 - a
    c = 1.0 / tiny
    d = 1.0 / b if abs(b) > tiny else 1.0 / tiny
    h = d
    for i in range(1, 300):
        an = -i * (i - a)
        b += 2.0
        d = an * d + b
        if abs(d) < tiny:
            d = tiny
        c = b + an / c
        if abs(c) < tiny:
            c = tiny
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 1e-12:
            break
    upper = math.exp(-x + a * math.log(x) - math.lgamma(a)) * h
    return max(0.0, min(1.0, upper))


def bayesian_prob_cpa_below(
    spend: float,
    conversions: int,
    target_cpa: float,
    prior_conversions: float = 1.0,
) -> float:
    """Posterior P(true_CPA <= target_cpa | spend, conversions) via Gamma-Poisson model.

    Models conversion rate per unit spend lambda = 1 / CPA.
    Prior centered at target_cpa with weak strength `prior_conversions`.
    """
    if target_cpa <= 0.0:
        return 0.0
    if spend <= 0.0:
        return 0.5
    prior_spend = prior_conversions * target_cpa
    post_alpha = prior_conversions + max(conversions, 0)
    post_beta = prior_spend + spend
    rate_threshold = 1.0 / target_cpa
    # P(lambda >= rate_threshold) = Q(post_alpha, post_beta * rate_threshold)
    prob = _upper_gamma_reg(post_alpha, post_beta * rate_threshold)
    return round(prob, 4)


def compute_mer(total_revenue: float, total_spend: float) -> float:
    """Marketing Efficiency Ratio (Blended Revenue / Blended Ad Spend)."""
    if total_spend <= 0.0:
        return 0.0
    return round(total_revenue / total_spend, 4)


def compute_linear_slope(values: list[float]) -> float:
    """Ordinary least-squares slope across ordered time-series values (oldest -> newest)."""
    n = len(values)
    if n < 2:
        return 0.0
    x_mean = (n - 1) / 2.0
    y_mean = sum(values) / n
    num = sum((i - x_mean) * (v - y_mean) for i, v in enumerate(values))
    den = sum((i - x_mean) ** 2 for i in range(n))
    return (num / den) if den > 0 else 0.0
