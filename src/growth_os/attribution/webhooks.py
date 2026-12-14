"""Webhook normalizers & HMAC verification for website forms, GA4, Stripe, and Razorpay."""

from __future__ import annotations

import hashlib
import hmac
from typing import Any

from growth_os.attribution.scoring import score_and_value_event
from growth_os.models import ConversionEvent


def verify_razorpay_signature(raw_body: bytes, signature: str, secret: str) -> bool:
    if not secret:
        return True
    expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature.strip())


def verify_stripe_signature(raw_body: bytes, sig_header: str, secret: str) -> bool:
    """Verify Stripe v1 signature from Stripe-Signature header."""
    if not secret:
        return True
    parts = {}
    for item in sig_header.split(","):
        if "=" in item:
            k, v = item.strip().split("=", 1)
            parts[k] = v
    ts = parts.get("t", "")
    v1 = parts.get("v1", "")
    if not ts or not v1:
        return False
    signed_payload = f"{ts}.".encode("utf-8") + raw_body
    expected = hmac.new(secret.encode("utf-8"), signed_payload, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, v1)


def normalize_website_lead_webhook(payload: dict[str, Any]) -> ConversionEvent:
    """Normalize website/landing-page form submissions into a scored ConversionEvent."""
    evt = ConversionEvent(
        event_id=str(payload.get("event_id") or "") or ConversionEvent(event_name="Lead").event_id,
        event_name=str(payload.get("event_name") or "Lead"),
        source="website_form",
        email=payload.get("email"),
        phone=payload.get("phone"),
        first_name=payload.get("first_name"),
        last_name=payload.get("last_name"),
        city=payload.get("city"),
        state=payload.get("state"),
        zip_code=payload.get("zip_code"),
        country=str(payload.get("country") or "IN"),
        client_ip=payload.get("client_ip"),
        user_agent=payload.get("user_agent"),
        fbp=payload.get("fbp"),
        fbc=payload.get("fbc"),
        meta_lead_id=str(payload["lead_id"]) if payload.get("lead_id") else None,
        action_source="system_generated" if payload.get("lead_id") else "website",
        gclid=payload.get("gclid"),
        li_fat_id=payload.get("li_fat_id"),
        ttclid=payload.get("ttclid"),
        campaign_id=payload.get("campaign_id"),
        utm_source=payload.get("utm_source"),
        utm_medium=payload.get("utm_medium"),
        utm_campaign=payload.get("utm_campaign"),
        utm_content=payload.get("utm_content"),
        raw_value=float(payload.get("value") or 0.0),
        currency=str(payload.get("currency") or "INR"),
        metadata=dict(payload.get("metadata") or {}),
    )
    return score_and_value_event(evt)


def normalize_crm_stage_webhook(payload: dict[str, Any]) -> ConversionEvent:
    """Normalize CRM pipeline milestone (QualifiedLead / Disbursed) for Meta Conversion Leads CAPI."""
    stage = str(payload.get("crm_stage") or payload.get("event_name") or "QualifiedLead")
    evt = ConversionEvent(
        event_id=str(payload.get("event_id") or "") or ConversionEvent(event_name=stage).event_id,
        event_name=stage,
        source="crm",
        action_source="system_generated",
        crm_stage=stage,
        meta_lead_id=str(payload["lead_id"]) if payload.get("lead_id") else None,
        email=payload.get("email"),
        phone=payload.get("phone"),
        country=str(payload.get("country") or "IN"),
        gclid=payload.get("gclid"),
        li_fat_id=payload.get("li_fat_id"),
        campaign_id=payload.get("campaign_id"),
        raw_value=float(payload.get("value") or 0.0),
        currency=str(payload.get("currency") or "INR"),
        metadata={"booked_call": True, **dict(payload.get("metadata") or {})},
    )
    return score_and_value_event(evt)


def normalize_stripe_webhook(payload: dict[str, Any]) -> ConversionEvent:
    """Normalize Stripe checkout.session.completed / payment_intent.succeeded payload."""
    obj = payload.get("data", {}).get("object", payload)
    amount_minor = float(obj.get("amount_total") or obj.get("amount_received") or obj.get("amount") or 0)
    amount = round(amount_minor / 100.0, 2)
    customer_details = obj.get("customer_details") or {}
    meta = obj.get("metadata") or {}

    evt = ConversionEvent(
        event_id=str(payload.get("id") or obj.get("id") or ConversionEvent(event_name="Purchase").event_id),
        event_name="Purchase",
        source="stripe",
        email=customer_details.get("email") or obj.get("receipt_email") or meta.get("email"),
        phone=customer_details.get("phone") or meta.get("phone"),
        country=str((customer_details.get("address") or {}).get("country") or "IN"),
        fbp=meta.get("fbp"),
        fbc=meta.get("fbc"),
        gclid=meta.get("gclid"),
        campaign_id=meta.get("campaign_id"),
        utm_campaign=meta.get("utm_campaign"),
        raw_value=amount,
        currency=str(obj.get("currency") or "INR").upper(),
        metadata=meta,
    )
    return score_and_value_event(evt)


def normalize_razorpay_webhook(payload: dict[str, Any]) -> ConversionEvent:
    """Normalize Razorpay payment.captured / order.paid payload (paise -> INR)."""
    payment = payload.get("payload", {}).get("payment", {}).get("entity", payload)
    amount_paise = float(payment.get("amount") or 0)
    amount = round(amount_paise / 100.0, 2)
    notes = payment.get("notes") or {}

    evt = ConversionEvent(
        event_id=str(payment.get("id") or ConversionEvent(event_name="Purchase").event_id),
        event_name="Purchase",
        source="razorpay",
        email=payment.get("email") or notes.get("email"),
        phone=payment.get("contact") or notes.get("phone"),
        fbp=notes.get("fbp"),
        fbc=notes.get("fbc"),
        gclid=notes.get("gclid"),
        campaign_id=notes.get("campaign_id"),
        utm_campaign=notes.get("utm_campaign"),
        raw_value=amount,
        currency=str(payment.get("currency") or "INR").upper(),
        metadata=notes,
    )
    return score_and_value_event(evt)
