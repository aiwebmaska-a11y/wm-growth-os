"""Leading-indicator creative fatigue detector.

Detects ad decay 3-5 days before CPL/CPA spikes by monitoring Hook Rate,
CTR slope, Frequency saturation, and CPM inflation.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from growth_os.math_stats import aggregate_metrics, compute_linear_slope
from growth_os.models import CampaignEntity, DailyMetric


class FatigueReport(BaseModel):
    entity_id: str
    status: str = "healthy"                   # healthy | early_warning | fatigued
    fatigue_score: float = 0.0                # 0 - 100
    frequency_3d: float = 1.0
    ctr_change_pct: float = 0.0
    hook_rate_change_pct: float = 0.0
    cpm_change_pct: float = 0.0
    reasons: list[str] = Field(default_factory=list)


def detect_creative_fatigue(
    entity: CampaignEntity,
    metrics: list[DailyMetric],
) -> FatigueReport:
    ordered = sorted(metrics, key=lambda r: r.date)  # oldest -> newest
    if len(ordered) < 4:
        return FatigueReport(entity_id=entity.id, reasons=["Insufficient history (<4 days) for fatigue trend."])

    recent = ordered[-3:]
    prior = ordered[-10:-3] if len(ordered) > 6 else ordered[:-3]

    m_recent = aggregate_metrics(entity.id, recent, window_days=len(recent))
    m_prior = aggregate_metrics(entity.id, prior, window_days=len(prior))

    score = 0.0
    reasons: list[str] = []

    # 1. Frequency saturation
    max_freq = entity.targets.max_frequency or 3.2
    if m_recent.frequency >= max_freq:
        over = min(1.5, m_recent.frequency / max_freq)
        score += 35.0 * over
        reasons.append(f"3d frequency {m_recent.frequency:.2f} exceeds ceiling {max_freq:.2f}.")
    elif m_recent.frequency >= max_freq * 0.82:
        score += 15.0
        reasons.append(f"3d frequency {m_recent.frequency:.2f} approaching saturation ({max_freq:.2f}).")

    # 2. CTR decay + negative slope
    ctr_change = 0.0
    if m_prior.ctr > 0:
        ctr_change = (m_recent.ctr - m_prior.ctr) / m_prior.ctr
        ctr_slope = compute_linear_slope([r.ctr for r in ordered[-6:]])
        if ctr_change <= -0.22 and ctr_slope < 0:
            score += 30.0
            reasons.append(f"CTR dropped {abs(ctr_change)*100:.1f}% vs prior baseline with downward slope.")
        elif ctr_change <= -0.12:
            score += 12.0
            reasons.append(f"CTR softened {abs(ctr_change)*100:.1f}% vs prior baseline.")

    # 3. Hook Rate (3s thumbstop) decay for video creatives
    hook_change = 0.0
    if m_prior.hook_rate > 0 and m_recent.hook_rate > 0:
        hook_change = (m_recent.hook_rate - m_prior.hook_rate) / m_prior.hook_rate
        if hook_change <= -0.20:
            score += 25.0
            reasons.append(f"3s Hook Rate declined {abs(hook_change)*100:.1f}% (thumbstop fatigue).")

    # 4. CPM inflation without efficiency gain
    cpm_change = 0.0
    if m_prior.cpm > 0:
        cpm_change = (m_recent.cpm - m_prior.cpm) / m_prior.cpm
        if cpm_change >= 0.25:
            score += 20.0
            reasons.append(f"CPM rose +{cpm_change*100:.1f}% vs prior baseline.")

    score = round(min(100.0, score), 1)
    if score >= 65.0:
        status = "fatigued"
    elif score >= 35.0:
        status = "early_warning"
    else:
        status = "healthy"

    return FatigueReport(
        entity_id=entity.id,
        status=status,
        fatigue_score=score,
        frequency_3d=m_recent.frequency,
        ctr_change_pct=round(ctr_change * 100.0, 1),
        hook_rate_change_pct=round(hook_change * 100.0, 1),
        cpm_change_pct=round(cpm_change * 100.0, 1),
        reasons=reasons,
    )
