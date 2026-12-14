"""Stateful sandbox adapter for dry-run evaluation, simulation, and testing."""

from __future__ import annotations

from typing import Any

from growth_os.adapters.base import AdPlatformAdapter
from growth_os.models import CampaignEntity, EntityStatus, Platform


class SandboxAdapter(AdPlatformAdapter):
    """Simulates platform mutations without calling live ad APIs."""

    def __init__(self, platform: Platform) -> None:
        self.platform = platform

    def is_configured(self) -> bool:
        return True

    def update_budget(self, entity: CampaignEntity, new_daily_budget: float) -> dict[str, Any]:
        return {
            "mode": "sandbox",
            "platform": self.platform.value,
            "entity_id": entity.id,
            "previous_budget": entity.daily_budget,
            "new_daily_budget": new_daily_budget,
        }

    def update_status(self, entity: CampaignEntity, new_status: EntityStatus) -> dict[str, Any]:
        return {
            "mode": "sandbox",
            "platform": self.platform.value,
            "entity_id": entity.id,
            "previous_status": entity.status.value,
            "new_status": new_status.value,
        }

    def promote_winner(self, entity: CampaignEntity) -> dict[str, Any]:
        return {
            "mode": "sandbox",
            "platform": self.platform.value,
            "source_entity_id": entity.id,
            "preserved_post_id": entity.post_id,
            "action": "duplicated_into_scaling_cbo_preserving_social_proof",
        }
