"""Imports content-intel runs and compiles 3:2:2 modular Hook x Angle x CTA ad matrices."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

from growth_os.director.compliance import lint_ad_creative
from growth_os.models import CampaignGoal, CreativeVariant, Platform
from growth_os.store import GrowthStore


DEFAULT_CTAS: dict[CampaignGoal, list[str]] = {
    CampaignGoal.LEADS: ["Check Eligibility in 60s", "Get Your Custom Offer on WhatsApp"],
    CampaignGoal.REVENUE: ["Claim Launch Offer Today", "Start Instant Setup"],
    CampaignGoal.TRAFFIC: ["Read Full Breakdown", "See Live Demo"],
    CampaignGoal.ENGAGEMENT: ["Comment 'SYSTEM' for Template", "Save This Checklist"],
    CampaignGoal.AWARENESS: ["Watch Full 60s Breakdown", "Follow for Daily Playbooks"],
}

PLATFORM_FORMAT_MIX: dict[Platform, list[str]] = {
    Platform.META: [
        "vertical_reel_ugc_9_16",
        "screen_demo_9_16",
        "static_proof_card_4_5",
        "carousel_breakdown_1_1",
    ],
    Platform.TIKTOK: [
        "spark_ugc_9_16",
        "founder_pov_9_16",
        "split_screen_demo_9_16",
    ],
    Platform.GOOGLE: [
        "youtube_shorts_9_16",
        "youtube_instream_16_9",
        "demand_gen_square_1_1",
    ],
    Platform.LINKEDIN: [
        "thought_leader_post",
        "document_carousel_pdf",
        "native_video_1_1",
        "single_image_4_5",
    ],
}


def list_content_intel_runs(runs_dir: Path) -> list[str]:
    if not runs_dir.exists():
        return []
    runs = [
        p.name
        for p in sorted(runs_dir.iterdir(), reverse=True)
        if p.is_dir() and (p / "full_result.json").exists()
    ]
    return runs


def list_all_intel_runs(runs_dirs: Path | list[Path]) -> list[str]:
    """Return unique run folder names across Content Intel and Niche Scrape OS, newest first."""
    dirs = [runs_dirs] if isinstance(runs_dirs, Path) else list(runs_dirs)
    seen: set[str] = set()
    found: list[str] = []
    for d in dirs:
        for name in list_content_intel_runs(d):
            if name not in seen:
                seen.add(name)
                found.append(name)
    return sorted(found, reverse=True)


def _resolve_intel_run_file(dirs: list[Path], run_name: Optional[str]) -> tuple[str, Path] | tuple[None, None]:
    runs = list_all_intel_runs(dirs)
    if not runs:
        return None, None
    chosen = run_name if (run_name and run_name in runs) else runs[0]
    for d in dirs:
        candidate = d / chosen / "full_result.json"
        if candidate.exists():
            return chosen, candidate
    return None, None


def import_content_intel_run(
    store: GrowthStore,
    runs_dir: Path | list[Path],
    *,
    run_name: Optional[str] = None,
    platform: Platform = Platform.META,
    goal: CampaignGoal = CampaignGoal.LEADS,
    max_variants: int = 12,
) -> list[CreativeVariant]:
    """Read a Content Intel or Niche Scrape OS run and build modular Hook x Angle x CTA CreativeVariants."""
    dirs = [runs_dir] if isinstance(runs_dir, Path) else list(runs_dir)
    chosen, result_file = _resolve_intel_run_file(dirs, run_name)
    if not chosen or not result_file:
        return []
    data = json.loads(result_file.read_text(encoding="utf-8"))

    hooks = data.get("viral_hooks") or []
    pains = data.get("pain_points") or []
    scripts = data.get("scripts") or []
    short_scripts = data.get("short_scripts") or []
    ctas = DEFAULT_CTAS[goal]

    # Build rich angle pool from content-intel scripts, niche-scrape-os short_scripts, or pain points
    angles: list[dict[str, str]] = []
    for s in scripts[:4]:
        angles.append(
            {
                "angle": s.get("topic") or "Core Mechanism",
                "pain_point": s.get("core_pain_point") or "",
                "body": str(s.get("short_video_script") or s.get("core_aspiration") or "")[:280],
            }
        )
    if not angles and short_scripts:
        for s in short_scripts[:4]:
            plat_copy = (
                s.get("youtube_shorts") if platform == Platform.GOOGLE else (s.get("instagram_reel") or s.get("facebook_reel"))
            )
            body_text = plat_copy or " ".join(s.get("retention_beats") or []) or s.get("hook_0_3s") or ""
            angles.append(
                {
                    "angle": s.get("topic") or "Core Mechanism",
                    "pain_point": s.get("target_pain_point") or "",
                    "body": str(body_text)[:280],
                }
            )
    if not angles and pains:
        for p in pains[:3]:
            angles.append(
                {
                    "angle": p.get("title") or "Pain Relief",
                    "pain_point": p.get("india_angle") or p.get("summary") or "",
                    "body": p.get("summary") or "",
                }
            )
    if not angles:
        angles = [{"angle": "ROI & Speed", "pain_point": "Manual overhead", "body": "Automate workflows in 7 days."}]

    hook_texts = [h.get("title", "").strip() for h in hooks[:3] if h.get("title")]
    for s in short_scripts:
        h0 = str(s.get("hook_0_3s") or "").strip()
        if h0 and h0 not in hook_texts and len(hook_texts) < 3:
            hook_texts.append(h0)
    if not hook_texts:
        hook_texts = [
            "Stop losing qualified leads to slow follow-ups",
            "3-step system top performers use to scale smoothly",
            "Why 80% of ad budgets fail in the first 72 hours",
        ]

    formats = PLATFORM_FORMAT_MIX[platform]
    variants: list[CreativeVariant] = []
    idx = 0
    for h_idx, hook in enumerate(hook_texts[:3]):
        hook_score = float(hooks[h_idx].get("score", 30.0)) if h_idx < len(hooks) else 25.0
        for a_idx, ang in enumerate(angles[:2]):
            for c_idx, cta in enumerate(ctas[:2]):
                if len(variants) >= max_variants:
                    break
                fmt = formats[idx % len(formats)]
                idx += 1
                compliance = lint_ad_creative(f"{hook} {ang['body']}", niche=chosen)
                status = "ready" if compliance.passed else "compliance_fix_needed"
                variant = CreativeVariant(
                    id=f"cr_{chosen[:12]}_{platform.value}_{idx:02d}",
                    name=f"[{platform.value.upper()}] H{h_idx+1} × A{a_idx+1} ({fmt})",
                    source_run=chosen,
                    platform=platform,
                    goal=goal,
                    format=fmt,
                    hook=hook,
                    angle=ang["angle"],
                    body_summary=ang["body"],
                    cta=cta,
                    pain_point=ang["pain_point"],
                    status=status,
                    score=round(hook_score + (2.0 if a_idx == 0 else 0.0) - (15.0 if not compliance.passed else 0.0), 1),
                )
                store.upsert_creative(variant)
                variants.append(variant)

    return variants


def compute_creative_diversity_report(variants: list[CreativeVariant]) -> dict[str, Any]:
    """Check Andromeda / Demand Gen multi-format & multi-angle diversity."""
    formats = sorted({v.format for v in variants})
    angles = sorted({v.angle for v in variants})
    ready_count = sum(1 for v in variants if v.status == "ready")
    needs_fix = sum(1 for v in variants if v.status == "compliance_fix_needed")
    is_diverse = len(formats) >= 3 and len(angles) >= 2
    return {
        "total_variants": len(variants),
        "ready_variants": ready_count,
        "compliance_fix_needed": needs_fix,
        "distinct_formats": formats,
        "distinct_angles": angles,
        "andromeda_diverse": is_diverse,
        "advice": (
            "Strong format & angle diversity for Meta Andromeda / Google Demand Gen retrieval."
            if is_diverse
            else "Low diversity: mix >=3 distinct formats (UGC Reel, Screen Demo, Static Card, Carousel) so retrieval engines reach new buyer pockets."
        ),
    }


def generate_campaign_blueprint(
    *,
    niche: str,
    platform: Platform,
    goal: CampaignGoal,
    daily_budget: float,
    currency: str = "INR",
) -> dict[str, Any]:
    """Generate a state-of-the-art 2026 campaign launch blueprint per channel."""
    testing_budget = round(daily_budget * 0.30, 2)
    scaling_budget = round(daily_budget * 0.70, 2)

    if platform == Platform.META:
        arch = {
            "andromeda_consolidated_structure": {
                "type": "1 Consolidated Broad Ad Set (8–15 diverse formats) + 1 ABO Sandbox for new weekly concepts",
                "targeting": "Broad 18+ (mandatory for financial products); no interest micro-stacking",
                "form_setup": "Instant Form with Conditional Logic ('Close Form' for ineligible salary/city) + OTP/Phone check",
                "optimization": "Switch from Volume Leads -> Conversion Leads (CAPI for CRM with lead_id) once >=200 leads/mo",
            },
            "scaling_campaign": {
                "type": "Advantage+ / CBO Consolidated + Cost-Cap Surf",
                "graduation_rule": "Move winning Post IDs into Scaling CBO; increase budget +15–20% every 48–72h only if Qualified Lead Rate >= 20%",
            },
        }
    elif platform == Platform.GOOGLE:
        arch = {
            "demand_gen_campaign": {
                "type": "Google Ads Demand Gen (replaces deprecated Video Action Campaigns)",
                "creative_3x3_rule": "Upload dedicated 9:16 (YouTube Shorts), 16:9 (In-Stream), AND 1:1 (Square) assets (never rely solely on auto-cropped horizontal video)",
                "audiences": "2.5%–5% Lookalikes from CRM Closed/Qualified customer lists + Search Custom Intent keywords",
                "bidding": "Start Max Clicks/Max Conversions (7–14d) -> switch to Target CPA after >=30 conversions in 30d; use Standard Pacing",
                "channel_control": "Set Ad-Group Channel Controls explicitly (since Dec 2026 Demand Gen defaults target_content_network=true at campaign level; uncheck Google Display Network at Ad Group level so Display doesn't silently drain YouTube lead budget)",
            }
        }
    elif platform == Platform.LINKEDIN:
        arch = {
            "icp_lead_gen_campaign": {
                "audience_sweet_spot": "50,000 – 100,000 members (layer 3 criteria: Job Function + Seniority + Metro/Company Size)",
                "exclusions": "Exclude current customers, employees, competitors, and entry-level roles",
                "creative_mix": "Thought Leader Ads (exec/founder profile) + 1080x1080 / 1080x1920 video + Document Carousels (rotate monthly)",
                "lead_form": "3–4 pre-filled fields + 1 custom disqualifier question + Calendar/WhatsApp CTA on Thank-You screen",
                "frequency_guard": "Keep TOFU weekly frequency between 1.5 and 2.5; feed MQL/SQL back via LinkedIn CAPI",
            }
        }
    else:
        arch = {
            "testing_and_scaling": {
                "split": f"30% Testing ({testing_budget}) / 70% Scaling ({scaling_budget})",
                "rule": "Mix >=3 native vertical formats and scale +15-20% every 48-72h",
            }
        }

    return {
        "niche": niche,
        "platform": platform.value,
        "goal": goal.value,
        "currency": currency,
        "recommended_split": {
            "testing_sandbox_30pct": testing_budget,
            "scaling_winners_70pct": scaling_budget,
        },
        "architecture": arch,
        "tracking_checklist": [
            "Meta CAPI for CRM wired with 15–17 digit lead_id + action_source='system_generated' for Conversion Leads",
            "5-minute Speed-to-Lead WhatsApp/Call auto-responder triggered immediately on webhook receipt",
            f"UTM template: utm_source={platform.value}&utm_medium=paid&utm_campaign={{{{campaign.name}}}}&utm_content={{{{ad.name}}}}",
        ],
    }
