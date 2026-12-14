"""Competitor Ad Library analyzer & bridge for omkarcloud/facebook-ad-library-scraper."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional
import uuid

import requests

from growth_os.director.compliance import lint_ad_creative
from growth_os.models import AuditLogEntry, CampaignGoal, CreativeVariant, Platform
from growth_os.store import GrowthStore


def _days_since(start_date: Optional[str]) -> int:
    if not start_date:
        return 0
    try:
        dt = datetime.fromisoformat(start_date[:10]).replace(tzinfo=timezone.utc)
        return max(0, (datetime.now(timezone.utc) - dt).days)
    except ValueError:
        return 0


def _score_winner_signal(
    *,
    days_running: int,
    is_active: bool,
    fmt: str,
    platforms: list[str],
    compliance_passed: bool,
) -> float:
    """Longevity in Meta Ad Library is the strongest free proxy for profitable ad spend."""
    score = 20.0 if is_active else 5.0
    score += min(45.0, days_running * 1.5)         # 30+ days active -> +45 pts
    if fmt.lower() in {"video", "dco", "carousel"}:
        score += 15.0
    if any(p.lower() == "instagram" for p in platforms):
        score += 10.0
    if compliance_passed:
        score += 10.0
    return round(min(100.0, score), 1)


def parse_and_score_ad_library_items(
    store: GrowthStore,
    raw_items: list[dict[str, Any]],
    *,
    niche: str = "Personal Loans",
) -> list[dict[str, Any]]:
    """Normalize facebook-ad-library-scraper JSON ads, lint compliance & rank winners."""
    saved: list[dict[str, Any]] = []
    for item in raw_items:
        ad_id = str(item.get("id") or uuid.uuid4().hex[:12])
        adv = item.get("advertiser") or {}
        advertiser_name = str(adv.get("name") or item.get("page_name") or "Unknown Advertiser")
        start_date = item.get("start_date")
        days = _days_since(start_date)
        is_active = bool(item.get("is_active", True))
        fmt = str(item.get("format") or "video")
        platforms = [str(p) for p in (item.get("platforms") or ["instagram", "facebook"])]
        hook = str(item.get("title") or "").strip()
        body = str(item.get("body") or "").strip()
        if not hook and body:
            hook = body.split(".")[0][:110]
        cta_obj = item.get("cta") or {}
        cta_text = str(cta_obj.get("text") if isinstance(cta_obj, dict) else (cta_obj or "Learn More"))
        landing_url = str(item.get("website") or item.get("link") or "")

        lint = lint_ad_creative(f"{hook} {body}", niche=niche)
        winner_score = _score_winner_signal(
            days_running=days,
            is_active=is_active,
            fmt=fmt,
            platforms=platforms,
            compliance_passed=lint.passed,
        )

        record = {
            "id": ad_id,
            "advertiser_name": advertiser_name,
            "niche": niche,
            "format": fmt,
            "platforms": platforms,
            "start_date": start_date,
            "days_running": days,
            "is_active": is_active,
            "hook_headline": hook,
            "body_text": body,
            "cta_text": cta_text,
            "landing_url": landing_url,
            "winner_signal_score": winner_score,
            "compliance_passed": lint.passed,
            "compliance_score": lint.score,
            "raw": item,
        }
        store.upsert_competitor_ad(record)
        saved.append(record)

    store.append_audit(
        AuditLogEntry(
            actor="intel",
            event_type="competitor_ads_ingested",
            details={"count": len(saved), "niche": niche},
        )
    )
    return saved


def fetch_from_ad_library_server(
    store: GrowthStore,
    *,
    query: str,
    country: str = "IN",
    api_url: str = "http://127.0.0.1:8000",
    niche: str = "Personal Loans",
) -> dict[str, Any]:
    """Query local omkarcloud/facebook-ad-library-scraper HTTP server (/ads/search)."""
    try:
        resp = requests.get(
            f"{api_url.rstrip('/')}/ads/search",
            params={"query": query, "country": country, "active_status": "active"},
            timeout=15,
        )
        resp.raise_for_status()
        data = resp.json()
        items = data.get("ads") or data.get("results") or data.get("data") or []
        saved = parse_and_score_ad_library_items(store, items, niche=niche)
        return {"status": "ok", "source": "live_scraper", "imported": len(saved), "ads": saved}
    except Exception as exc:
        return {
            "status": "scraper_unavailable",
            "error": str(exc),
            "how_to_start": (
                "cd '../facebook-ad-library-scraper' && python3 run.py "
                "(or paste JSON output into the Competitor JSON importer)"
            ),
        }


def seed_indian_nbfc_competitors(store: GrowthStore) -> list[dict[str, Any]]:
    """Seed realistic Indian Personal Loan NBFC competitor teardowns in Ad Library schema."""
    sample_ads = [
        {
            "id": "nbfc_comp_kreditbee_01",
            "advertiser": {"name": "KreditBee Personal Loan", "is_verified": True},
            "is_active": True,
            "start_date": "2026-10-18",
            "format": "video",
            "platforms": ["instagram", "facebook"],
            "title": "Personal Loan up to ₹5 Lakh | Check Eligibility in 2 Mins",
            "body": "100% digital process for salaried & self-employed. Transparent APR 16%–29.95% p.a., flexible tenure 6 to 36 months. RBI-registered NBFC.",
            "cta": {"text": "Apply Now"},
            "website": "https://www.kreditbee.in",
        },
        {
            "id": "nbfc_comp_navi_02",
            "advertiser": {"name": "Navi Cash Loan", "is_verified": True},
            "is_active": True,
            "start_date": "2026-10-25",
            "format": "dco",
            "platforms": ["instagram"],
            "title": "Zero Paperwork Personal Loan | Clear EMI Before You Apply",
            "body": "See your exact monthly EMI and interest rate up front—APR 11.9%–26% p.a., tenure 6 to 60 months. No hidden charges.",
            "cta": {"text": "Check Offer"},
            "website": "https://navi.com",
        },
        {
            "id": "nbfc_comp_moneyview_03",
            "advertiser": {"name": "Moneyview Loans", "is_verified": True},
            "is_active": True,
            "start_date": "2026-11-05",
            "format": "carousel",
            "platforms": ["instagram", "facebook"],
            "title": "3 Steps to Check Your Personal Loan Limit Without Impacting CIBIL",
            "body": "Flexible tenure 6 to 60 months, APR 14%–28% p.a. Instant eligibility check for salaried pros earning ₹25,000+/month.",
            "cta": {"text": "Learn More"},
            "website": "https://moneyview.in",
        },
        {
            "id": "nbfc_comp_fibe_04",
            "advertiser": {"name": "Fibe (EarlySalary)", "is_verified": True},
            "is_active": True,
            "start_date": "2026-11-18",
            "format": "video",
            "platforms": ["instagram"],
            "title": "Salaried in Metro Cities? Compare Your EMI in 60 Seconds",
            "body": "Transparent processing fee, tenure 6 to 36 months, APR starting 13.5% p.a. Built for young Indian professionals.",
            "cta": {"text": "Get Quote"},
            "website": "https://www.fibe.in",
        },
    ]
    return parse_and_score_ad_library_items(store, sample_ads, niche="Personal Loans")


def adapt_competitor_to_creative(
    store: GrowthStore,
    comp_ad_id: str,
    *,
    brand: str = "Mintokredit",
    platform: Platform = Platform.META,
    goal: CampaignGoal = CampaignGoal.LEADS,
) -> CreativeVariant:
    """Convert a winning competitor Ad Library entry into a compliant Mintokredit CreativeVariant."""
    comp = store.get_competitor_ad(comp_ad_id)
    if not comp:
        raise ValueError(f"Competitor ad '{comp_ad_id}' not found.")

    adapted_hook = comp["hook_headline"].replace(comp["advertiser_name"].split()[0], brand)
    if brand.lower() not in adapted_hook.lower():
        adapted_hook = f"{brand}: {adapted_hook}"
    adapted_body = (
        f"Adapted from {comp['advertiser_name']} ({comp['days_running']}d active winner). "
        f"Structure: {comp['body_text'][:220]}"
    )
    lint = lint_ad_creative(f"{adapted_hook} {comp['body_text']}", niche=comp["niche"])

    fmt = "vertical_reel_ugc_9_16" if comp["format"] in {"video", "dco"} else "carousel_breakdown_1_1"
    variant = CreativeVariant(
        id=f"cr_comp_{comp_ad_id[:16]}",
        name=f"[{platform.value.upper()}] Adapted from {comp['advertiser_name']} ({comp['days_running']}d)",
        source_run=f"ad_library:{comp['advertiser_name']}",
        platform=platform,
        goal=goal,
        format=fmt,
        hook=adapted_hook,
        angle=f"Competitor Winner Adaptation ({comp['format']})",
        body_summary=adapted_body,
        cta=comp["cta_text"] or "Check Eligibility in 60s",
        pain_point="Transparent EMI, eligibility speed & zero hidden fees",
        status="ready" if lint.passed else "compliance_fix_needed",
        score=comp["winner_signal_score"],
    )
    store.upsert_creative(variant)
    return variant
