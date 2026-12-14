"""Abstract interface for ad-platform execution adapters."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from growth_os.models import CampaignEntity, EntityStatus, Platform


class AdPlatformAdapter(ABC):
    platform: Platform

    @abstractmethod
    def is_configured(self) -> bool:
        """Return True if live API credentials are present."""

    @abstractmethod
    def update_budget(self, entity: CampaignEntity, new_daily_budget: float) -> dict[str, Any]:
        """Update campaign/adset daily budget on the platform."""

    @abstractmethod
    def update_status(self, entity: CampaignEntity, new_status: EntityStatus) -> dict[str, Any]:
        """Pause or activate campaign/adset on the platform."""

    @abstractmethod
    def promote_winner(self, entity: CampaignEntity) -> dict[str, Any]:
        """Promote a winning testing ad into the Scaling campaign preserving Post ID."""
