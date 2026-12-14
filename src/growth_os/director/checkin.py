"""Zero-API CSV / manual daily check-in importer, Mintokredit preset & Human Action Sheet."""

from __future__ import annotations

import csv
from datetime import datetime, timedelta, timezone
import io
import re
from typing import Any, Optional

from growth_os.config import GrowthOSConfig
from growth_os.creative.pipeline import import_content_intel_run
from growth_os.models import (
    ActionType,
    AuditLogEntry,
    CampaignEntity,
    CampaignGoal,
    CampaignRole,
    DailyMetric,
    EntityStatus,
    GoalTarget,
    Platform,
    ProposalStatus,
)
from growth_os.store import GrowthStore


def _slug_id(platform: Platform, name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:36]
    return f"{platform.value}_{slug}"


def _pick(row: dict[str, str], keys: list[str], default: str = "0") -> str:
    lower_map = {k.strip().lower(): (v or "").strip() for k, v in row.items() if k}
    for k in keys:
        if k in lower_map and lower_map[k] != "":
            return lower_map[k]
    return default


def _to_float(val: str) -> float:
    cleaned = re.sub(r"[^0-9.\-]", "", val or "")
    return float(cleaned) if cleaned else 0.0


def _to_int(val: str) -> int:
    return int(round(_to_float(val)))


def import_ads_csv(
    store: GrowthStore,
    csv_text: str,
    *,
    platform: Platform = Platform.META,
    default_goal: CampaignGoal = CampaignGoal.LEADS,
    default_target_cpl: float = 55.0,
) -> dict[str, int]:
    """Parse Meta/Google/LinkedIn Ads Manager CSV export into normalized entities & daily metrics."""
    reader = csv.DictReader(io.StringIO(csv_text.strip()))
    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    entities_seen: set[str] = set()
    rows_imported = 0

    for row in reader:
        name = _pick(row, ["ad set name", "adset name", "campaign name", "campaign", "name"], "")
        if not name or name.lower() in {"total", "all"}:
            continue
        eid = _slug_id(platform, name)
        date = _pick(row, ["day", "date", "reporting starts", "time"], today_str)[:10]
        spend = _to_float(_pick(row, ["amount spent (inr)", "amount spent", "spend", "cost"]))
        budget = _to_float(_pick(row, ["daily budget", "ad set budget", "budget"])) or max(500.0, spend)

        if eid not in entities_seen:
            existing = store.get_entity(eid)
            if not existing:
                role = CampaignRole.TESTING if "test" in name.lower() or "abo" in name.lower() else CampaignRole.SCALING
                store.upsert_entity(
                    CampaignEntity(
                        id=eid,
                        platform=platform,
                        account_id=f"manual_{platform.value}",
                        name=name,
                        goal=default_goal,
                        role=role,
                        status=EntityStatus.ACTIVE,
                        daily_budget=round(budget, 2),
                        targets=GoalTarget(target_cpa=default_target_cpl, max_cpa=round(default_target_cpl * 1.7, 2)),
                    )
                )
            entities_seen.add(eid)

        impressions = _to_int(_pick(row, ["impressions", "impr."]))
        reach = _to_int(_pick(row, ["reach"])) or int(impressions * 0.82)
        clicks = _to_int(_pick(row, ["clicks (all)", "clicks"]))
        link_clicks = _to_int(_pick(row, ["link clicks", "outbound clicks"])) or clicks
        lpv = _to_int(_pick(row, ["landing page views"]))
        v3s = _to_int(_pick(row, ["3-second video plays", "video plays at 3s", "3s video views"]))
        thru = _to_int(_pick(row, ["thruplays", "video views"]))
        likes = _to_int(_pick(row, ["post reactions", "likes", "reactions"]))
        leads = _to_int(_pick(row, ["leads", "results", "conversions", "on-facebook leads"]))
        purchases = _to_int(_pick(row, ["purchases"]))
        revenue = _to_float(_pick(row, ["purchases conversion value", "conversion value", "revenue"]))

        store.upsert_daily_metric(
            DailyMetric(
                entity_id=eid,
                platform=platform,
                date=date,
                spend=spend,
                impressions=impressions,
                reach=reach,
                clicks=clicks,
                link_clicks=link_clicks,
                landing_page_views=lpv,
                video_3s_views=v3s,
                thruplays=thru,
                likes=likes,
                leads=leads,
                purchases=purchases,
                revenue=revenue,
            )
        )
        rows_imported += 1

    store.append_audit(
        AuditLogEntry(
            actor="human",
            event_type="csv_telemetry_imported",
            details={"platform": platform.value, "entities": len(entities_seen), "rows": rows_imported},
        )
    )
    return {"entities": len(entities_seen), "rows": rows_imported}


def record_manual_checkin(
    store: GrowthStore,
    *,
    entity_id: str,
    entity_name: Optional[str] = None,
    platform: Platform = Platform.META,
    goal: CampaignGoal = CampaignGoal.LEADS,
    daily_budget: float = 2000.0,
    target_cpa: Optional[float] = 55.0,
    date: Optional[str] = None,
    spend: float = 0.0,
    impressions: int = 0,
    reach: int = 0,
    link_clicks: int = 0,
    landing_page_views: int = 0,
    video_3s_views: int = 0,
    likes: int = 0,
    leads: int = 0,
    qualified_leads: int = 0,
    revenue: float = 0.0,
) -> DailyMetric:
    """Quick 15-second human daily check-in for a single campaign."""
    existing = store.get_entity(entity_id)
    if not existing:
        store.upsert_entity(
            CampaignEntity(
                id=entity_id,
                platform=platform,
                account_id=f"manual_{platform.value}",
                name=entity_name or entity_id,
                goal=goal,
                role=CampaignRole.SCALING,
                status=EntityStatus.ACTIVE,
                daily_budget=daily_budget,
                targets=GoalTarget(
                    target_cpa=target_cpa,
                    max_cpa=round(target_cpa * 1.7, 2) if target_cpa else None,
                ),
            )
        )
    day = date or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    metric = DailyMetric(
        entity_id=entity_id,
        platform=platform,
        date=day,
        spend=spend,
        impressions=impressions,
        reach=reach or int(impressions * 0.8),
        clicks=link_clicks,
        link_clicks=link_clicks,
        landing_page_views=landing_page_views,
        video_3s_views=video_3s_views,
        likes=likes,
        leads=leads,
        qualified_leads=qualified_leads,
        revenue=revenue,
    )
    store.upsert_daily_metric(metric)
    store.append_audit(
        AuditLogEntry(
            actor="human",
            event_type="manual_checkin_recorded",
            entity_id=entity_id,
            details={"date": day, "spend": spend, "leads": leads, "qualified_leads": qualified_leads},
        )
    )
    return metric


def seed_mintokredit_preset(store: GrowthStore, config: GrowthOSConfig) -> dict[str, int]:
    """Seed Mintokredit Personal Loans IG -> YouTube -> LinkedIn scaling scenario."""
    now = datetime.now(timezone.utc)
    entities = [
        CampaignEntity(
            id="ig_mintokredit_cbo_scale",
            platform=Platform.META,
            account_id="ig_mintokredit",
            name="IG | CBO Scaling | Mintokredit Personal Loans (Instant Form)",
            goal=CampaignGoal.LEADS,
            role=CampaignRole.SCALING,
            status=EntityStatus.ACTIVE,
            daily_budget=4500.0,
            post_id="ig_post_998811",
            weekly_conversion_events=520,
            last_budget_change_at=now - timedelta(hours=60),
            targets=GoalTarget(target_cpa=52.0, max_cpa=85.0, min_ctr=0.009, max_frequency=3.0),
        ),
        CampaignEntity(
            id="ig_mintokredit_abo_hook_b",
            platform=Platform.META,
            account_id="ig_mintokredit",
            name="IG | ABO Creative Test | 2-Min Approval Hinglish Reel",
            goal=CampaignGoal.LEADS,
            role=CampaignRole.TESTING,
            status=EntityStatus.ACTIVE,
            daily_budget=1500.0,
            post_id="ig_post_998877",
            weekly_conversion_events=210,
            last_budget_change_at=now - timedelta(hours=80),
            targets=GoalTarget(target_cpa=52.0, max_cpa=85.0, min_ctr=0.009),
        ),
        CampaignEntity(
            id="ig_mintokredit_reel_views",
            platform=Platform.META,
            account_id="ig_mintokredit",
            name="IG | Reel Views & Social Proof | Zero Hidden Fees",
            goal=CampaignGoal.AWARENESS,
            role=CampaignRole.SEEDING,
            status=EntityStatus.ACTIVE,
            daily_budget=600.0,
            last_budget_change_at=now - timedelta(hours=55),
            targets=GoalTarget(target_cpm=95.0, max_cpm=160.0, min_hook_rate=0.25, max_frequency=2.5),
        ),
        CampaignEntity(
            id="ig_mintokredit_fatigued_v1",
            platform=Platform.META,
            account_id="ig_mintokredit",
            name="IG | Static Carousel v1 | Old Loan Offer (Fatiguing)",
            goal=CampaignGoal.LEADS,
            role=CampaignRole.RETARGETING,
            status=EntityStatus.ACTIVE,
            daily_budget=1200.0,
            last_budget_change_at=now - timedelta(hours=72),
            targets=GoalTarget(target_cpa=55.0, max_cpa=85.0, max_frequency=2.7),
        ),
        CampaignEntity(
            id="yt_mintokredit_shorts_intent",
            platform=Platform.GOOGLE,
            account_id="yt_mintokredit",
            name="YouTube | Demand Gen Shorts | EMI & Personal Loan Intent",
            goal=CampaignGoal.LEADS,
            role=CampaignRole.SCALING,
            status=EntityStatus.ACTIVE,
            daily_budget=3000.0,
            weekly_conversion_events=280,
            last_budget_change_at=now - timedelta(hours=16),  # Cooldown active!
            targets=GoalTarget(target_cpa=62.0, max_cpa=95.0, min_ctr=0.008),
        ),
        CampaignEntity(
            id="li_mintokredit_salaried_test",
            platform=Platform.LINKEDIN,
            account_id="li_mintokredit",
            name="LinkedIn | Salaried Metro Pros | Generic Banner (High CPL)",
            goal=CampaignGoal.LEADS,
            role=CampaignRole.TESTING,
            status=EntityStatus.ACTIVE,
            daily_budget=1800.0,
            last_budget_change_at=now - timedelta(hours=96),
            targets=GoalTarget(target_cpa=140.0, max_cpa=220.0, min_ctr=0.006),
        ),
    ]
    for e in entities:
        store.upsert_entity(e)

    rows = 0
    for day_offset in range(9, -1, -1):
        day = (now - timedelta(days=day_offset)).strftime("%Y-%m-%d")
        idx = 9 - day_offset

        # IG Scaling CBO: ~₹43 CPL vs ₹52 target -> SCALE_UP
        store.upsert_daily_metric(
            DailyMetric(
                entity_id="ig_mintokredit_cbo_scale",
                platform=Platform.META,
                date=day,
                spend=4400.0,
                impressions=46000,
                reach=34000,
                clicks=920,
                link_clicks=740,
                landing_page_views=590,
                video_3s_views=15200,
                thruplays=4900,
                likes=185,
                comments=31,
                shares=22,
                leads=102,
                qualified_leads=41,
            )
        )
        rows += 1

        # IG ABO Hook B: ~₹41 CPL -> PROMOTE_WINNER
        store.upsert_daily_metric(
            DailyMetric(
                entity_id="ig_mintokredit_abo_hook_b",
                platform=Platform.META,
                date=day,
                spend=1450.0,
                impressions=17000,
                reach=14000,
                clicks=360,
                link_clicks=290,
                landing_page_views=240,
                video_3s_views=6100,
                thruplays=1950,
                likes=110,
                comments=19,
                shares=16,
                leads=35,
                qualified_leads=16,
            )
        )
        rows += 1

        # IG Reel Views Seeding: CPM ~75, Hook Rate 35% -> SCALE_UP
        store.upsert_daily_metric(
            DailyMetric(
                entity_id="ig_mintokredit_reel_views",
                platform=Platform.META,
                date=day,
                spend=580.0,
                impressions=7700,
                reach=6500,
                clicks=140,
                link_clicks=95,
                video_3s_views=2700,
                thruplays=1100,
                likes=160,
                comments=18,
                shares=29,
                saves=44,
            )
        )
        rows += 1

        # IG Fatigued Static: Frequency rises 1.8 -> 3.5, CTR & Hook drop -> ROTATE_CREATIVE
        impr = 12000
        freq_mult = 1.0 + idx * 0.14
        reach = int(impr / (1.75 * freq_mult))
        ctr = max(0.0055, 0.020 - idx * 0.0016)
        lc = int(impr * ctr)
        store.upsert_daily_metric(
            DailyMetric(
                entity_id="ig_mintokredit_fatigued_v1",
                platform=Platform.META,
                date=day,
                spend=1150.0 + idx * 30.0,
                impressions=impr,
                reach=reach,
                clicks=lc + 12,
                link_clicks=lc,
                landing_page_views=int(lc * 0.7),
                video_3s_views=int(impr * max(0.12, 0.30 - idx * 0.02)),
                leads=24 if idx < 5 else 13,
                qualified_leads=8 if idx < 5 else 4,
            )
        )
        rows += 1

        # YouTube Shorts: strong ₹51 CPL, but 16h cooldown active -> HOLD
        store.upsert_daily_metric(
            DailyMetric(
                entity_id="yt_mintokredit_shorts_intent",
                platform=Platform.GOOGLE,
                date=day,
                spend=2950.0,
                impressions=28000,
                reach=24000,
                clicks=340,
                link_clicks=310,
                landing_page_views=245,
                video_3s_views=9800,
                thruplays=3600,
                leads=58,
                qualified_leads=26,
            )
        )
        rows += 1

        # LinkedIn Salaried Test: ₹450 CPL vs ₹140 target -> PAUSE
        store.upsert_daily_metric(
            DailyMetric(
                entity_id="li_mintokredit_salaried_test",
                platform=Platform.LINKEDIN,
                date=day,
                spend=1750.0,
                impressions=6500,
                reach=5100,
                clicks=34,
                link_clicks=28,
                landing_page_views=15,
                leads=4,
                qualified_leads=2,
            )
        )
        rows += 1

    # Also auto-import personal-loans content-intel run if available
    runs_dir = config.content_intel_runs_dir
    imported_creatives = 0
    if runs_dir.exists():
        variants = import_content_intel_run(
            store,
            runs_dir,
            run_name="personal-loans_20261210_194107",
            platform=Platform.META,
            goal=CampaignGoal.LEADS,
        )
        imported_creatives = len(variants)

    return {"entities": len(entities), "daily_metric_rows": rows, "creatives_imported": imported_creatives}


def build_human_action_sheet(store: GrowthStore) -> dict[str, Any]:
    """Translate pending/recent proposals into plain-English instructions for human media buyers."""
    proposals = store.list_proposals(limit=100)
    do_now: list[dict[str, Any]] = []
    do_not_touch: list[dict[str, Any]] = []
    make_creatives: list[dict[str, Any]] = []

    for p in proposals:
        if p.status != ProposalStatus.PENDING:
            continue
        if p.action == ActionType.SCALE_UP:
            pct = ((p.proposed_budget - p.current_budget) / p.current_budget * 100.0) if p.current_budget else 0.0
            do_now.append(
                {
                    "proposal_id": p.id,
                    "priority": "HIGH",
                    "platform": p.platform.value.upper(),
                    "entity_name": p.entity_name,
                    "instruction": (
                        f"Open Ads Manager -> Set daily budget from {p.current_budget:,.0f} to "
                        f"{p.proposed_budget:,.0f} (+{pct:.1f}%)."
                    ),
                    "why": p.reason,
                    "confidence": p.confidence,
                }
            )
        elif p.action == ActionType.PROMOTE_WINNER:
            do_now.append(
                {
                    "proposal_id": p.id,
                    "priority": "HIGH",
                    "platform": p.platform.value.upper(),
                    "entity_name": p.entity_name,
                    "instruction": (
                        "Duplicate winning ad into your Scaling CBO campaign using 'Use Existing Post' "
                        "(keep exact Post ID so likes/comments stay intact). Leave Testing ad set untouched."
                    ),
                    "why": p.reason,
                    "confidence": p.confidence,
                }
            )
        elif p.action == ActionType.PAUSE:
            do_now.append(
                {
                    "proposal_id": p.id,
                    "priority": "URGENT",
                    "platform": p.platform.value.upper(),
                    "entity_name": p.entity_name,
                    "instruction": "Toggle OFF / PAUSE this campaign/ad set immediately to stop wasted spend.",
                    "why": p.reason,
                    "confidence": p.confidence,
                }
            )
        elif p.action == ActionType.SCALE_DOWN:
            do_now.append(
                {
                    "proposal_id": p.id,
                    "priority": "MEDIUM",
                    "platform": p.platform.value.upper(),
                    "entity_name": p.entity_name,
                    "instruction": f"Reduce daily budget from {p.current_budget:,.0f} to {p.proposed_budget:,.0f} to protect CPL.",
                    "why": p.reason,
                    "confidence": p.confidence,
                }
            )
        elif p.action == ActionType.ROTATE_CREATIVE:
            make_creatives.append(
                {
                    "proposal_id": p.id,
                    "platform": p.platform.value.upper(),
                    "entity_name": p.entity_name,
                    "instruction": (
                        "Creative is fatiguing — keep budget steady (or pause old ad) and upload 2–3 fresh "
                        "Reels/Shorts hooks from the 'What Creatives To Make' tab."
                    ),
                    "why": p.reason,
                }
            )
        elif p.action == ActionType.HOLD:
            do_not_touch.append(
                {
                    "proposal_id": p.id,
                    "platform": p.platform.value.upper(),
                    "entity_name": p.entity_name,
                    "cooldown_blocked": p.cooldown_blocked,
                    "instruction": (
                        "DO NOT CHANGE BUDGET TODAY — Cooldown active to protect algorithm learning."
                        if p.cooldown_blocked
                        else "Leave untouched today; continue gathering signal."
                    ),
                    "why": p.reason,
                }
            )

    creatives = [c.model_dump(mode="json") for c in store.list_creatives()[:6]]
    return {
        "do_now": do_now,
        "do_not_touch": do_not_touch,
        "make_creatives": make_creatives,
        "next_creative_briefs": creatives,
    }
