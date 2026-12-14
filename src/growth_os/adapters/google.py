"""Google Ads REST API adapter (Search, YouTube, PMax, Demand Gen)."""

from __future__ import annotations

from typing import Any

import requests

from growth_os.adapters.base import AdPlatformAdapter
from growth_os.config import GrowthOSConfig
from growth_os.models import CampaignEntity, EntityStatus, Platform


class GoogleAdsAdapter(AdPlatformAdapter):
    platform = Platform.GOOGLE

    def __init__(self, config: GrowthOSConfig) -> None:
        self.developer_token = config.google_ads_developer_token
        self.customer_id = config.google_ads_customer_id
        self.refresh_token = config.google_ads_refresh_token
        self.client_id = config.google_ads_client_id
        self.client_secret = config.google_ads_client_secret

    def is_configured(self) -> bool:
        return bool(self.developer_token and self.customer_id and self.refresh_token)

    def _get_access_token(self) -> str:
        resp = requests.post(
            "https://oauth2.googleapis.com/token",
            data={
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "refresh_token": self.refresh_token,
                "grant_type": "refresh_token",
            },
            timeout=10,
        )
        resp.raise_for_status()
        return resp.json()["access_token"]

    def update_budget(self, entity: CampaignEntity, new_daily_budget: float) -> dict[str, Any]:
        token = self._get_access_token()
        budget_resource = entity.metadata.get("budget_resource_name") or f"customers/{self.customer_id}/campaignBudgets/{entity.id}"
        amount_micros = str(int(round(new_daily_budget * 1_000_000)))
        resp = requests.post(
            f"https://googleads.googleapis.com/v18/customers/{self.customer_id}/campaignBudgets:mutate",
            headers={
                "Authorization": f"Bearer {token}",
                "developer-token": self.developer_token,
            },
            json={
                "operations": [
                    {
                        "updateMask": "amountMicros",
                        "update": {"resourceName": budget_resource, "amountMicros": amount_micros},
                    }
                ]
            },
            timeout=10,
        )
        resp.raise_for_status()
        return {"mode": "live", "platform": "google", "response": resp.json()}

    def update_status(self, entity: CampaignEntity, new_status: EntityStatus) -> dict[str, Any]:
        token = self._get_access_token()
        g_status = "ENABLED" if new_status == EntityStatus.ACTIVE else "PAUSED"
        resource = f"customers/{self.customer_id}/campaigns/{entity.id}"
        resp = requests.post(
            f"https://googleads.googleapis.com/v18/customers/{self.customer_id}/campaigns:mutate",
            headers={
                "Authorization": f"Bearer {token}",
                "developer-token": self.developer_token,
            },
            json={
                "operations": [
                    {
                        "updateMask": "status",
                        "update": {"resourceName": resource, "status": g_status},
                    }
                ]
            },
            timeout=10,
        )
        resp.raise_for_status()
        return {"mode": "live", "platform": "google", "response": resp.json()}

    def promote_winner(self, entity: CampaignEntity) -> dict[str, Any]:
        return {
            "mode": "live_blueprint",
            "platform": "google",
            "action": "promote_asset_group_to_pmax_or_demand_gen",
            "entity_id": entity.id,
        }
