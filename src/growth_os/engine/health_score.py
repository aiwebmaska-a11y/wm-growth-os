"""Severity-weighted Account Health & Evidence Coverage scorer (adapted from claude-ads contract)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from growth_os.config import GrowthOSConfig
from growth_os.creative.pipeline import compute_creative_diversity_report
from growth_os.engine.fatigue import detect_creative_fatigue
from growth_os.math_stats import aggregate_metrics
from growth_os.models import CampaignGoal, EntityStatus
from growth_os.store import GrowthStore

SEVERITY_WEIGHTS: dict[str, int] = {
    "critical": 5,
    "high": 3,
    "medium": 1,
    "informational": 0,
}

CATEGORY_WEIGHTS: dict[str, int] = {
    "measurement": 35,
    "lead_quality_and_bidding": 25,
    "creative_and_fatigue": 25,
    "structure_and_pacing": 15,
}


@dataclass(frozen=True)
class ControlEvaluation:
    control_id: str
    category: str
    severity: str
    title: str
    state: str                                # pass | fail | unknown | not_applicable
    evidence: str


def _q2(val: Decimal) -> float:
    return float(val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def evaluate_account_health(store: GrowthStore, config: GrowthOSConfig) -> dict[str, Any]:
    """Compute 0-100 account health score & evidence coverage without fake letter grades."""
    entities = store.list_entities()
    active = [e for e in entities if e.status == EntityStatus.ACTIVE]
    lead_entities = [e for e in active if e.goal == CampaignGoal.LEADS]
    creatives = store.list_creatives()
    conversions = store.list_conversions(limit=20)
    div = compute_creative_diversity_report(creatives)

    # Aggregate 7d signals
    total_spend_7d = 0.0
    total_leads_7d = 0
    total_qleads_7d = 0
    fatigued_count = 0
    learning_starved = 0
    lpv_checked = 0
    lpv_healthy = 0

    for e in active:
        rows = store.get_metrics(e.id, limit_days=30)
        m7 = aggregate_metrics(e.id, rows, 7)
        m3 = aggregate_metrics(e.id, rows, 3)
        fat = detect_creative_fatigue(e, rows)
        total_spend_7d += m7.spend
        total_leads_7d += m7.leads
        total_qleads_7d += m7.qualified_leads
        if fat.status == "fatigued":
            fatigued_count += 1
        if e.weekly_conversion_events > 0 and e.weekly_conversion_events < 30 and e.goal == CampaignGoal.LEADS:
            learning_starved += 1
        if m3.link_clicks >= 30 and m3.landing_page_views > 0:
            lpv_checked += 1
            if m3.lpv_rate >= 0.60:
                lpv_healthy += 1

    controls: list[ControlEvaluation] = [
        # Measurement (35%)
        ControlEvaluation(
            control_id="WM-MEAS-01",
            category="measurement",
            severity="critical",
            title="Server-side CAPI / Conversion events active",
            state="pass" if len(conversions) > 0 else "unknown",
            evidence=f"{len(conversions)} server-side CAPI conversion events logged." if conversions else "No live CAPI webhook events recorded yet.",
        ),
        ControlEvaluation(
            control_id="WM-MEAS-02",
            category="measurement",
            severity="high",
            title="Landing Page View vs Link Click match >= 60%",
            state=("not_applicable" if lpv_checked == 0 else ("pass" if lpv_healthy == lpv_checked else "fail")),
            evidence=f"{lpv_healthy}/{lpv_checked} click campaigns maintain >=60% LPV rate.",
        ),
        ControlEvaluation(
            control_id="WM-MEAS-03",
            category="measurement",
            severity="high",
            title="7-day campaign telemetry ingested",
            state="pass" if total_spend_7d > 0 else "unknown",
            evidence=f"7d tracked spend: {config.currency} {total_spend_7d:,.0f}.",
        ),
        # Lead Quality & Bidding (25%)
        ControlEvaluation(
            control_id="WM-QUAL-01",
            category="lead_quality_and_bidding",
            severity="critical",
            title="CRM Qualified Lead Rate >= 20% floor",
            state=(
                "not_applicable"
                if not lead_entities
                else (
                    "unknown"
                    if total_qleads_7d == 0
                    else ("pass" if (total_qleads_7d / max(1, total_leads_7d)) >= 0.20 else "fail")
                )
            ),
            evidence=(
                f"{total_qleads_7d}/{total_leads_7d} qualified leads ({(total_qleads_7d / max(1, total_leads_7d))*100:.1f}%)."
                if total_leads_7d > 0 and total_qleads_7d > 0
                else "CRM qualified-lead counts not yet synced."
            ),
        ),
        ControlEvaluation(
            control_id="WM-QUAL-02",
            category="lead_quality_and_bidding",
            severity="high",
            title="Daily spend within account safety ceiling",
            state="pass" if sum(e.daily_budget for e in active) <= config.guardrails.max_daily_account_spend else "fail",
            evidence=f"Active daily budget {sum(e.daily_budget for e in active):,.0f} vs cap {config.guardrails.max_daily_account_spend:,.0f}.",
        ),
        # Creative & Fatigue (25%)
        ControlEvaluation(
            control_id="WM-CR-01",
            category="creative_and_fatigue",
            severity="high",
            title="Andromeda multi-format creative diversity (>=3 formats, >=2 angles)",
            state="unknown" if not creatives else ("pass" if div["andromeda_diverse"] else "fail"),
            evidence=div["advice"],
        ),
        ControlEvaluation(
            control_id="WM-CR-02",
            category="creative_and_fatigue",
            severity="high",
            title="Zero critically fatigued active campaigns",
            state="pass" if fatigued_count == 0 else "fail",
            evidence=f"{fatigued_count} campaign(s) currently showing creative fatigue.",
        ),
        # Structure & Pacing (15%)
        ControlEvaluation(
            control_id="WM-STR-01",
            category="structure_and_pacing",
            severity="medium",
            title="Campaigns consolidated enough to exit learning",
            state="pass" if learning_starved == 0 else "fail",
            evidence=f"{learning_starved} lead campaign(s) below 30 weekly conversion events.",
        ),
        ControlEvaluation(
            control_id="WM-STR-02",
            category="structure_and_pacing",
            severity="medium",
            title="Smooth scale guardrails active (<=20% step, 48h cooldown)",
            state="pass" if config.guardrails.max_scale_step_pct <= 0.20 and config.guardrails.scale_cooldown_hours >= 48 else "fail",
            evidence=f"Max step {config.guardrails.max_scale_step_pct*100:.0f}%, cooldown {config.guardrails.scale_cooldown_hours}h.",
        ),
    ]

    category_breakdown: list[dict[str, Any]] = []
    weighted_health_num = Decimal("0")
    applicable_cat_weight_sum = Decimal("0")
    total_known_weight = Decimal("0")
    total_applicable_weight = Decimal("0")

    for cat, cat_weight in CATEGORY_WEIGHTS.items():
        cat_controls = [c for c in controls if c.category == cat and c.state != "not_applicable"]
        if not cat_controls:
            continue
        app_w = sum(SEVERITY_WEIGHTS[c.severity] for c in cat_controls)
        known = [c for c in cat_controls if c.state in {"pass", "fail"}]
        known_w = sum(SEVERITY_WEIGHTS[c.severity] for c in known)
        pass_w = sum(SEVERITY_WEIGHTS[c.severity] for c in known if c.state == "pass")

        total_applicable_weight += Decimal(app_w)
        total_known_weight += Decimal(known_w)

        cov = (Decimal(known_w) / Decimal(app_w) * Decimal("100")) if app_w > 0 else Decimal("0")
        cat_health = (Decimal(pass_w) / Decimal(known_w) * Decimal("100")) if known_w > 0 else None

        if cat_health is not None:
            weighted_health_num += cat_health * Decimal(cat_weight)
            applicable_cat_weight_sum += Decimal(cat_weight)

        category_breakdown.append(
            {
                "category": cat,
                "weight": cat_weight,
                "health_score": _q2(cat_health) if cat_health is not None else None,
                "evidence_coverage_pct": _q2(cov),
                "passed": sum(1 for c in known if c.state == "pass"),
                "failed": sum(1 for c in known if c.state == "fail"),
                "unknown": sum(1 for c in cat_controls if c.state == "unknown"),
            }
        )

    evidence_coverage = (
        _q2(total_known_weight / total_applicable_weight * Decimal("100"))
        if total_applicable_weight > 0
        else 0.0
    )
    health_score = (
        _q2(weighted_health_num / applicable_cat_weight_sum)
        if applicable_cat_weight_sum > 0
        else None
    )

    if evidence_coverage >= 80.0:
        coverage_status = "graded"
    elif evidence_coverage >= 60.0:
        coverage_status = "provisional"
    else:
        coverage_status = "insufficient_evidence"
        # Audit guardrail: do not publish a numerical health score below 60% evidence coverage
        health_score = None

    return {
        "health_score": health_score,
        "evidence_coverage_pct": evidence_coverage,
        "coverage_status": coverage_status,
        "categories": category_breakdown,
        "controls": [
            {
                "id": c.control_id,
                "category": c.category,
                "severity": c.severity,
                "title": c.title,
                "state": c.state,
                "evidence": c.evidence,
            }
            for c in controls
        ],
    }
