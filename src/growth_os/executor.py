"""Human-in-the-loop approval ledger, autonomous guardrail executor & rollback."""

from __future__ import annotations

from datetime import datetime, timezone

from growth_os.adapters.base import AdPlatformAdapter
from growth_os.adapters.google import GoogleAdsAdapter
from growth_os.adapters.meta import MetaAdsAdapter
from growth_os.adapters.mock import SandboxAdapter
from growth_os.adapters.tiktok_linkedin import LinkedInAdsAdapter, TikTokAdsAdapter
from growth_os.config import GrowthOSConfig
from growth_os.engine.scaler import evaluate_entity
from growth_os.models import (
    ActionProposal,
    ActionType,
    AuditLogEntry,
    CampaignEntity,
    EntityStatus,
    Platform,
    ProposalStatus,
)
from growth_os.store import GrowthStore


def get_adapter(platform: Platform, config: GrowthOSConfig) -> AdPlatformAdapter:
    """Return live adapter if not dry_run and credentials exist, else SandboxAdapter."""
    if config.dry_run:
        return SandboxAdapter(platform)
    mapping: dict[Platform, AdPlatformAdapter] = {
        Platform.META: MetaAdsAdapter(config),
        Platform.GOOGLE: GoogleAdsAdapter(config),
        Platform.LINKEDIN: LinkedInAdsAdapter(config),
        Platform.TIKTOK: TikTokAdsAdapter(config),
    }
    adapter = mapping[platform]
    return adapter if adapter.is_configured() else SandboxAdapter(platform)


def run_evaluation_cycle(store: GrowthStore, config: GrowthOSConfig) -> list[ActionProposal]:
    """Evaluate all managed entities, generate proposals, and auto-execute if autonomous."""
    entities = store.list_entities()
    total_active_budget = sum(
        e.daily_budget for e in entities if e.status == EntityStatus.ACTIVE
    )
    store.clear_pending_proposals()

    mode_setting = store.get_setting("execution_mode", config.mode) or config.mode
    proposals: list[ActionProposal] = []

    for entity in entities:
        metrics = store.get_metrics(entity.id, limit_days=30)
        proposal, _ = evaluate_entity(
            entity,
            metrics,
            config.guardrails,
            total_active_daily_budget=total_active_budget,
        )
        store.save_proposal(proposal)
        proposals.append(proposal)

        if (
            mode_setting == "autonomous"
            and proposal.action in {ActionType.SCALE_UP, ActionType.SCALE_DOWN, ActionType.PAUSE}
            and not proposal.cooldown_blocked
        ):
            approve_and_execute(store, config, proposal.id, actor="autonomous_engine")

    store.append_audit(
        AuditLogEntry(
            actor="system",
            event_type="evaluation_cycle_completed",
            details={
                "entities_evaluated": len(entities),
                "actionable_proposals": sum(1 for p in proposals if p.action != ActionType.HOLD),
                "mode": mode_setting,
            },
        )
    )
    return proposals


def approve_and_execute(
    store: GrowthStore,
    config: GrowthOSConfig,
    proposal_id: str,
    actor: str = "human",
) -> ActionProposal:
    proposal = store.get_proposal(proposal_id)
    if not proposal:
        raise ValueError(f"Proposal {proposal_id} not found.")
    if proposal.status not in {ProposalStatus.PENDING, ProposalStatus.APPROVED}:
        raise ValueError(f"Proposal {proposal_id} is in status '{proposal.status.value}' and cannot execute.")

    entity = store.get_entity(proposal.entity_id)
    if not entity:
        raise ValueError(f"Entity {proposal.entity_id} not found.")

    # Capture exact pre-execution snapshot for 1-click rollback
    snapshot = {
        "daily_budget": entity.daily_budget,
        "status": entity.status.value,
        "last_budget_change_at": (
            entity.last_budget_change_at.isoformat() if entity.last_budget_change_at else None
        ),
    }

    adapter = get_adapter(entity.platform, config)
    now = datetime.now(timezone.utc)
    api_result: dict = {}

    try:
        if proposal.action in {ActionType.SCALE_UP, ActionType.SCALE_DOWN, ActionType.SHIFT_BUDGET}:
            api_result = adapter.update_budget(entity, proposal.proposed_budget)
            entity = entity.model_copy(
                update={
                    "daily_budget": proposal.proposed_budget,
                    "last_budget_change_at": now,
                }
            )
            store.upsert_entity(entity)

        elif proposal.action == ActionType.PAUSE:
            api_result = adapter.update_status(entity, EntityStatus.PAUSED)
            entity = entity.model_copy(update={"status": EntityStatus.PAUSED})
            store.upsert_entity(entity)

        elif proposal.action == ActionType.PROMOTE_WINNER:
            api_result = adapter.promote_winner(entity)

        elif proposal.action == ActionType.ROTATE_CREATIVE:
            api_result = {
                "mode": "creative_rotation_queued",
                "entity_id": entity.id,
                "note": "Creative fatigue flagged; select a ready variant from Creative Matrix to deploy.",
            }

        updated = proposal.model_copy(
            update={
                "status": ProposalStatus.EXECUTED,
                "executed_at": now,
                "rollback_snapshot": snapshot,
            }
        )
        store.save_proposal(updated)
        store.append_audit(
            AuditLogEntry(
                actor=actor,
                event_type="proposal_executed",
                entity_id=entity.id,
                proposal_id=proposal.id,
                details={
                    "action": proposal.action.value,
                    "before": snapshot,
                    "after_budget": entity.daily_budget,
                    "after_status": entity.status.value,
                    "adapter_result": api_result,
                },
            )
        )
        return updated

    except Exception as exc:
        failed = proposal.model_copy(
            update={
                "status": ProposalStatus.FAILED,
                "rollback_snapshot": snapshot,
            }
        )
        store.save_proposal(failed)
        store.append_audit(
            AuditLogEntry(
                actor=actor,
                event_type="proposal_failed",
                entity_id=entity.id,
                proposal_id=proposal.id,
                details={"error": str(exc)},
            )
        )
        raise


def reject_proposal(store: GrowthStore, proposal_id: str, actor: str = "human") -> ActionProposal:
    proposal = store.get_proposal(proposal_id)
    if not proposal:
        raise ValueError(f"Proposal {proposal_id} not found.")
    updated = proposal.model_copy(update={"status": ProposalStatus.REJECTED})
    store.save_proposal(updated)
    store.append_audit(
        AuditLogEntry(
            actor=actor,
            event_type="proposal_rejected",
            entity_id=proposal.entity_id,
            proposal_id=proposal.id,
            details={"action": proposal.action.value},
        )
    )
    return updated


def rollback_proposal(
    store: GrowthStore,
    config: GrowthOSConfig,
    proposal_id: str,
    actor: str = "human",
) -> ActionProposal:
    """Revert an executed proposal back to its exact pre-execution state."""
    proposal = store.get_proposal(proposal_id)
    if not proposal:
        raise ValueError(f"Proposal {proposal_id} not found.")
    if proposal.status != ProposalStatus.EXECUTED or not proposal.rollback_snapshot:
        raise ValueError(f"Proposal {proposal_id} cannot be rolled back (status={proposal.status.value}).")

    entity = store.get_entity(proposal.entity_id)
    if not entity:
        raise ValueError(f"Entity {proposal.entity_id} not found.")

    snap = proposal.rollback_snapshot
    adapter = get_adapter(entity.platform, config)
    prev_budget = float(snap["daily_budget"])
    prev_status = EntityStatus(snap["status"])
    prev_change_at = (
        datetime.fromisoformat(snap["last_budget_change_at"])
        if snap.get("last_budget_change_at")
        else None
    )

    if entity.daily_budget != prev_budget:
        adapter.update_budget(entity, prev_budget)
    if entity.status != prev_status:
        adapter.update_status(entity, prev_status)

    restored = entity.model_copy(
        update={
            "daily_budget": prev_budget,
            "status": prev_status,
            "last_budget_change_at": prev_change_at,
        }
    )
    store.upsert_entity(restored)

    updated = proposal.model_copy(update={"status": ProposalStatus.ROLLED_BACK})
    store.save_proposal(updated)
    store.append_audit(
        AuditLogEntry(
            actor=actor,
            event_type="proposal_rolled_back",
            entity_id=entity.id,
            proposal_id=proposal.id,
            details={"restored_snapshot": snap},
        )
    )
    return updated
