"""LinkedIn Marketing API and TikTok Business API adapters."""

from __future__ import annotations

from typing import Any

import requests

from growth_os.adapters.base import AdPlatformAdapter
from growth_os.config import GrowthOSConfig
from growth_os.models import CampaignEntity, EntityStatus, Platform


class LinkedInAdsAdapter(AdPlatformAdapter):
    platform = Platform.LINKEDIN

    def __init__(self, config: GrowthOSConfig) -> None:
        self.token = config.linkedin_access_token
        self.account_id = config.linkedin_ad_account_id

    def is_configured(self) -> bool:
        return bool(self.token and self.account_id)

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.token}",
            "LinkedIn-Version": "202405",
            "X-Restli-Method": "PARTIAL_UPDATE",
            "Content-Type": "application/json",
        }

    def update_budget(self, entity: CampaignEntity, new_daily_budget: float) -> dict[str, Any]:
        url = f"https://api.linkedin.com/rest/adAccounts/{self.account_id}/adCampaigns/{entity.id}"
        resp = requests.post(
            url,
            headers=self._headers(),
            json={"patch": {"$set": {"dailyBudget": {"amount": f"{new_daily_budget:.2f}", "currencyCode": entity.currency}}}},
            timeout=10,
        )
        resp.raise_for_status()
        return {"mode": "live", "platform": "linkedin", "status_code": resp.status_code}

    def update_status(self, entity: CampaignEntity, new_status: EntityStatus) -> dict[str, Any]:
        url = f"https://api.linkedin.com/rest/adAccounts/{self.account_id}/adCampaigns/{entity.id}"
        li_status = "ACTIVE" if new_status == EntityStatus.ACTIVE else "PAUSED"
        resp = requests.post(
            url,
            headers=self._headers(),
            json={"patch": {"$set": {"status": li_status}}},
            timeout=10,
        )
        resp.raise_for_status()
        return {"mode": "live", "platform": "linkedin", "status_code": resp.status_code}

    def promote_winner(self, entity: CampaignEntity) -> dict[str, Any]:
        return {"mode": "live_blueprint", "platform": "linkedin", "entity_id": entity.id}


class TikTokAdsAdapter(AdPlatformAdapter):
    platform = Platform.TIKTOK

    def __init__(self, config: GrowthOSConfig) -> None:
        self.token = config.tiktok_access_token
        self.advertiser_id = config.tiktok_advertiser_id

    def is_configured(self) -> bool:
        return bool(self.token and self.advertiser_id)

    def update_budget(self, entity: CampaignEntity, new_daily_budget: float) -> dict[str, Any]:
        resp = requests.post(
            "https://business-api.tiktok.com/open_api/v1.3/campaign/update/",
            headers={"Access-Token": self.token, "Content-Type": "application/json"},
            json={
                "advertiser_id": self.advertiser_id,
                "campaign_id": entity.id,
                "budget": new_daily_budget,
            },
            timeout=10,
        )
        resp.raise_for_status()
        return {"mode": "live", "platform": "tiktok", "response": resp.json()}

    def update_status(self, entity: CampaignEntity, new_status: EntityStatus) -> dict[str, Any]:
        opt_status = "ENABLE" if new_status == EntityStatus.ACTIVE else "DISABLE"
        resp = requests.post(
            "https://business-api.tiktok.com/open_api/v1.3/campaign/status/update/",
            headers={"Access-Token": self.token, "Content-Type": "application/json"},
            json={
                "advertiser_id": self.advertiser_id,
                "campaign_ids": [entity.id],
                "opt_status": opt_status,
            },
            timeout=10,
        )
        resp.raise_for_status()
        return {"mode": "live", "platform": "tiktok", "response": resp.json()}

    def promote_winner(self, entity: CampaignEntity) -> dict[str, Any]:
        return {
            "mode": "live_blueprint",
            "platform": "tiktok",
            "spark_ad_post_id": entity.post_id,
            "entity_id": entity.id,
        }
