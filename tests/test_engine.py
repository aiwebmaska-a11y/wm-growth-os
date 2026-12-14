from datetime import datetime, timedelta, timezone

from growth_os.config import SafetyGuardrails
from growth_os.engine.scaler import evaluate_entity
from growth_os.engine.simulator import seed_demo_workspace
from growth_os.models import ActionType
from growth_os.store import GrowthStore


def test_demo_scenarios_cover_scale_cooldown_promote_fatigue_pause():
    store = GrowthStore(":memory:")
    seed_demo_workspace(store)
    guardrails = SafetyGuardrails()
    entities = store.list_entities()
    total_budget = sum(e.daily_budget for e in entities)
    now = datetime.now(timezone.utc)

    by_id = {}
    for e in entities:
        prop, fatigue = evaluate_entity(
            e,
            store.get_metrics(e.id, 30),
            guardrails,
            total_active_daily_budget=total_budget,
            now=now,
        )
        by_id[e.id] = (prop, fatigue)

    # 1. Meta Scale CBO -> smooth SCALE_UP (<= +20%)
    p_scale, _ = by_id["meta_cbo_leads_scale"]
    assert p_scale.action == ActionType.SCALE_UP
    assert 1.10 <= (p_scale.proposed_budget / p_scale.current_budget) <= 1.20

    # 2. Meta ABO Sandbox -> PROMOTE_WINNER (preserving Post ID)
    p_test, _ = by_id["meta_abo_hook_test"]
    assert p_test.action == ActionType.PROMOTE_WINNER

    # 3. Meta Fatigued Static -> ROTATE_CREATIVE
    p_fat, rep_fat = by_id["meta_fatigued_static"]
    assert rep_fat.status == "fatigued"
    assert p_fat.action == ActionType.ROTATE_CREATIVE

    # 4. Google Search -> HOLD due to 48h cooldown
    p_g, _ = by_id["google_search_intent"]
    assert p_g.action == ActionType.HOLD
    assert p_g.cooldown_blocked is True

    # 5. Google PMax Revenue -> SCALE_UP
    p_pmax, _ = by_id["google_pmax_revenue"]
    assert p_pmax.action == ActionType.SCALE_UP

    # 6. LinkedIn Traffic Bleeder -> PAUSE
    p_li, _ = by_id["linkedin_b2b_bleeder"]
    assert p_li.action == ActionType.PAUSE

    # 7. TikTok Awareness Hook -> SCALE_UP
    p_tt, _ = by_id["tiktok_awareness_hook"]
    assert p_tt.action == ActionType.SCALE_UP

    # Verify cooldown triggers if last_budget_change_at is set to 10h ago
    e_scale = store.get_entity("meta_cbo_leads_scale").model_copy(
        update={"last_budget_change_at": now - timedelta(hours=10)}
    )
    p_cd, _ = evaluate_entity(
        e_scale,
        store.get_metrics(e_scale.id, 30),
        guardrails,
        total_active_daily_budget=total_budget,
        now=now,
    )
    assert p_cd.action == ActionType.HOLD
    assert p_cd.cooldown_blocked is True
    store.close()
