"""Account diagnostics: Ad-Count Ceiling, View-Inflation/MER Overclaim, and 6-Step Operating Check."""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Optional

from growth_os.config import GrowthOSConfig
from growth_os.engine.fatigue import detect_creative_fatigue
from growth_os.math_stats import aggregate_metrics
from growth_os.models import ActionType, EntityStatus, ProposalStatus
from growth_os.store import GrowthStore


def _dec(val: float | int | str) -> Decimal:
    return Decimal(str(val))


def _q2(val: Decimal) -> float:
    return float(val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def compute_ad_count_ceiling(daily_budget: float, tcpl: float) -> dict[str, Any]:
    """Max active ads a daily budget can statistically feed in a 14-day window (2x TCPL/ad)."""
    if daily_budget <= 0 or tcpl <= 0:
        return {"ad_count_ceiling": 0, "recommended_active_ads": 0, "monthly_test_slots": 0}
    ceiling = int((daily_budget * 14.0) / (2.0 * tcpl))
    recommended = max(2, int(round(ceiling * 0.7)))
    monthly_budget = daily_budget * 30.0
    test_throughput = int(round((monthly_budget * 0.20) / (3.0 * tcpl)))
    expected_winners = max(1, round(test_throughput / 6.0))
    return {
        "daily_budget": round(daily_budget, 2),
        "tcpl": round(tcpl, 2),
        "ad_count_ceiling": ceiling,
        "recommended_active_ads": recommended,
        "monthly_test_slots": test_throughput,
        "expected_monthly_winners": expected_winners,
        "rule": "Never exceed ad_count_ceiling or every ad starves below 2x TCPL per 14d.",
    }


def compute_meta_attribution_inflation(
    *,
    conv_1d_view: int,
    conv_7d_click: int,
) -> dict[str, Any]:
    """Detect Meta 1-day view-through inflation (>=30% share on >=30 total conversions)."""
    total = conv_1d_view + conv_7d_click
    if total == 0:
        return {"total_conversions": 0, "view_through_share_pct": 0.0, "abstained": True, "flagged": False}
    d_view = _dec(conv_1d_view)
    d_total = _dec(total)
    view_share = (d_view / d_total) * Decimal("100")
    abstained = total < 30
    flagged = (not abstained) and (view_share >= Decimal("30"))
    return {
        "conv_1d_view": conv_1d_view,
        "conv_7d_click": conv_7d_click,
        "total_conversions": total,
        "view_through_share_pct": _q2(view_share),
        "abstained": abstained,
        "flagged": flagged,
        "advice": (
            "WARNING: >=30% of Meta conversions are 1-day view-through. Switch reporting & optimization to 7-day click before scaling."
            if flagged
            else "Click-through attribution share is healthy."
        ),
    }


def reconcile_mer_ncac(
    *,
    platform_spend: float,
    platform_revenue: float,
    business_revenue: float,
    new_customers: Optional[int] = None,
) -> dict[str, Any]:
    """Compare platform-claimed revenue against actual CRM/business revenue (flag >20% overclaim)."""
    if platform_spend <= 0:
        return {"blended_mer": 0.0, "platform_roas": 0.0, "overclaim_flag": False}
    d_spend = _dec(platform_spend)
    d_plat = _dec(platform_revenue)
    d_biz = _dec(business_revenue)
    mer = d_biz / d_spend
    plat_roas = d_plat / d_spend
    overclaim_pct = ((d_plat - d_biz) / d_biz * Decimal("100")) if d_biz > 0 else Decimal("0")
    overclaim_flag = overclaim_pct > Decimal("20")
    ncac = _q2(d_spend / _dec(new_customers)) if (new_customers and new_customers > 0) else None
    return {
        "blended_mer": _q2(mer),
        "platform_roas": _q2(plat_roas),
        "attribution_overclaim_pct": _q2(overclaim_pct),
        "overclaim_flag": overclaim_flag,
        "ncac": ncac,
    }


def run_ordered_operating_check(store: GrowthStore, config: GrowthOSConfig) -> dict[str, Any]:
    """Ordered 6-step account audit ending in HOLD / FIX / TEST / INVESTIGATE + 1-min readout."""
    entities = store.list_entities()
    proposals = store.list_proposals(status=ProposalStatus.PENDING, limit=100)

    facts: list[str] = []
    hypotheses: list[str] = []
    missing_data: list[str] = []

    active = [e for e in entities if e.status == EntityStatus.ACTIVE]
    total_daily = sum(e.daily_budget for e in active)
    total_7d_spend = 0.0
    total_7d_leads = 0
    total_7d_qleads = 0
    fatigued_names: list[str] = []
    low_lpv_names: list[str] = []
    has_missing_qual = False

    for e in active:
        rows = store.get_metrics(e.id, limit_days=30)
        m7 = aggregate_metrics(e.id, rows, 7)
        m3 = aggregate_metrics(e.id, rows, 3)
        fat = detect_creative_fatigue(e, rows)
        total_7d_spend += m7.spend
        total_7d_leads += m7.leads
        total_7d_qleads += m7.qualified_leads
        if fat.status == "fatigued":
            fatigued_names.append(e.name)
        if m3.link_clicks >= 40 and 0 < m3.lpv_rate < 0.60:
            low_lpv_names.append(e.name)
        if m7.leads >= 10 and m7.qualified_leads == 0:
            has_missing_qual = True

    if not active:
        return {
            "call": "INVESTIGATE",
            "reason": "No active campaigns loaded.",
            "facts": ["0 active campaigns in GrowthStore."],
            "hypotheses": [],
            "missing_data": ["Import Ads Manager CSV or seed a campaign preset."],
            "ad_count_capacity": compute_ad_count_ceiling(0, 50),
        }

    blended_cpl = (total_7d_spend / total_7d_leads) if total_7d_leads > 0 else 0.0
    facts.append(
        f"{len(active)} active campaigns spending {config.currency} {total_daily:,.0f}/day; "
        f"7d spend {config.currency} {total_7d_spend:,.0f} -> {total_7d_leads} leads (blended CPL {config.currency} {blended_cpl:,.1f})."
    )
    if total_7d_qleads > 0 and total_7d_leads > 0:
        q_rate = total_7d_qleads / total_7d_leads * 100.0
        facts.append(f"CRM Qualified Lead Rate over 7d: {q_rate:.1f}% ({total_7d_qleads}/{total_7d_leads}).")

    if has_missing_qual:
        missing_data.append("Qualified-lead counts missing on >=1 lead campaign (connect CRM /webhooks/crm-stage to avoid scaling junk leads).")
    if not store.list_conversions(limit=1):
        missing_data.append("No live CAPI conversion events logged yet in conversion_events table.")

    pause_count = sum(1 for p in proposals if p.action == ActionType.PAUSE)
    scale_count = sum(1 for p in proposals if p.action == ActionType.SCALE_UP)
    promote_count = sum(1 for p in proposals if p.action == ActionType.PROMOTE_WINNER)

    # Ordered decision rule: INVESTIGATE > FIX > TEST > HOLD
    if has_missing_qual and total_7d_leads >= 30 and total_7d_qleads == 0:
        call = "INVESTIGATE"
        reason = "Tracking/CRM quality counts are MISSING across lead campaigns — verify CAPI/CRM sync before aggressive scaling."
    elif pause_count > 0 or low_lpv_names:
        call = "FIX"
        reason = f"{pause_count} bleeding campaign(s) to pause" + (f" and low LPV rate on {', '.join(low_lpv_names)}" if low_lpv_names else ".")
        if low_lpv_names:
            hypotheses.append(f"Landing page load speed or click-intent drop on: {', '.join(low_lpv_names)}.")
    elif fatigued_names or promote_count > 0:
        call = "TEST"
        reason = f"{len(fatigued_names)} fatigued creative(s) need rotation and {promote_count} winner(s) ready to graduate."
        if fatigued_names:
            hypotheses.append(f"Audience saturation / hook fatigue on: {', '.join(fatigued_names)}.")
    elif scale_count > 0:
        call = "FIX"
        reason = f"{scale_count} validated winner(s) ready for smooth +15–20% scale."
    else:
        call = "HOLD"
        reason = "Metrics within normal variance or protected by 48h learning-phase cooldown."

    avg_target_cpl = sum((e.targets.target_cpa or 55.0) for e in active) / len(active)
    capacity = compute_ad_count_ceiling(total_daily, avg_target_cpl)

    return {
        "call": call,
        "reason": reason,
        "facts": facts,
        "hypotheses": hypotheses or ["Current top spenders are holding stable 3d vs 7d efficiency."],
        "missing_data": missing_data or ["None — core spend, lead, and CRM quality signals present."],
        "ad_count_capacity": capacity,
    }
