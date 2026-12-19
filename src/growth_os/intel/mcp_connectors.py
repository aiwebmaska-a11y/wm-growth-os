"""Read-Only MCP Connector registry & JSON telemetry sync (google-ads-mcp + meta-ads-mcp)."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import re
import shutil
from typing import Any

from growth_os.config import GrowthOSConfig
from growth_os.models import (
    AuditLogEntry,
    CampaignEntity,
    CampaignGoal,
    CampaignRole,
    DailyMetric,
    EntityStatus,
    GoalTarget,
    Platform,
)
from growth_os.store import GrowthStore


def inspect_mcp_environment(workspace_root: Path, config: GrowthOSConfig) -> dict[str, Any]:
    """Check local cloned MCP/scraper/skill repos, runtimes, and credential status."""
    google_dir = workspace_root / "google-ads-mcp"
    meta_dir = workspace_root / "meta-ads-mcp"
    linkedin_dir = workspace_root / "linkedin-ads-mcp"
    paid_media_dir = workspace_root / "Paid-Media-MCP"
    scraper_dir = workspace_root / "facebook-ad-library-scraper"

    return {
        "connectors": {
            "google_ads_mcp": {
                "repo_present": google_dir.exists(),
                "path": str(google_dir),
                "mode": "read_only_gaql",
                "credentials_configured": bool(
                    config.google_ads_developer_token and config.google_ads_customer_id
                ),
            },
            "meta_ads_mcp": {
                "repo_present": meta_dir.exists(),
                "path": str(meta_dir),
                "dist_built": (meta_dir / "dist" / "index.js").exists(),
                "mode": "read_only_insights (35 read tools, write tools OFF)",
                "credentials_configured": bool(config.meta_access_token),
            },
            "linkedin_ads_mcp": {
                "repo_present": linkedin_dir.exists(),
                "path": str(linkedin_dir),
                "dist_built": (linkedin_dir / "dist" / "index.js").exists(),
                "mode": "linkedin_marketing_api (analytics, lead forms, audiences)",
                "credentials_configured": bool(config.linkedin_access_token),
            },
            "paid_media_mcp": {
                "repo_present": paid_media_dir.exists(),
                "path": str(paid_media_dir),
                "dist_built": (paid_media_dir / "dist" / "index.js").exists(),
                "mode": "read_only_normalized_cross_channel (Google + Meta + TikTok)",
                "credentials_configured": bool(
                    config.google_ads_developer_token or config.meta_access_token
                ),
            },
            "facebook_ad_library_scraper": {
                "repo_present": scraper_dir.exists(),
                "path": str(scraper_dir),
                "mode": "zero_api_key_local_server",
                "default_url": "http://127.0.0.1:8000",
            },
            "claude_ads_skills": {
                "repo_present": (workspace_root / "claude-ads").exists(),
                "path": str(workspace_root / "claude-ads"),
                "mode": "platform_audits_&_ad_ops_skills",
            },
            "marketingskills": {
                "repo_present": (workspace_root / "marketingskills").exists(),
                "path": str(workspace_root / "marketingskills"),
                "mode": "cro_copy_analytics_&_growth_skills",
            },
            "adkit_ads_skills": {
                "repo_present": (workspace_root / "adkit-ads-skills").exists(),
                "path": str(workspace_root / "adkit-ads-skills"),
                "mode": "meta_google_linkedin_strategy_skills",
            },
        },
        "runtimes": {
            "python3": shutil.which("python3") or "venv_only",
            "node": shutil.which("node") or "not_found",
            "pipx": shutil.which("pipx") or "not_found",
        },
    }


def build_readonly_mcp_config(workspace_root: Path) -> dict[str, Any]:
    """Return strict read-only mcpServers JSON for Antigravity / Cursor / Claude."""
    google_dir = str(workspace_root / "google-ads-mcp")
    meta_entry = str(workspace_root / "meta-ads-mcp" / "dist" / "index.js")
    paid_media_entry = str(workspace_root / "Paid-Media-MCP" / "dist" / "index.js")
    linkedin_entry = str(workspace_root / "linkedin-ads-mcp" / "dist" / "index.js")
    return {
        "mcpServers": {
            "google-ads-readonly": {
                "command": "python3",
                "args": ["-m", "ads_mcp.server"],
                "cwd": google_dir,
                "env": {
                    "GOOGLE_ADS_DEVELOPER_TOKEN": "${GOOGLE_ADS_DEVELOPER_TOKEN}",
                    "GOOGLE_APPLICATION_CREDENTIALS": "${GOOGLE_APPLICATION_CREDENTIALS}",
                    "GOOGLE_ADS_MCP_READ_ONLY": "true",
                },
            },
            "meta-ads-readonly": {
                "command": "node",
                "args": [meta_entry, "--access-token", "${META_ACCESS_TOKEN}"],
                # Write tools remain disabled unless --enable-write-tools is explicitly passed
            },
            "paid-media-readonly": {
                "command": "node",
                "args": [paid_media_entry],
                "env": {
                    "GOOGLE_ADS_DEVELOPER_TOKEN": "${GOOGLE_ADS_DEVELOPER_TOKEN}",
                    "META_ACCESS_TOKEN": "${META_ACCESS_TOKEN}",
                },
            },
            "linkedin-ads": {
                "command": "node",
                "args": [linkedin_entry],
                "env": {
                    "LINKEDIN_ACCESS_TOKEN": "${LINKEDIN_ACCESS_TOKEN}",
                    "LINKEDIN_AD_ACCOUNT_ID": "${LINKEDIN_AD_ACCOUNT_ID}",
                },
            },
        }
    }


def _slug_id(platform: Platform, name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:34]
    return f"{platform.value}_{slug}"


def ingest_google_ads_mcp_rows(
    store: GrowthStore,
    rows: list[dict[str, Any]],
    *,
    default_goal: CampaignGoal = CampaignGoal.LEADS,
    default_target_cpl: float = 62.0,
) -> dict[str, int]:
    """Ingest GAQL JSON rows returned by googleads/google-ads-mcp (`search` tool)."""
    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    entities_touched: set[str] = set()
    imported = 0

    for row in rows:
        camp = row.get("campaign") or {}
        metrics = row.get("metrics") or {}
        seg = row.get("segments") or {}
        budget_obj = row.get("campaign_budget") or {}

        cid = str(camp.get("id") or _slug_id(Platform.GOOGLE, str(camp.get("name") or "gads")))
        eid = f"google_{cid}" if not cid.startswith("google_") else cid
        cname = str(camp.get("name") or eid)
        day = str(seg.get("date") or today_str)[:10]

        spend = round(float(metrics.get("cost_micros") or 0) / 1_000_000.0, 2)
        daily_budget = round(float(budget_obj.get("amount_micros") or 0) / 1_000_000.0, 2) or max(1000.0, spend)

        if eid not in entities_touched:
            if not store.get_entity(eid):
                store.upsert_entity(
                    CampaignEntity(
                        id=eid,
                        platform=Platform.GOOGLE,
                        account_id="google_ads_mcp",
                        name=cname,
                        goal=default_goal,
                        role=CampaignRole.SCALING,
                        status=EntityStatus.ACTIVE,
                        daily_budget=daily_budget,
                        targets=GoalTarget(
                            target_cpa=default_target_cpl,
                            max_cpa=round(default_target_cpl * 1.7, 2),
                        ),
                    )
                )
            entities_touched.add(eid)

        impr = int(metrics.get("impressions") or 0)
        clicks = int(metrics.get("clicks") or 0)
        convs = int(round(float(metrics.get("conversions") or 0)))
        conv_val = float(metrics.get("conversions_value") or 0.0)
        video_views = int(metrics.get("video_views") or 0)

        store.upsert_daily_metric(
            DailyMetric(
                entity_id=eid,
                platform=Platform.GOOGLE,
                date=day,
                spend=spend,
                impressions=impr,
                reach=int(impr * 0.85),
                clicks=clicks,
                link_clicks=clicks,
                video_3s_views=video_views,
                leads=convs if default_goal == CampaignGoal.LEADS else 0,
                purchases=convs if default_goal == CampaignGoal.REVENUE else 0,
                revenue=conv_val,
            )
        )
        imported += 1

    store.append_audit(
        AuditLogEntry(
            actor="mcp_readonly",
            event_type="google_ads_mcp_synced",
            details={"entities": len(entities_touched), "rows": imported},
        )
    )
    return {"entities": len(entities_touched), "rows": imported}


def ingest_meta_ads_mcp_rows(
    store: GrowthStore,
    rows: list[dict[str, Any]],
    *,
    default_goal: CampaignGoal = CampaignGoal.LEADS,
    default_target_cpl: float = 52.0,
) -> dict[str, int]:
    """Ingest Insights JSON rows returned by hashcott/meta-ads-mcp (`get_insights`)."""
    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    entities_touched: set[str] = set()
    imported = 0

    def _extract_action(actions: list[dict] | None, types: set[str]) -> int:
        total = 0
        for a in actions or []:
            if str(a.get("action_type") or "") in types:
                total += int(round(float(a.get("value") or 0)))
        return total

    for row in rows:
        cid = str(row.get("adset_id") or row.get("campaign_id") or _slug_id(Platform.META, str(row.get("campaign_name") or "meta")))
        eid = f"meta_{cid}" if not cid.startswith("meta_") else cid
        cname = str(row.get("adset_name") or row.get("campaign_name") or eid)
        day = str(row.get("date_start") or today_str)[:10]
        spend = float(row.get("spend") or 0.0)
        budget = float(row.get("daily_budget") or 0.0) or max(1000.0, spend)

        if eid not in entities_touched:
            if not store.get_entity(eid):
                store.upsert_entity(
                    CampaignEntity(
                        id=eid,
                        platform=Platform.META,
                        account_id=str(row.get("account_id") or "meta_ads_mcp"),
                        name=cname,
                        goal=default_goal,
                        role=CampaignRole.SCALING,
                        status=EntityStatus.ACTIVE,
                        daily_budget=budget,
                        targets=GoalTarget(
                            target_cpa=default_target_cpl,
                            max_cpa=round(default_target_cpl * 1.7, 2),
                        ),
                    )
                )
            entities_touched.add(eid)

        actions = row.get("actions") or []
        action_values = row.get("action_values") or []
        leads = _extract_action(actions, {"lead", "onsite_conversion.lead_grouped", "offsite_conversion.fb_pixel_lead"})
        link_clicks = _extract_action(actions, {"link_click"}) or int(row.get("clicks") or 0)
        lpv = _extract_action(actions, {"landing_page_view"})
        v3s = _extract_action(actions, {"video_view"})
        purchases = _extract_action(actions, {"purchase", "offsite_conversion.fb_pixel_purchase"})
        rev = sum(
            float(v.get("value") or 0.0)
            for v in action_values
            if str(v.get("action_type") or "") in {"purchase", "offsite_conversion.fb_pixel_purchase"}
        )

        store.upsert_daily_metric(
            DailyMetric(
                entity_id=eid,
                platform=Platform.META,
                date=day,
                spend=spend,
                impressions=int(row.get("impressions") or 0),
                reach=int(row.get("reach") or 0),
                clicks=int(row.get("clicks") or 0),
                link_clicks=link_clicks,
                landing_page_views=lpv,
                video_3s_views=v3s,
                leads=leads,
                purchases=purchases,
                revenue=rev,
            )
        )
        imported += 1

    store.append_audit(
        AuditLogEntry(
            actor="mcp_readonly",
            event_type="meta_ads_mcp_synced",
            details={"entities": len(entities_touched), "rows": imported},
        )
    )
    return {"entities": len(entities_touched), "rows": imported}


def ingest_linkedin_ads_mcp_rows(
    store: GrowthStore,
    rows: list[dict[str, Any]],
    *,
    default_goal: CampaignGoal = CampaignGoal.LEADS,
    default_target_cpl: float = 180.0,
) -> dict[str, int]:
    """Ingest analytics JSON rows returned by danielpopamd/linkedin-ads-mcp."""
    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    entities_touched: set[str] = set()
    imported = 0

    for row in rows:
        cid = str(row.get("campaign_id") or row.get("id") or _slug_id(Platform.LINKEDIN, str(row.get("campaign_name") or row.get("name") or "li")))
        eid = f"linkedin_{cid}" if not cid.startswith("linkedin_") else cid
        cname = str(row.get("campaign_name") or row.get("name") or eid)
        day = str(row.get("date") or row.get("date_start") or today_str)[:10]
        spend = float(row.get("costInLocalCurrency") or row.get("spend") or 0.0)
        budget = float(row.get("daily_budget") or 0.0) or max(1500.0, spend)

        if eid not in entities_touched:
            if not store.get_entity(eid):
                store.upsert_entity(
                    CampaignEntity(
                        id=eid,
                        platform=Platform.LINKEDIN,
                        account_id=str(row.get("account_id") or "linkedin_ads_mcp"),
                        name=cname,
                        goal=default_goal,
                        role=CampaignRole.SCALING,
                        status=EntityStatus.ACTIVE,
                        daily_budget=budget,
                        targets=GoalTarget(
                            target_cpa=default_target_cpl,
                            max_cpa=round(default_target_cpl * 1.7, 2),
                        ),
                    )
                )
            entities_touched.add(eid)

        impr = int(row.get("impressions") or 0)
        clicks = int(row.get("clicks") or 0)
        leads = int(row.get("oneClickLeads") or row.get("leads") or row.get("externalWebsiteConversions") or 0)
        lpv = int(row.get("landingPageClicks") or row.get("landing_page_views") or clicks)
        v3s = int(row.get("videoStarts") or row.get("video_3s_views") or 0)

        store.upsert_daily_metric(
            DailyMetric(
                entity_id=eid,
                platform=Platform.LINKEDIN,
                date=day,
                spend=spend,
                impressions=impr,
                reach=int(impr * 0.75),
                clicks=clicks,
                link_clicks=clicks,
                landing_page_views=lpv,
                video_3s_views=v3s,
                leads=leads,
            )
        )
        imported += 1

    store.append_audit(
        AuditLogEntry(
            actor="mcp_readonly",
            event_type="linkedin_ads_mcp_synced",
            details={"entities": len(entities_touched), "rows": imported},
        )
    )
    return {"entities": len(entities_touched), "rows": imported}
