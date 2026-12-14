"""SHA-256 PII normalization & hashing per Meta CAPI and Google Enhanced Conversions specs."""

from __future__ import annotations

import hashlib
import re
from typing import Optional


def sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def normalize_email(email: Optional[str]) -> Optional[str]:
    if not email:
        return None
    cleaned = email.strip().lower()
    if "@" not in cleaned:
        return None
    local, domain = cleaned.split("@", 1)
    # Google Enhanced Conversions removes dots in gmail/googlemail local parts
    if domain in {"gmail.com", "googlemail.com"}:
        local = local.replace(".", "")
    return f"{local}@{domain}"


def normalize_phone(phone: Optional[str], default_country_code: str = "91") -> Optional[str]:
    if not phone:
        return None
    digits = re.sub(r"\D+", "", phone)
    if not digits:
        return None
    # Strip leading zeros
    digits = digits.lstrip("0")
    if len(digits) == 10 and default_country_code:
        digits = f"{default_country_code}{digits}"
    return digits


def normalize_text(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    cleaned = re.sub(r"[^a-z0-9]", "", value.strip().lower())
    return cleaned or None


def hash_user_data(
    *,
    email: Optional[str] = None,
    phone: Optional[str] = None,
    first_name: Optional[str] = None,
    last_name: Optional[str] = None,
    city: Optional[str] = None,
    state: Optional[str] = None,
    zip_code: Optional[str] = None,
    country: Optional[str] = None,
    default_country_code: str = "91",
) -> dict[str, list[str]]:
    """Build Meta CAPI-compatible hashed user_data dictionary."""
    hashed: dict[str, list[str]] = {}
    norm_email = normalize_email(email)
    if norm_email:
        hashed["em"] = [sha256_hex(norm_email)]
    norm_phone = normalize_phone(phone, default_country_code=default_country_code)
    if norm_phone:
        hashed["ph"] = [sha256_hex(norm_phone)]
    for key, raw in (
        ("fn", first_name),
        ("ln", last_name),
        ("ct", city),
        ("st", state),
        ("zp", zip_code),
        ("country", country),
    ):
        norm = normalize_text(raw)
        if norm:
            hashed[key] = [sha256_hex(norm)]
    return hashed
