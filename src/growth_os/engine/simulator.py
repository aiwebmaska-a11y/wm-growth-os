"""Realistic multi-platform demo dataset & scaling scenario seeder."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from growth_os.models import (
    CampaignEntity,
    CampaignGoal,
    CampaignRole,
    DailyMetric,
    EntityStatus,
    GoalTarget,
    Platform,
)
from growth_os.store import GrowthStore


def seed_demo_workspace(store: GrowthStore) -> dict[str, int]:
    """Populate realistic 10-day cross-platform telemetry demonstrating all 5 goals & rule paths."""
    now = datetime.now(timezone.utc)
    entities = [
        CampaignEntity(
            id="meta_cbo_leads_scale",
            platform=Platform.META,
            account_id="act_wm_meta_01",
            name="Meta | Advantage+ CBO | AI Automation Leads (Scale)",
            goal=CampaignGoal.LEADS,
            role=CampaignRole.SCALING,
            status=EntityStatus.ACTIVE,
            daily_budget=4000.0,
            bid_strategy="lowest_cost",
            post_id="17984512004912",
            weekly_conversion_events=64,
            last_budget_change_at=now - timedelta(hours=72),
            targets=GoalTarget(target_cpa=350.0, max_cpa=580.0, min_ctr=0.008),
        ),
        CampaignEntity(
            id="meta_abo_hook_test",
            platform=Platform.META,
            account_id="act_wm_meta_01",
            name="Meta | ABO Creative Sandbox | WhatsApp Bot Hook B",
            goal=CampaignGoal.LEADS,
            role=CampaignRole.TESTING,
            status=EntityStatus.ACTIVE,
            daily_budget=1500.0,
            bid_strategy="lowest_cost",
            post_id="17984512008877",
            weekly_conversion_events=34,
            last_budget_change_at=now - timedelta(hours=96),
            targets=GoalTarget(target_cpa=350.0, max_cpa=580.0, min_ctr=0.008),
        ),
        CampaignEntity(
            id="meta_fatigued_static",
            platform=Platform.META,
            account_id="act_wm_meta_01",
            name="Meta | Retargeting | Old Static Offer v1 (Fatiguing)",
            goal=CampaignGoal.LEADS,
            role=CampaignRole.RETARGETING,
            status=EntityStatus.ACTIVE,
            daily_budget=1200.0,
            last_budget_change_at=now - timedelta(hours=80),
            targets=GoalTarget(target_cpa=320.0, max_cpa=500.0, max_frequency=2.8),
        ),
        CampaignEntity(
            id="google_search_intent",
            platform=Platform.GOOGLE,
            account_id="gads_wm_01",
            name="Google | Exact Search | AI Workflow Agency India",
            goal=CampaignGoal.LEADS,
            role=CampaignRole.SCALING,
            status=EntityStatus.ACTIVE,
            daily_budget=3000.0,
            bid_strategy="target_cpa",
            weekly_conversion_events=55,
            last_budget_change_at=now - timedelta(hours=18),  # In cooldown!
            targets=GoalTarget(target_cpa=400.0, max_cpa=650.0, min_ctr=0.02),
        ),
        CampaignEntity(
            id="google_pmax_revenue",
            platform=Platform.GOOGLE,
            account_id="gads_wm_01",
            name="Google | PMax | Automation Audit Package (ROAS)",
            goal=CampaignGoal.REVENUE,
            role=CampaignRole.SCALING,
            status=EntityStatus.ACTIVE,
            daily_budget=3500.0,
            bid_strategy="max_conversion_value",
            weekly_conversion_events=28,
            last_budget_change_at=now - timedelta(hours=70),
            targets=GoalTarget(target_roas=3.2, min_roas=1.8, target_cpa=1500.0),
        ),
        CampaignEntity(
            id="linkedin_b2b_bleeder",
            platform=Platform.LINKEDIN,
            account_id="li_wm_01",
            name="LinkedIn | Single Image | Generic SaaS Pitch (Bleeder)",
            goal=CampaignGoal.TRAFFIC,
            role=CampaignRole.TESTING,
            status=EntityStatus.ACTIVE,
            daily_budget=1800.0,
            last_budget_change_at=now - timedelta(hours=100),
            targets=GoalTarget(target_ctr=0.012, min_ctr=0.007, max_cpc=45.0, min_lpv_rate=0.65),
        ),
        CampaignEntity(
            id="tiktok_awareness_hook",
            platform=Platform.TIKTOK,
            account_id="tt_wm_01",
            name="TikTok | TopView/Spark | 3-Sec Founder Mistake Hook",
            goal=CampaignGoal.AWARENESS,
            role=CampaignRole.SEEDING,
            status=EntityStatus.ACTIVE,
            daily_budget=1000.0,
            last_budget_change_at=now - timedelta(hours=60),
            targets=GoalTarget(target_cpm=110.0, max_cpm=200.0, min_hook_rate=0.25),
        ),
    ]

    for e in entities:
        store.upsert_entity(e)

    metric_count = 0
    for day_offset in range(9, -1, -1):
        day = (now - timedelta(days=day_offset)).strftime("%Y-%m-%d")
        idx = 9 - day_offset  # 0 (oldest) .. 9 (newest)

        # 1. Meta Scale CBO: strong CPL ~250 vs 350 target -> SCALE_UP
        store.upsert_daily_metric(
            DailyMetric(
                entity_id="meta_cbo_leads_scale",
                platform=Platform.META,
                date=day,
                spend=3900.0,
                impressions=28000,
                reach=21000,
                clicks=620,
                link_clicks=490,
                landing_page_views=410,
                video_3s_views=9800,
                thruplays=3100,
                likes=140,
                comments=24,
                shares=18,
                leads=15 + (1 if idx % 2 == 0 else 0),
                qualified_leads=8,
                purchases=2,
                revenue=18000.0,
            )
        )
        metric_count += 1

        # 2. Meta Sandbox Test: beating target -> PROMOTE_WINNER
        store.upsert_daily_metric(
            DailyMetric(
                entity_id="meta_abo_hook_test",
                platform=Platform.META,
                date=day,
                spend=1450.0,
                impressions=12500,
                reach=10200,
                clicks=310,
                link_clicks=250,
                landing_page_views=215,
                video_3s_views=4600,
                thruplays=1500,
                likes=95,
                comments=16,
                shares=14,
                leads=6,
                qualified_leads=4,
            )
        )
        metric_count += 1

        # 3. Meta Fatiguing Retargeting: frequency climbs 1.8 -> 3.6, CTR & Hook drop, CPM climbs -> ROTATE_CREATIVE
        freq_mult = 1.0 + idx * 0.14
        impr = int(7200)
        reach = int(impr / (1.7 * freq_mult))
        ctr_decay = max(0.006, 0.022 - idx * 0.0017)
        lc = int(impr * ctr_decay)
        store.upsert_daily_metric(
            DailyMetric(
                entity_id="meta_fatigued_static",
                platform=Platform.META,
                date=day,
                spend=1180.0 + idx * 35.0,
                impressions=impr,
                reach=reach,
                clicks=lc + 15,
                link_clicks=lc,
                landing_page_views=int(lc * 0.72),
                video_3s_views=int(impr * max(0.14, 0.34 - idx * 0.02)),
                leads=4 if idx < 5 else 2,
                qualified_leads=2 if idx < 5 else 1,
            )
        )
        metric_count += 1

        # 4. Google Search Intent: winner, but in 18h cooldown -> HOLD (cooldown_blocked)
        store.upsert_daily_metric(
            DailyMetric(
                entity_id="google_search_intent",
                platform=Platform.GOOGLE,
                date=day,
                spend=2950.0,
                impressions=6400,
                reach=5900,
                clicks=290,
                link_clicks=280,
                landing_page_views=245,
                leads=10,
                qualified_leads=6,
            )
        )
        metric_count += 1

        # 5. Google PMax Revenue: strong 4.3x ROAS -> SCALE_UP
        store.upsert_daily_metric(
            DailyMetric(
                entity_id="google_pmax_revenue",
                platform=Platform.GOOGLE,
                date=day,
                spend=3400.0,
                impressions=31000,
                reach=24000,
                clicks=520,
                link_clicks=470,
                landing_page_views=395,
                leads=8,
                qualified_leads=5,
                purchases=3,
                revenue=14800.0,
            )
        )
        metric_count += 1

        # 6. LinkedIn Traffic Bleeder: low CTR, poor LPV -> PAUSE
        store.upsert_daily_metric(
            DailyMetric(
                entity_id="linkedin_b2b_bleeder",
                platform=Platform.LINKEDIN,
                date=day,
                spend=1750.0,
                impressions=9500,
                reach=7400,
                clicks=42,
                link_clicks=36,
                landing_page_views=14,
                leads=0,
            )
        )
        metric_count += 1

        # 7. TikTok Awareness Hook: ultra-efficient CPM ~82 & 34% Hook Rate -> SCALE_UP
        store.upsert_daily_metric(
            DailyMetric(
                entity_id="tiktok_awareness_hook",
                platform=Platform.TIKTOK,
                date=day,
                spend=980.0,
                impressions=12000,
                reach=10500,
                clicks=220,
                link_clicks=180,
                landing_page_views=130,
                video_3s_views=4100,
                thruplays=1600,
                likes=240,
                comments=28,
                shares=41,
                saves=62,
            )
        )
        metric_count += 1

    return {"entities": len(entities), "daily_metric_rows": metric_count}
