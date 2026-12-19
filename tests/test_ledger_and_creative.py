from pathlib import Path

from growth_os.config import GrowthOSConfig
from growth_os.creative.pipeline import (
    generate_campaign_blueprint,
    import_content_intel_run,
    list_all_intel_runs,
)
from growth_os.engine.simulator import seed_demo_workspace
from growth_os.executor import (
    approve_and_execute,
    reject_proposal,
    rollback_proposal,
    run_evaluation_cycle,
)
from growth_os.models import ActionType, CampaignGoal, EntityStatus, Platform, ProposalStatus
from growth_os.store import GrowthStore


def test_approval_execute_and_rollback_lifecycle():
    store = GrowthStore(":memory:")
    cfg = GrowthOSConfig(mode="approval", dry_run=True)
    seed_demo_workspace(store)
    proposals = run_evaluation_cycle(store, cfg)

    scale_prop = next(p for p in proposals if p.entity_id == "meta_cbo_leads_scale")
    assert scale_prop.action == ActionType.SCALE_UP
    orig_budget = scale_prop.current_budget

    executed = approve_and_execute(store, cfg, scale_prop.id, actor="test_user")
    assert executed.status == ProposalStatus.EXECUTED
    assert store.get_entity("meta_cbo_leads_scale").daily_budget == executed.proposed_budget

    rolled = rollback_proposal(store, cfg, scale_prop.id, actor="test_user")
    assert rolled.status == ProposalStatus.ROLLED_BACK
    assert store.get_entity("meta_cbo_leads_scale").daily_budget == orig_budget

    pause_prop = next(p for p in proposals if p.entity_id == "linkedin_b2b_bleeder")
    rejected = reject_proposal(store, pause_prop.id, actor="test_user")
    assert rejected.status == ProposalStatus.REJECTED
    assert store.get_entity("linkedin_b2b_bleeder").status == EntityStatus.ACTIVE
    store.close()


def test_autonomous_mode_executes_within_guardrails():
    store = GrowthStore(":memory:")
    cfg = GrowthOSConfig(mode="autonomous", dry_run=True)
    seed_demo_workspace(store)
    run_evaluation_cycle(store, cfg)

    # Meta Scale CBO & LinkedIn Bleeder should have auto-executed
    assert store.get_entity("meta_cbo_leads_scale").daily_budget > 4000.0
    assert store.get_entity("linkedin_b2b_bleeder").status == EntityStatus.PAUSED
    # Google Search in cooldown should NOT have scaled
    assert store.get_entity("google_search_intent").daily_budget == 3000.0
    store.close()


def test_content_intel_creative_import_and_blueprint():
    runs_dir = Path("/Users/webmaska/Desktop/WM Automation/content-intel/runs")
    niche_dir = Path("/Users/webmaska/Desktop/WM Automation/niche-scrape-os/runs")
    all_runs = list_all_intel_runs([runs_dir, niche_dir])
    assert any("dental-clinics" in r for r in all_runs)
    assert any("personal-loans" in r for r in all_runs)

    store = GrowthStore(":memory:")
    variants = import_content_intel_run(
        store, [runs_dir, niche_dir], platform=Platform.META, goal=CampaignGoal.LEADS
    )
    assert len(variants) >= 4
    assert all(v.hook and v.angle and v.cta for v in variants)

    niche_variants = import_content_intel_run(
        store,
        [runs_dir, niche_dir],
        run_name="ai-automation-for-dental-clinics_20261214_120131",
        platform=Platform.GOOGLE,
        goal=CampaignGoal.LEADS,
    )
    assert len(niche_variants) >= 4

    bp = generate_campaign_blueprint(
        niche="AI Automation",
        platform=Platform.META,
        goal=CampaignGoal.LEADS,
        daily_budget=5000.0,
    )
    assert bp["recommended_split"]["testing_sandbox_30pct"] == 1500.0
    assert bp["recommended_split"]["scaling_winners_70pct"] == 3500.0
    store.close()
