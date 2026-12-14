"""Smooth budget scaling, cooldown protection, and goal-aware guardrail engine."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from growth_os.config import SafetyGuardrails
from growth_os.engine.fatigue import FatigueReport, detect_creative_fatigue
from growth_os.engine.goals import resolve_targets
from growth_os.math_stats import (
    aggregate_metrics,
    bayesian_prob_cpa_below,
    bayesian_prob_rate_above,
)
from growth_os.models import (
    ActionProposal,
    ActionType,
    AggregatedMetrics,
    CampaignEntity,
    CampaignGoal,
    CampaignRole,
    DailyMetric,
    EntityStatus,
    GoalTarget,
    ProposalStatus,
)


def _hours_since(dt: Optional[datetime], now: datetime) -> Optional[float]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return (now - dt).total_seconds() / 3600.0


def _evaluate_goal_performance(
    entity: CampaignEntity,
    targets: GoalTarget,
    m3: AggregatedMetrics,
    m7: AggregatedMetrics,
) -> tuple[str, float, str]:
    """Return (verdict: winner|healthy|degrading|bleeding|insufficient, confidence, summary)."""
    goal = entity.goal

    if goal == CampaignGoal.LEADS:
        target_cpa = targets.target_cpa or 350.0
        max_cpa = targets.max_cpa or (target_cpa * 1.7)
        if m7.spend < target_cpa * 0.6 and m7.leads == 0:
            return "insufficient", 0.5, "Spend still below 0.6x target CPL; gathering initial signal."

        # Hard bleed check: significant spend with zero leads or high prob of exceeding max_cpa
        if m7.spend >= max_cpa * 1.15 and m7.leads == 0:
            return "bleeding", 0.91, f"Spent {m7.spend:.0f} over 7d (>1.15x max CPL {max_cpa:.0f}) with 0 leads."

        # Early-exit soft-KPI bleed: poor CTR and poor LPV rate on meaningful impressions
        if m3.impressions >= 2500 and targets.min_ctr and m3.ctr < targets.min_ctr and m3.lpv_rate < (targets.min_lpv_rate or 0.6):
            return "bleeding", 0.84, f"Soft-KPI fail: 3d CTR {m3.ctr*100:.2f}% (<{targets.min_ctr*100:.2f}%) & LPV rate {m3.lpv_rate*100:.0f}%."

        p_beat_target_7d = bayesian_prob_cpa_below(m7.spend, m7.leads, target_cpa)
        p_beat_target_3d = bayesian_prob_cpa_below(m3.spend, m3.leads, target_cpa)
        p_within_max = bayesian_prob_cpa_below(m7.spend, m7.leads, max_cpa)

        if p_within_max < 0.18 and m7.spend >= target_cpa * 1.8:
            return "bleeding", round(1.0 - p_within_max, 4), (
                f"7d CPL {m7.cpl or 0:.0f} severely exceeds max ceiling {max_cpa:.0f} "
                f"(P(within max)={p_within_max*100:.0f}%)."
            )

        if m3.cpl is not None and m3.cpl > target_cpa * 1.25:
            return "degrading", round(max(0.65, 1.0 - p_beat_target_3d), 4), (
                f"3d CPL {m3.cpl:.0f} is >25% above target {target_cpa:.0f}."
            )

        # Lead Quality Gate: block scaling cheap junk leads when CRM/qual telemetry is present
        has_qual_signal = (m7.qualified_leads > 0) or (targets.target_cpql is not None)
        if has_qual_signal and m7.leads >= 10:
            min_q = targets.min_qualified_rate or 0.20
            if m7.qualified_lead_rate < min_q:
                return "degrading", 0.80, (
                    f"Lead Quality Gate blocked scaling: 7d CPL {m7.cpl or 0:.0f} looks low, "
                    f"but Qualified Lead Rate is {m7.qualified_lead_rate*100:.1f}% (<{min_q*100:.0f}% floor). "
                    "Tighten Instant Form Conditional Logic or optimize for Conversion Leads CAPI."
                )
            if targets.target_cpql and m7.cpql and m7.cpql > targets.target_cpql * 1.35:
                return "degrading", 0.78, (
                    f"Cost per Qualified Lead ({m7.cpql:.0f}) exceeds 1.35x target CPQL ({targets.target_cpql:.0f})."
                )

        if p_beat_target_7d >= 0.72 and m3.cpl is not None and m3.cpl <= target_cpa * 1.02:
            conf = round(min(0.98, 0.5 * p_beat_target_7d + 0.5 * p_beat_target_3d), 4)
            q_note = (
                f", qualified rate {m7.qualified_lead_rate*100:.0f}%"
                if m7.qualified_leads > 0
                else ""
            )
            return "winner", conf, (
                f"7d CPL {m7.cpl:.0f} & 3d CPL {m3.cpl:.0f} beat target {target_cpa:.0f} "
                f"({m7.leads} leads{q_note}, Bayesian conf {conf*100:.0f}%)."
            )

        return "healthy", round(p_beat_target_7d, 4), f"7d CPL {m7.cpl or 0:.0f} tracking near target {target_cpa:.0f}."

    if goal == CampaignGoal.REVENUE:
        target_roas = targets.target_roas or 3.0
        min_roas = targets.min_roas or 1.8
        target_cpa = targets.target_cpa or 1200.0
        if m7.spend < target_cpa * 0.6 and m7.purchases == 0:
            return "insufficient", 0.5, "Spend below threshold for purchase confidence."
        if m7.spend >= target_cpa * 2.0 and m7.purchases == 0:
            return "bleeding", 0.90, f"Spent {m7.spend:.0f} over 7d with 0 purchases."
        if m7.roas < min_roas and m7.spend >= target_cpa * 2.2:
            return "bleeding", 0.85, f"7d ROAS {m7.roas:.2f}x below hard floor {min_roas:.2f}x."
        if m3.roas < target_roas * 0.75 and m3.spend > 0:
            return "degrading", 0.72, f"3d ROAS {m3.roas:.2f}x slipped >25% under target {target_roas:.2f}x."
        if m7.roas >= target_roas and m3.roas >= target_roas * 0.95 and m7.purchases >= 3:
            conf = min(0.96, 0.65 + 0.03 * m7.purchases)
            return "winner", round(conf, 4), (
                f"7d ROAS {m7.roas:.2f}x & 3d ROAS {m3.roas:.2f}x beat target {target_roas:.2f}x "
                f"({m7.purchases} purchases)."
            )
        return "healthy", 0.62, f"7d ROAS {m7.roas:.2f}x within acceptable band."

    if goal == CampaignGoal.TRAFFIC:
        target_ctr = targets.target_ctr or 0.018
        min_ctr = targets.min_ctr or 0.008
        max_cpc = targets.max_cpc or 35.0
        min_lpv = targets.min_lpv_rate or 0.65
        if m7.impressions < 1500:
            return "insufficient", 0.5, "Impressions < 1,500; collecting traffic sample."
        p_ctr = bayesian_prob_rate_above(m7.link_clicks or m7.clicks, m7.impressions, target_ctr)
        if m3.lpv_rate > 0 and m3.lpv_rate < min_lpv * 0.8 and m3.link_clicks >= 40:
            return "bleeding", 0.86, f"Low landing page load rate {m3.lpv_rate*100:.0f}% (<{min_lpv*100:.0f}%): poor click quality."
        if m7.ctr < min_ctr or (m7.cpc > max_cpc and m7.clicks >= 50):
            return "bleeding", 0.84, f"7d CTR {m7.ctr*100:.2f}% / CPC {m7.cpc:.1f} missed floor."
        if m3.cpc > max_cpc * 1.1:
            return "degrading", 0.74, f"3d CPC {m3.cpc:.1f} trending above {max_cpc:.1f}."
        if p_ctr >= 0.75 and m3.cpc <= (targets.target_cpc or max_cpc) and (m3.lpv_rate == 0 or m3.lpv_rate >= min_lpv):
            return "winner", p_ctr, f"CTR {m7.ctr*100:.2f}% & CPC {m7.cpc:.1f} beat target with strong LPV quality."
        return "healthy", p_ctr, f"Traffic CTR {m7.ctr*100:.2f}%, CPC {m7.cpc:.1f} stable."

    if goal == CampaignGoal.ENGAGEMENT:
        target_cpe = targets.target_cpe or 8.0
        if m7.impressions < 1500:
            return "insufficient", 0.5, "Impressions < 1,500; collecting engagement signal."
        if m7.cpe is None or m7.cpe > target_cpe * 1.8:
            return "bleeding", 0.83, f"7d CPE {m7.cpe or 0:.2f} exceeds 1.8x target {target_cpe:.2f}."
        if m3.cpe is not None and m3.cpe > target_cpe * 1.25:
            return "degrading", 0.72, f"3d CPE {m3.cpe:.2f} rising above target {target_cpe:.2f}."
        if m7.cpe <= target_cpe and m3.cpe is not None and m3.cpe <= target_cpe and m7.engagements >= 40:
            return "winner", 0.85, f"CPE {m3.cpe:.2f} beats target {target_cpe:.2f} ({m7.engagements} engagements)."
        return "healthy", 0.65, f"CPE {m7.cpe or 0:.2f} tracking near target {target_cpe:.2f}."

    # AWARENESS
    target_cpm = targets.target_cpm or 120.0
    max_cpm = targets.max_cpm or 220.0
    if m7.impressions < 3000:
        return "insufficient", 0.5, "Impressions < 3,000; collecting reach signal."
    if m7.cpm > max_cpm:
        return "bleeding", 0.84, f"7d CPM {m7.cpm:.1f} exceeds ceiling {max_cpm:.1f}."
    if m3.cpm > target_cpm * 1.25:
        return "degrading", 0.72, f"3d CPM {m3.cpm:.1f} trending high vs {target_cpm:.1f}."
    if m7.cpm <= target_cpm and (m7.hook_rate == 0 or m7.hook_rate >= targets.min_hook_rate):
        return "winner", 0.82, f"Efficient CPM {m7.cpm:.1f} (target {target_cpm:.1f}) & healthy Hook Rate {m7.hook_rate*100:.1f}%."
    return "healthy", 0.65, f"Awareness CPM {m7.cpm:.1f} & frequency {m3.frequency:.2f} healthy."


def evaluate_entity(
    entity: CampaignEntity,
    metrics: list[DailyMetric],
    guardrails: SafetyGuardrails,
    *,
    total_active_daily_budget: float,
    now: Optional[datetime] = None,
) -> tuple[ActionProposal, FatigueReport]:
    """Evaluate a single campaign/adset and produce a statistically grounded ActionProposal."""
    now = now or datetime.now(timezone.utc)
    targets = resolve_targets(entity.goal, entity.targets)
    m3 = aggregate_metrics(entity.id, metrics, window_days=3)
    m7 = aggregate_metrics(entity.id, metrics, window_days=7)
    fatigue = detect_creative_fatigue(entity, metrics)

    verdict, confidence, summary = _evaluate_goal_performance(entity, targets, m3, m7)
    hours_since_change = _hours_since(entity.last_budget_change_at, now)
    in_cooldown = (
        hours_since_change is not None and hours_since_change < guardrails.scale_cooldown_hours
    )

    signals = {
        "verdict": verdict,
        "m3": m3.model_dump(),
        "m7": m7.model_dump(),
        "fatigue": fatigue.model_dump(),
        "hours_since_budget_change": round(hours_since_change, 1) if hours_since_change is not None else None,
        "learning_phase": entity.in_learning_phase,
        "weekly_conversion_events": entity.weekly_conversion_events,
    }

    action = ActionType.HOLD
    proposed_budget = entity.daily_budget
    proposed_status = entity.status
    cooldown_blocked = False
    reason = summary

    if entity.status != EntityStatus.ACTIVE:
        return (
            ActionProposal(
                entity_id=entity.id,
                entity_name=entity.name,
                platform=entity.platform,
                goal=entity.goal,
                action=ActionType.HOLD,
                confidence=1.0,
                reason="Entity is paused/archived; no action taken.",
                signals=signals,
                current_budget=entity.daily_budget,
                proposed_budget=entity.daily_budget,
                current_status=entity.status,
                proposed_status=entity.status,
            ),
            fatigue,
        )

    # 1. Severe creative fatigue takes priority over scaling
    if fatigue.status == "fatigued" and verdict in {"degrading", "bleeding", "healthy"}:
        action = ActionType.ROTATE_CREATIVE
        confidence = max(confidence, 0.82)
        reason = f"Creative fatigue detected (score {fatigue.fatigue_score}/100): {' '.join(fatigue.reasons)} {summary}"

    # 2. Hard bleed -> Pause
    elif verdict == "bleeding" and confidence >= guardrails.min_confidence_to_pause:
        action = ActionType.PAUSE
        proposed_status = EntityStatus.PAUSED
        reason = f"Guardrail stop-loss triggered: {summary}"

    # 3. Degrading -> Smooth scale down (-20%) rather than hard pause
    elif verdict == "degrading":
        if in_cooldown:
            action = ActionType.HOLD
            cooldown_blocked = True
            rem = guardrails.scale_cooldown_hours - (hours_since_change or 0.0)
            reason = f"{summary} Holding budget change for {rem:.1f}h remaining in cooldown."
        else:
            step = min(0.20, guardrails.max_scale_down_step_pct)
            proposed_budget = round(max(100.0, entity.daily_budget * (1.0 - step)), 2)
            action = ActionType.SCALE_DOWN
            reason = f"Early degradation defense (-{step*100:.0f}%): {summary}"

    # 4. Winner in TESTING role -> Promote Post ID into Scaling campaign
    elif verdict == "winner" and entity.role == CampaignRole.TESTING and confidence >= guardrails.min_confidence_to_scale:
        action = ActionType.PROMOTE_WINNER
        post_note = f" (preserve Post ID {entity.post_id})" if entity.post_id else ""
        reason = f"Testing winner ready to graduate{post_note}: {summary}"

    # 5. Winner in SCALING/other role -> Smooth Vertical Scaling (+15% to +20%)
    elif verdict == "winner" and confidence >= guardrails.min_confidence_to_scale:
        if fatigue.status == "early_warning":
            action = ActionType.ROTATE_CREATIVE
            reason = f"Winning metrics but early creative fatigue ({fatigue.fatigue_score}/100) — queue fresh variation before scaling. {summary}"
        elif in_cooldown:
            action = ActionType.HOLD
            cooldown_blocked = True
            rem = guardrails.scale_cooldown_hours - (hours_since_change or 0.0)
            reason = f"Winner eligible to scale, but cooldown active ({rem:.1f}h remaining to protect learning phase). {summary}"
        else:
            # Smooth step between min_scale_step_pct and max_scale_step_pct based on confidence
            span = guardrails.max_scale_step_pct - guardrails.min_scale_step_pct
            step_pct = guardrails.min_scale_step_pct + span * min(1.0, (confidence - 0.70) / 0.25)
            step_pct = round(min(guardrails.max_scale_step_pct, step_pct), 4)
            candidate_budget = round(entity.daily_budget * (1.0 + step_pct), 2)
            headroom = guardrails.max_daily_account_spend - (total_active_daily_budget - entity.daily_budget)
            if candidate_budget > headroom:
                if headroom > entity.daily_budget * 1.03:
                    candidate_budget = round(headroom, 2)
                    action = ActionType.SCALE_UP
                    proposed_budget = candidate_budget
                    reason = f"Smooth scale clamped by daily account cap ({guardrails.max_daily_account_spend:.0f}): {summary}"
                else:
                    action = ActionType.HOLD
                    reason = f"Account daily spend ceiling ({guardrails.max_daily_account_spend:.0f}) reached. {summary}"
            else:
                action = ActionType.SCALE_UP
                proposed_budget = candidate_budget
                reason = f"Smooth scale +{step_pct*100:.1f}% (no learning reset): {summary}"

    return (
        ActionProposal(
            entity_id=entity.id,
            entity_name=entity.name,
            platform=entity.platform,
            goal=entity.goal,
            action=action,
            status=ProposalStatus.PENDING,
            confidence=round(confidence, 4),
            reason=reason,
            signals=signals,
            current_budget=entity.daily_budget,
            proposed_budget=proposed_budget,
            current_status=entity.status,
            proposed_status=proposed_status,
            cooldown_blocked=cooldown_blocked,
            requires_human_approval=(action != ActionType.HOLD),
        ),
        fatigue,
    )
