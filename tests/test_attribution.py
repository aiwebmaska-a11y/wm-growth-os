import hashlib
import hmac
import json

from growth_os.attribution.capi import build_ga4_mp_payload, build_meta_capi_payload, dispatch_capi_events
from growth_os.attribution.hashing import hash_user_data, normalize_email, normalize_phone
from growth_os.attribution.webhooks import (
    normalize_razorpay_webhook,
    normalize_stripe_webhook,
    normalize_website_lead_webhook,
    verify_razorpay_signature,
    verify_stripe_signature,
)
from growth_os.config import GrowthOSConfig


def test_pii_normalization_and_hashing():
    assert normalize_email("  First.Last@Gmail.com ") == "firstlast@gmail.com"
    assert normalize_phone("098765-43210", default_country_code="91") == "919876543210"
    hashed = hash_user_data(email="Founder@AcmeIndia.in", phone="9876543210", country="IN")
    assert hashed["em"][0] == hashlib.sha256(b"founder@acmeindia.in").hexdigest()
    assert hashed["ph"][0] == hashlib.sha256(b"919876543210").hexdigest()


def test_lead_scoring_and_capi_dry_run():
    corp_lead = normalize_website_lead_webhook(
        {
            "email": "ceo@enterprise.in",
            "phone": "+919876543210",
            "fbp": "fb.1.123.456",
            "metadata": {"budget_tier": "high", "booked_call": True, "company_size": 50},
        }
    )
    free_lead = normalize_website_lead_webhook(
        {"email": "random123@gmail.com"}
    )
    assert corp_lead.lead_score > free_lead.lead_score
    assert corp_lead.vbb_value > free_lead.vbb_value

    meta = build_meta_capi_payload(corp_lead)
    assert meta["data"][0]["event_id"] == corp_lead.event_id
    assert meta["data"][0]["custom_data"]["value"] == corp_lead.vbb_value

    ga4 = build_ga4_mp_payload(corp_lead)
    assert ga4["events"][0]["params"]["transaction_id"] == corp_lead.event_id

    cfg = GrowthOSConfig(dry_run=True)
    res = dispatch_capi_events(corp_lead, cfg)
    assert res["meta"]["mode"] == "dry_run"
    assert res["google_ga4"]["mode"] == "dry_run"


def test_razorpay_and_stripe_webhooks_and_hmac():
    rzp_body = json.dumps(
        {
            "payload": {
                "payment": {
                    "entity": {
                        "id": "pay_123",
                        "amount": 199900,
                        "currency": "INR",
                        "email": "buyer@company.in",
                        "contact": "+919811112222",
                    }
                }
            }
        }
    ).encode("utf-8")
    rzp_sig = hmac.new(b"rzp_secret", rzp_body, hashlib.sha256).hexdigest()
    assert verify_razorpay_signature(rzp_body, rzp_sig, "rzp_secret")
    assert not verify_razorpay_signature(rzp_body, "bad", "rzp_secret")
    rzp_evt = normalize_razorpay_webhook(json.loads(rzp_body))
    assert rzp_evt.raw_value == 1999.0
    assert rzp_evt.vbb_value == 1999.0

    stripe_body = json.dumps(
        {
            "id": "evt_stripe_1",
            "data": {"object": {"id": "cs_1", "amount_total": 4900, "currency": "usd", "customer_details": {"email": "us@corp.com"}}},
        }
    ).encode("utf-8")
    ts = "1700000000"
    v1 = hmac.new(b"whsec_123", f"{ts}.".encode() + stripe_body, hashlib.sha256).hexdigest()
    assert verify_stripe_signature(stripe_body, f"t={ts},v1={v1}", "whsec_123")
    st_evt = normalize_stripe_webhook(json.loads(stripe_body))
    assert st_evt.raw_value == 49.0
    assert st_evt.currency == "USD"
