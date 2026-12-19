"""Scale Roadmap (1L->10L/mo), unit economics math, and IG -> YT -> LinkedIn playbooks."""

from __future__ import annotations

import math
from typing import Any, Optional

from pydantic import BaseModel, Field


class ScalePlanRequest(BaseModel):
    brand: str = "Mintokredit"
    niche: str = "Personal Loans"
    client_total_ad_budget: Optional[float] = Field(default=None, gt=0)  # Budget-first mode: fixed monthly ad spend
    creative_production_pct: Optional[float] = Field(default=None, gt=0, le=0.50)  # Optional override (separate from ad spend)
    start_monthly_budget: Optional[float] = Field(default=None, gt=0)
    target_monthly_budget: Optional[float] = Field(default=None, gt=0)
    target_monthly_leads: int = Field(default=20000, gt=0)         # 15k-25k leads/mo
    target_monthly_disbursals: Optional[int] = Field(default=None, gt=0)  # Optional: back-calc leads from disbursals
    target_cpl: Optional[float] = Field(default=None, gt=0)        # Optional: derive budgets from CPL x Leads
    expected_qualified_rate: float = Field(default=0.35, gt=0, le=1.0)
    expected_disbursal_rate: float = Field(default=0.06, gt=0, le=1.0)
    currency: str = "INR"


def _build_media_and_asset_plan(
    target_monthly_ad_spend: float,
    creative_production_pct: Optional[float],
    currency: str,
) -> dict[str, Any]:
    """Separate platform ad spend (Meta/YouTube/LinkedIn) from creative asset production budget."""
    if target_monthly_ad_spend <= 200_000:
        tier = "Lean Launch (UGC phone shoots + statics)"
        default_pct = 0.18
        pct_range = "15%–20%"
        meta_pct, yt_pct, li_pct = 1.0, 0.0, 0.0
    elif target_monthly_ad_spend <= 500_000:
        tier = "Growth Hybrid (UGC creators + screen demos)"
        default_pct = 0.14
        pct_range = "12%–15%"
        meta_pct, yt_pct, li_pct = 0.75, 0.25, 0.0
    else:
        tier = "Scale Engine (Batch shoots + motion + creators)"
        default_pct = 0.10
        pct_range = "8%–12%"
        meta_pct, yt_pct, li_pct = 0.60, 0.25, 0.15

    prod_pct = creative_production_pct if creative_production_pct is not None else default_pct
    creative_budget = round(target_monthly_ad_spend * prod_pct, 0)
    total_outlay = round(target_monthly_ad_spend + creative_budget, 0)

    testing_spend = round(target_monthly_ad_spend * 0.30, 0)
    scaling_spend = round(target_monthly_ad_spend * 0.70, 0)

    monthly_assets = max(8, min(36, int(round(target_monthly_ad_spend / 25_000.0))))
    cost_per_asset = round(creative_budget / max(1, monthly_assets), 0)
    reels_count = max(4, int(round(monthly_assets * 0.50)))
    demos_count = max(2, int(round(monthly_assets * 0.25)))
    statics_count = max(2, monthly_assets - reels_count - demos_count)

    return {
        "currency": currency,
        "tier": tier,
        "recommended_pct_range": pct_range,
        "creative_production_pct": round(prod_pct * 100, 1),
        "platform_ad_spend_monthly": round(target_monthly_ad_spend, 0),
        "creative_asset_budget_monthly": creative_budget,
        "total_client_outlay_monthly": total_outlay,
        "media_split": {
            "testing_sandbox_30pct": testing_spend,
            "scaling_winners_70pct": scaling_spend,
        },
        "channel_split": {
            "meta_ig_fb": {"pct": int(meta_pct * 100), "monthly": round(target_monthly_ad_spend * meta_pct, 0)},
            "youtube_google_demand_gen": {"pct": int(yt_pct * 100), "monthly": round(target_monthly_ad_spend * yt_pct, 0)},
            "linkedin": {"pct": int(li_pct * 100), "monthly": round(target_monthly_ad_spend * li_pct, 0)},
        },
        "asset_plan": {
            "monthly_assets_needed": monthly_assets,
            "target_cost_per_asset": cost_per_asset,
            "mix": {
                "ugc_reels_9_16": reels_count,
                "screen_demos_and_yt": demos_count,
                "static_proof_and_carousels": statics_count,
            },
        },
        "note": (
            "Keep Creative Asset Production separate from the 30% Testing ad spend: "
            "all 100% of Platform Ad Spend (70% Scaling + 30% Testing) goes directly to Meta/Google/LinkedIn, "
            "while Asset Production pays for shoots, UGC creators, editing, and design. GST & agency retainer are extra."
        ),
    }


def build_scale_roadmap(req: ScalePlanRequest) -> dict[str, Any]:
    """Compute realistic unit economics, media/asset budget split & a 4-stage IG -> YT -> LinkedIn roadmap."""
    # Budget-first mode: client gives a fixed ad spend cap -> compute realistic leads & disbursals
    if req.client_total_ad_budget is not None and req.target_monthly_disbursals is None:
        planning_mode = "budget_first"
        target_monthly = round(req.client_total_ad_budget, 2)
        required_blended_cpl = round(req.target_cpl, 2) if req.target_cpl is not None else 45.0
        effective_leads = max(1, int(math.floor(target_monthly / max(1.0, required_blended_cpl))))
        expected_q_leads_tmp = int(round(effective_leads * req.expected_qualified_rate))
        expected_disbursals = int(round(expected_q_leads_tmp * req.expected_disbursal_rate))
    # If client gives final Disbursal / Sales target, back-calculate required leads
    elif req.target_monthly_disbursals is not None:
        planning_mode = "disbursal_first"
        lead_to_disbursal = round(req.expected_qualified_rate * req.expected_disbursal_rate, 6)
        effective_leads = int(math.ceil(req.target_monthly_disbursals / max(0.0001, lead_to_disbursal)))
        expected_disbursals = req.target_monthly_disbursals
        if req.target_cpl is not None:
            target_monthly = req.target_monthly_budget or round(effective_leads * req.target_cpl, 2)
            required_blended_cpl = round(req.target_cpl, 2)
        else:
            target_monthly = req.target_monthly_budget or 900000.0
            required_blended_cpl = round(target_monthly / effective_leads, 2)
    else:
        planning_mode = "goal_first"
        effective_leads = req.target_monthly_leads
        expected_q_leads_tmp = int(round(effective_leads * req.expected_qualified_rate))
        expected_disbursals = int(round(expected_q_leads_tmp * req.expected_disbursal_rate))
        if req.target_cpl is not None:
            target_monthly = req.target_monthly_budget or round(effective_leads * req.target_cpl, 2)
            required_blended_cpl = round(req.target_cpl, 2)
        else:
            target_monthly = req.target_monthly_budget or 900000.0
            required_blended_cpl = round(target_monthly / effective_leads, 2)

    if req.start_monthly_budget is not None:
        start_monthly = req.start_monthly_budget
    else:
        # Safe starting budget: >= 50 events/week learning exit (~200 leads/mo) or 15% of final scale
        learning_floor = required_blended_cpl * 200.0
        start_monthly = min(target_monthly, max(learning_floor, round(target_monthly * 0.15, 0)))

    start_daily = round(start_monthly / 30.0, 0)
    target_daily = round(target_monthly / 30.0, 0)
    daily_leads_at_scale = round(effective_leads / 30.0, 0)
    expected_q_leads = int(round(effective_leads * req.expected_qualified_rate))
    cost_per_qualified = round(target_monthly / max(1, expected_q_leads), 2)
    cost_per_disbursal = round(target_monthly / max(1, expected_disbursals), 2)

    # Realism & Expectation Verification Check (never over-promise clients)
    warnings: list[str] = []
    realism_status = "realistic"
    if required_blended_cpl < 30.0:
        realism_status = "unrealistic_risk"
        warnings.append(
            f"UNREALISTIC CLIENT EXPECTATION RISK: {req.currency} {required_blended_cpl:.0f} CPL for {effective_leads:,} leads "
            f"({expected_disbursals:,} disbursals) is below typical Indian Meta/YouTube acquisition floors without heavy organic/brand demand. "
            f"Advise the client to budget for a realistic {req.currency} 40–65 CPL range or reduce lead volume commitment until Stage 1 Meta/Google data proves otherwise."
        )
    elif required_blended_cpl < 65.0:
        realism_status = "aggressive"
        warnings.append(
            f"Aggressive target CPL ({req.currency} {required_blended_cpl:.0f}) to hit {effective_leads:,} leads / {expected_disbursals:,} disbursals "
            f"on {req.currency} {target_monthly:,.0f}/mo. Require Meta Instant Forms with 2 qualifying questions (Monthly Salary + PAN/City) "
            "and verify actual 7-day CPL + Qualified % in Meta/Google before committing Stage 2+ budgets to the client."
        )
    if req.expected_qualified_rate * req.expected_disbursal_rate > 0.08:
        realism_status = "unrealistic_risk"
        warnings.append(
            f"Overall Lead-to-Disbursal assumption ({req.expected_qualified_rate*req.expected_disbursal_rate*100:.1f}%) is very high for cold paid social; "
            "typical cold personal-loan funnel converts 1.5%–3.5% of raw leads into disbursals."
        )
    warnings.append(
        "Data-Verified Promise Rule: Stage 2, 3, and 4 budgets are ONLY unlocked after live Meta (Instagram + Facebook) and Google (YouTube) "
        "7-day telemetry + CRM Qualified/Disbursal feedback confirm CPL and conversion rates inside Growth OS."
    )

    stages = [
        {
            "stage": 1,
            "name": "Stage 1: IG Validation & Signal Seeding",
            "monthly_budget_range": f"{req.currency} {start_monthly:,.0f} – {start_monthly*1.5:,.0f}/mo",
            "daily_budget": round(start_daily, 0),
            "channels": ["Instagram (Reels, Stories, Feed)"],
            "structure": [
                "Andromeda Consolidated Setup (70%): 1 Broad 18+ Leads CBO (serviceable cities) with 8–12 genuinely diverse formats (UGC Reels, EMI Screen Demos, Proof Statics, Carousels — NOT micro-tweaks).",
                "Instant Form Conditional Logic: Add Salary Bracket & City/PIN branching with 'Close Form' screen for disqualifiers + Phone/OTP check.",
                "ABO Sandbox (30%) + Optional Reel Views Seeding (₹300/day): Validate new angles, then transfer winning Post ID into Scaling CBO.",
            ],
            "gate_to_next_stage": (
                f"At least 2 distinct creative formats hitting CPL <= {req.currency} {required_blended_cpl*1.25:.0f} "
                "for 5+ consecutive days with >= 200 monthly leads & >= 25% qualified rate — ready to switch to Conversion Leads CAPI."
            ),
        },
        {
            "stage": 2,
            "name": "Stage 2: IG Conversion Leads + Post ID Scaling",
            "monthly_budget_range": f"{req.currency} {target_monthly*0.25:,.0f} – {target_monthly*0.45:,.0f}/mo",
            "daily_budget": round(target_daily * 0.35, 0),
            "channels": ["Instagram (Advantage+ / CBO + CAPI for CRM)"],
            "structure": [
                "Switch performance goal from Volume Leads -> Conversion Leads (CAPI for CRM passing 15–17 digit lead_id at SQL/Qualified stage).",
                "Move winning Testing ads into Scaling CBO using 'Use Existing Post' (Post ID) so likes/comments transfer.",
                "Increase Scaling CBO budget by +15% to +20% ONLY once every 48–72 hours if BOTH 3d & 7d CPL and Qualified Lead Rate (>=20%) pass.",
            ],
            "gate_to_next_stage": (
                f"Scaling CBO stable at {req.currency} {target_daily*0.35:,.0f}/day with frequency < 2.6, Hook Rate >= 25%, and 5-min Speed-to-Lead WhatsApp SLA active."
            ),
        },
        {
            "stage": 3,
            "name": "Stage 3: Cost-Cap Surf + YouTube Demand Gen",
            "monthly_budget_range": f"{req.currency} {target_monthly*0.50:,.0f} – {target_monthly*0.75:,.0f}/mo",
            "daily_budget": round(target_daily * 0.65, 0),
            "channels": ["Instagram (CBO + Cost Cap)", "YouTube (Google Demand Gen)"],
            "structure": [
                f"Instagram Cost Cap Surf Campaign: duplicate top 3 Post IDs with Cost Cap at {req.currency} {required_blended_cpl*1.1:.0f} (only spends on efficient auction days).",
                "YouTube Demand Gen (replaces deprecated Video Action Campaigns): upload dedicated 9:16 Shorts + 16:9 In-Stream + 1:1 Square assets + 2.5%–5% Lookalike of CRM Qualified Borrowers.",
                "Ad-Group Channel Controls (Dec 2026 Demand Gen rule): campaign-level Display opt-out is retired, so restrict placements at the Ad Group level (YouTube Shorts/In-Stream/In-Feed only) to prevent Google Display Network from draining lead budget.",
            ],
            "gate_to_next_stage": (
                "Demand Gen hits >=30 conversions/30d to lock Target CPA + steady 350–500 leads/day across IG + YT."
            ),
        },
        {
            "stage": 4,
            "name": "Stage 4: Full-Scale Multi-Channel Engine (15k–25k Leads/Mo)",
            "monthly_budget_range": f"{req.currency} {target_monthly*0.85:,.0f} – {target_monthly*1.1:,.0f}/mo",
            "daily_budget": target_daily,
            "channels": ["Instagram (60%)", "YouTube Demand Gen (25%)", "LinkedIn (15% Salaried High-Ticket)"],
            "structure": [
                "Instagram (60%): Conversion Leads CBO + Cost-Cap Surf + Retargeting; refresh 8–10 conceptually diverse creatives/week.",
                "YouTube Demand Gen (25%): Standard Pacing, Search Custom Intent + CRM Lookalikes, multi-format 9:16/16:9/1:1.",
                "LinkedIn (15%): 50k–100k ICP sweet spot (3-layer targeting: Job Function + Seniority + Metro/Company Size), Thought Leader Ads + 3–4 field Lead Gen Form with 1 custom disqualifier; keep weekly freq 1.5–2.5 & rotate monthly.",
                "5-Min Speed-to-Lead Automation: Instant WhatsApp + IVR call triggered on every webhook submission.",
            ],
            "gate_to_next_stage": "Sustain 15k–25k leads/mo while keeping Blended Cost per Disbursal profitable.",
        },
    ]

    simple_campaign_playbooks = {
        "reel_views_and_awareness": {
            "objective": "Awareness / ThruPlay (or Video Views)",
            "setup": "Broad Geo, Reels + Stories placement only, lowest cost, Frequency cap 2 per 7 days.",
            "when_to_scale": "Hook Rate (3s plays / impressions) >= 28% and CPM <= target. Scale +20% every 48h.",
            "when_not_to_scale": "Frequency > 2.5 or Hook Rate < 18% — swap the first 3 seconds of the Reel instead of adding budget.",
        },
        "engagement_and_social_proof": {
            "objective": "Engagement (Post Engagement)",
            "setup": "Promote your exact dark/organic Reel Post ID with CTA comment keyword (e.g. 'EMI' or 'CHECK').",
            "when_to_scale": "Cost per Engagement <= target and saves/shares ratio is rising. Once Post has 50+ likes/comments, promote that exact Post ID into your Leads campaign.",
            "when_not_to_scale": "Comments are negative/spam or CPE spikes > 1.5x baseline.",
        },
    }

    compliance_and_quality_rules = [
        "Meta India Financial Verification: Principal RBI-registered NBFC/Bank must verify Business Manager & run ads; always set targeting to 18+.",
        "Strict >90-Day Tenure & Zero Distress Copy: Never use 'struggling with debt', 'bad credit', 'need cash urgently', or <90-day payday wording (instant Meta rejection). State APR range + 6–60 month tenure.",
        "Conversion Leads + Conditional Logic: Use 'Close Form' branching on Instant Forms for ineligible salary/PIN, capture 15–17 digit Meta lead_id, and send SQL milestones (1%–40% rate, >=200 leads/mo) via CAPI for CRM.",
        "5-Minute Speed-to-Lead & Payday Cycles: Trigger WhatsApp/IVR auto-responder within 5 minutes of submission, and evaluate performance on 3d+7d rolling windows across India's 1st–10th salary cycle.",
    ]

    media_plan = _build_media_and_asset_plan(target_monthly, req.creative_production_pct, req.currency)

    return {
        "brand": req.brand,
        "niche": req.niche,
        "currency": req.currency,
        "planning_mode": planning_mode,
        "realism_status": realism_status,
        "unit_economics": {
            "start_monthly_budget": start_monthly,
            "start_daily_budget": start_daily,
            "target_monthly_budget": target_monthly,
            "target_daily_budget": target_daily,
            "target_monthly_leads": effective_leads,
            "required_daily_leads": daily_leads_at_scale,
            "required_blended_cpl": required_blended_cpl,
            "expected_qualified_leads": expected_q_leads,
            "expected_cost_per_qualified_lead": cost_per_qualified,
            "expected_disbursals": expected_disbursals,
            "expected_cost_per_disbursal": cost_per_disbursal,
        },
        "media_plan": media_plan,
        "warnings": warnings,
        "stages": stages,
        "simple_campaign_playbooks": simple_campaign_playbooks,
        "compliance_and_quality_rules": compliance_and_quality_rules,
    }
