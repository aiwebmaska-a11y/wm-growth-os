"""Server-side conversion forwarders: Meta CAPI, GA4/Google, LinkedIn CAPI, TikTok Events API."""

from __future__ import annotations

import time
from typing import Any

import requests

from growth_os.attribution.hashing import hash_user_data, normalize_email, normalize_phone, sha256_hex
from growth_os.config import GrowthOSConfig
from growth_os.models import ConversionEvent


def build_meta_capi_payload(event: ConversionEvent, test_event_code: str = "") -> dict[str, Any]:
    user_data: dict[str, Any] = hash_user_data(
        email=event.email,
        phone=event.phone,
        first_name=event.first_name,
        last_name=event.last_name,
        city=event.city,
        state=event.state,
        zip_code=event.zip_code,
        country=event.country,
    )
    if event.client_ip:
        user_data["client_ip_address"] = event.client_ip
    if event.user_agent:
        user_data["client_user_agent"] = event.user_agent
    if event.fbp:
        user_data["fbp"] = event.fbp
    if event.fbc:
        user_data["fbc"] = event.fbc
    if event.meta_lead_id:
        user_data["lead_id"] = int(event.meta_lead_id) if str(event.meta_lead_id).isdigit() else event.meta_lead_id

    is_crm = event.action_source == "system_generated" or bool(event.meta_lead_id)
    custom_data: dict[str, Any] = {
        "currency": event.currency,
        "value": event.vbb_value,
        "lead_score": event.lead_score,
        "utm_campaign": event.utm_campaign,
        "utm_content": event.utm_content,
    }
    if is_crm:
        custom_data["event_source"] = "crm"
        custom_data["lead_event_source"] = "WM Growth OS CRM"
        if event.crm_stage:
            custom_data["crm_stage"] = event.crm_stage

    payload: dict[str, Any] = {
        "data": [
            {
                "event_name": event.event_name,
                "event_time": int(event.event_time.timestamp()),
                "event_id": event.event_id,
                "action_source": "system_generated" if is_crm else "website",
                "user_data": user_data,
                "custom_data": custom_data,
            }
        ]
    }
    if test_event_code:
        payload["test_event_code"] = test_event_code
    return payload


def build_ga4_mp_payload(event: ConversionEvent) -> dict[str, Any]:
    """GA4 Measurement Protocol payload (feeds Google Ads Enhanced Conversions)."""
    user_data: dict[str, Any] = {}
    em = normalize_email(event.email)
    ph = normalize_phone(event.phone)
    if em:
        user_data["sha256_email_address"] = [sha256_hex(em)]
    if ph:
        user_data["sha256_phone_number"] = [sha256_hex(f"+{ph}")]

    client_id = event.fbp or event.gclid or f"growthos.{int(time.time())}"
    params: dict[str, Any] = {
        "currency": event.currency,
        "value": event.vbb_value,
        "transaction_id": event.event_id,
        "lead_score": event.lead_score,
    }
    if event.gclid:
        params["gclid"] = event.gclid
    if event.utm_campaign:
        params["campaign"] = event.utm_campaign

    return {
        "client_id": client_id,
        "user_data": user_data,
        "events": [
            {
                "name": event.event_name.lower(),
                "params": params,
            }
        ],
    }


def build_linkedin_capi_payload(event: ConversionEvent, conversion_rule_urn: str) -> dict[str, Any]:
    user_ids = []
    em = normalize_email(event.email)
    if em:
        user_ids.append({"idType": "SHA256_EMAIL", "idValue": sha256_hex(em)})
    if event.li_fat_id:
        user_ids.append({"idType": "LINKEDIN_FIRST_PARTY_ADS_TRACKING_UUID", "idValue": event.li_fat_id})

    return {
        "conversion": conversion_rule_urn or "urn:lla:llaPartnerConversion:placeholder",
        "conversionHappenedAt": int(event.event_time.timestamp() * 1000),
        "conversionValue": {
            "currencyCode": event.currency,
            "amount": str(event.vbb_value),
        },
        "eventId": event.event_id,
        "user": {"userIds": user_ids},
    }


def build_tiktok_events_payload(event: ConversionEvent, pixel_code: str) -> dict[str, Any]:
    user: dict[str, Any] = {}
    em = normalize_email(event.email)
    ph = normalize_phone(event.phone)
    if em:
        user["email"] = sha256_hex(em)
    if ph:
        user["phone"] = sha256_hex(f"+{ph}")
    if event.ttclid:
        user["ttclid"] = event.ttclid
    if event.client_ip:
        user["ip"] = event.client_ip
    if event.user_agent:
        user["user_agent"] = event.user_agent

    return {
        "event_source": "web",
        "event_source_id": pixel_code or "placeholder_pixel",
        "data": [
            {
                "event": event.event_name,
                "event_time": int(event.event_time.timestamp()),
                "event_id": event.event_id,
                "user": user,
                "properties": {
                    "currency": event.currency,
                    "value": event.vbb_value,
                    "content_id": event.campaign_id or "",
                },
            }
        ],
    }


def dispatch_capi_events(event: ConversionEvent, config: GrowthOSConfig) -> dict[str, Any]:
    """Build and optionally send server-side events to configured ad platforms."""
    results: dict[str, Any] = {}

    meta_payload = build_meta_capi_payload(event, config.meta_test_event_code)
    ga4_payload = build_ga4_mp_payload(event)
    li_payload = build_linkedin_capi_payload(event, config.linkedin_conversion_rule_urn)
    tt_payload = build_tiktok_events_payload(event, config.tiktok_pixel_code)

    # Meta CAPI
    if not config.dry_run and config.meta_access_token and config.meta_pixel_id:
        url = f"https://graph.facebook.com/v21.0/{config.meta_pixel_id}/events"
        try:
            resp = requests.post(
                url,
                params={"access_token": config.meta_access_token},
                json=meta_payload,
                timeout=8,
            )
            results["meta"] = {"mode": "live", "status_code": resp.status_code, "body": resp.json()}
        except Exception as exc:
            results["meta"] = {"mode": "live", "error": str(exc)}
    else:
        results["meta"] = {"mode": "dry_run", "payload": meta_payload}

    # GA4 Measurement Protocol
    if not config.dry_run and config.ga4_measurement_id and config.ga4_api_secret:
        url = "https://www.google-analytics.com/mp/collect"
        try:
            resp = requests.post(
                url,
                params={
                    "measurement_id": config.ga4_measurement_id,
                    "api_secret": config.ga4_api_secret,
                },
                json=ga4_payload,
                timeout=8,
            )
            results["google_ga4"] = {"mode": "live", "status_code": resp.status_code}
        except Exception as exc:
            results["google_ga4"] = {"mode": "live", "error": str(exc)}
    else:
        results["google_ga4"] = {"mode": "dry_run", "payload": ga4_payload}

    # LinkedIn CAPI
    if not config.dry_run and config.linkedin_access_token and config.linkedin_conversion_rule_urn:
        try:
            resp = requests.post(
                "https://api.linkedin.com/rest/conversionEvents",
                headers={
                    "Authorization": f"Bearer {config.linkedin_access_token}",
                    "LinkedIn-Version": "202405",
                    "Content-Type": "application/json",
                },
                json=li_payload,
                timeout=8,
            )
            results["linkedin"] = {"mode": "live", "status_code": resp.status_code}
        except Exception as exc:
            results["linkedin"] = {"mode": "live", "error": str(exc)}
    else:
        results["linkedin"] = {"mode": "dry_run", "payload": li_payload}

    # TikTok Events API
    if not config.dry_run and config.tiktok_access_token and config.tiktok_pixel_code:
        try:
            resp = requests.post(
                "https://business-api.tiktok.com/open_api/v1.3/event/track/",
                headers={
                    "Access-Token": config.tiktok_access_token,
                    "Content-Type": "application/json",
                },
                json=tt_payload,
                timeout=8,
            )
            results["tiktok"] = {"mode": "live", "status_code": resp.status_code}
        except Exception as exc:
            results["tiktok"] = {"mode": "live", "error": str(exc)}
    else:
        results["tiktok"] = {"mode": "dry_run", "payload": tt_payload}

    return results
