"""Meta Marketing API v21.0 adapter (CBO/ABO budgets, pause, Post ID winner promotion)."""

from __future__ import annotations

from typing import Any

import requests

from growth_os.adapters.base import AdPlatformAdapter
from growth_os.config import GrowthOSConfig
from growth_os.models import CampaignEntity, EntityStatus, Platform


class MetaAdsAdapter(AdPlatformAdapter):
    platform = Platform.META
    base_url = "https://graph.facebook.com/v21.0"

    def __init__(self, config: GrowthOSConfig) -> None:
        self.token = config.meta_access_token
        self.account_id = config.meta_ad_account_id

    def is_configured(self) -> bool:
        return bool(self.token and self.account_id)

    def update_budget(self, entity: CampaignEntity, new_daily_budget: float) -> dict[str, Any]:
        # Meta expects daily_budget in minor currency units (paise/cents)
        minor_units = int(round(new_daily_budget * 100))
        resp = requests.post(
            f"{self.base_url}/{entity.id}",
            data={"daily_budget": minor_units, "access_token": self.token},
            timeout=10,
        )
        resp.raise_for_status()
        return {"mode": "live", "platform": "meta", "response": resp.json()}

    def update_status(self, entity: CampaignEntity, new_status: EntityStatus) -> dict[str, Any]:
        meta_status = "ACTIVE" if new_status == EntityStatus.ACTIVE else "PAUSED"
        resp = requests.post(
            f"{self.base_url}/{entity.id}",
            data={"status": meta_status, "access_token": self.token},
            timeout=10,
        )
        resp.raise_for_status()
        return {"mode": "live", "platform": "meta", "response": resp.json()}

    def promote_winner(self, entity: CampaignEntity) -> dict[str, Any]:
        # Blueprint for Post ID preservation into Advantage+ / Scaling CBO
        return {
            "mode": "live_blueprint",
            "platform": "meta",
            "endpoint": f"{self.base_url}/{self.account_id}/ads",
            "payload": {
                "name": f"{entity.name} [SCALING WINNER]",
                "adset_id": entity.parent_campaign_id or "<TARGET_SCALING_ADSET_ID>",
                "creative": {"object_story_id": entity.post_id},
                "status": "ACTIVE",
            },
        }
