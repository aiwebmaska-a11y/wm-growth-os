"""Best-practice KPI benchmarks and goal-specific health evaluation."""

from __future__ import annotations

from growth_os.models import CampaignGoal, GoalTarget


DEFAULT_TARGETS: dict[CampaignGoal, GoalTarget] = {
    CampaignGoal.AWARENESS: GoalTarget(
        target_cpm=120.0,
        max_cpm=220.0,
        min_hook_rate=0.25,
        max_frequency=2.5,
    ),
    CampaignGoal.ENGAGEMENT: GoalTarget(
        target_cpe=8.0,
        target_ctr=0.015,
        min_ctr=0.007,
        min_hook_rate=0.28,
        max_frequency=3.0,
    ),
    CampaignGoal.TRAFFIC: GoalTarget(
        target_ctr=0.018,
        min_ctr=0.008,
        target_cpc=18.0,
        max_cpc=35.0,
        min_lpv_rate=0.65,
        max_frequency=3.2,
    ),
    CampaignGoal.LEADS: GoalTarget(
        target_cpa=350.0,
        max_cpa=600.0,
        target_ctr=0.014,
        min_ctr=0.006,
        min_lpv_rate=0.60,
        min_hook_rate=0.22,
        max_frequency=3.4,
    ),
    CampaignGoal.REVENUE: GoalTarget(
        target_roas=3.0,
        min_roas=1.8,
        target_cpa=1200.0,
        max_cpa=2000.0,
        target_ctr=0.015,
        min_ctr=0.007,
        min_lpv_rate=0.65,
        max_frequency=3.5,
    ),
}


def resolve_targets(goal: CampaignGoal, custom: GoalTarget) -> GoalTarget:
    """Fill missing target fields from goal defaults without overwriting user overrides."""
    base = DEFAULT_TARGETS[goal].model_dump()
    override = custom.model_dump(exclude_none=True)
    merged = {**base, **override}
    return GoalTarget(**merged)
