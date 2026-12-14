"""Lead quality scoring & Value-Based Bidding (VBB) signal calculator."""

from __future__ import annotations

from growth_os.models import ConversionEvent

FREE_EMAIL_DOMAINS = {
    "gmail.com",
    "yahoo.com",
    "yahoo.co.in",
    "hotmail.com",
    "outlook.com",
    "rediffmail.com",
    "icloud.com",
    "protonmail.com",
}


def score_and_value_event(
    event: ConversionEvent,
    *,
    base_qualified_lead_value: float = 1500.0,
    close_rate: float = 0.15,
) -> ConversionEvent:
    """Compute a 0-100 lead quality score and VBB conversion value.

    For Purchases (Stripe/Razorpay), vbb_value equals raw_value.
    For Leads/Bookings, vbb_value scales with predicted qualification probability
    so Meta/Google algorithms optimize away from low-intent form fills.
    """
    if event.event_name.lower() in {"purchase", "payment_captured", "subscription_started"}:
        score = 100
        vbb = event.raw_value if event.raw_value > 0 else base_qualified_lead_value
        return event.model_copy(update={"lead_score": score, "vbb_value": round(vbb, 2)})

    score = 25
    meta = event.metadata or {}

    # 1. Business email vs free webmail
    if event.email and "@" in event.email:
        domain = event.email.strip().lower().split("@", 1)[1]
        score += 5 if domain in FREE_EMAIL_DOMAINS else 20

    # 2. Phone provided (WhatsApp/call-ready)
    if event.phone and len("".join(c for c in event.phone if c.isdigit())) >= 10:
        score += 15

    # 3. Attribution click IDs present (strong deterministic match)
    if any([event.fbp, event.fbc, event.gclid, event.li_fat_id, event.ttclid]):
        score += 10

    # 4. Intent / qualification metadata
    budget_tier = str(meta.get("budget_tier", "")).lower()
    if budget_tier in {"high", "enterprise", "growth"}:
        score += 20
    elif budget_tier in {"mid", "pro"}:
        score += 10

    if meta.get("booked_call") or event.event_name.lower() in {"schedule", "qualifiedlead"}:
        score += 20

    if meta.get("company_size"):
        try:
            if int(meta["company_size"]) >= 10:
                score += 10
        except (TypeError, ValueError):
            pass

    score = max(0, min(100, score))

    # Map score to VBB value: low-quality leads emit minimal value; high-intent emit full expected value
    if event.raw_value > 0:
        vbb = event.raw_value
    else:
        quality_multiplier = (score / 100.0) ** 1.4
        vbb = base_qualified_lead_value * max(0.05, quality_multiplier) * (1.0 + close_rate)

    return event.model_copy(update={"lead_score": score, "vbb_value": round(vbb, 2)})
