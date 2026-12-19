"""Configuration & safety rails for WM Growth OS."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from pydantic import BaseModel, Field


class SafetyGuardrails(BaseModel):
    """Hard spending and scaling limits enforced across all execution modes."""

    max_daily_account_spend: float = Field(default=50000.0, gt=0)
    max_scale_step_pct: float = Field(default=0.20, gt=0.01, le=0.50)
    default_scale_step_pct: float = Field(default=0.18, gt=0.01, le=0.35)
    min_scale_step_pct: float = Field(default=0.10, gt=0.01, le=0.25)
    scale_cooldown_hours: int = Field(default=48, ge=12, le=168)
    max_scale_down_step_pct: float = Field(default=0.25, gt=0.05, le=0.60)
    min_learning_events_weekly: int = Field(default=50, ge=5)
    min_confidence_to_scale: float = Field(default=0.72, ge=0.50, le=0.99)
    min_confidence_to_pause: float = Field(default=0.80, ge=0.50, le=0.99)


class GrowthOSConfig(BaseModel):
    """Runtime configuration loaded from environment variables."""

    mode: Literal["approval", "autonomous"] = "approval"
    dry_run: bool = True
    currency: str = "INR"
    db_path: Path = Path("data/growth_os.db")
    content_intel_runs_dir: Path = Path("../content-intel/runs")
    niche_scrape_runs_dir: Path = Path("../niche-scrape-os/runs")

    @property
    def all_intel_runs_dirs(self) -> list[Path]:
        dirs: list[Path] = []
        for p in (self.content_intel_runs_dir, self.niche_scrape_runs_dir):
            if p not in dirs:
                dirs.append(p)
        return dirs

    guardrails: SafetyGuardrails = Field(default_factory=SafetyGuardrails)

    # Webhook & Platform credentials
    webhook_secret: str = "change-me-in-production"
    razorpay_webhook_secret: str = ""
    stripe_webhook_secret: str = ""

    meta_access_token: str = ""
    meta_ad_account_id: str = ""
    meta_pixel_id: str = ""
    meta_test_event_code: str = ""

    google_ads_developer_token: str = ""
    google_ads_client_id: str = ""
    google_ads_client_secret: str = ""
    google_ads_refresh_token: str = ""
    google_ads_customer_id: str = ""
    ga4_measurement_id: str = ""
    ga4_api_secret: str = ""

    linkedin_access_token: str = ""
    linkedin_ad_account_id: str = ""
    linkedin_conversion_rule_urn: str = ""

    tiktok_access_token: str = ""
    tiktok_advertiser_id: str = ""
    tiktok_pixel_code: str = ""

    @classmethod
    def from_env(cls, base_dir: Path | None = None) -> "GrowthOSConfig":
        root = base_dir or Path.cwd()
        env_file = root / ".env"
        if env_file.exists():
            load_dotenv(env_file, override=False)

        def _f(key: str, default: float) -> float:
            val = os.getenv(key)
            return float(val) if val not in (None, "") else default

        def _i(key: str, default: int) -> int:
            val = os.getenv(key)
            return int(val) if val not in (None, "") else default

        def _b(key: str, default: bool) -> bool:
            val = os.getenv(key)
            if val is None or val == "":
                return default
            return val.strip().lower() in {"1", "true", "yes", "on"}

        db_raw = Path(os.getenv("GROWTH_OS_DB_PATH", "data/growth_os.db"))
        db_path = db_raw if db_raw.is_absolute() else (root / db_raw)

        ci_raw = Path(os.getenv("CONTENT_INTEL_RUNS_DIR", "../content-intel/runs"))
        ci_path = ci_raw if ci_raw.is_absolute() else (root / ci_raw)

        ns_raw = Path(os.getenv("NICHE_SCRAPE_RUNS_DIR", "../niche-scrape-os/runs"))
        ns_path = ns_raw if ns_raw.is_absolute() else (root / ns_raw)

        mode_raw = os.getenv("GROWTH_OS_MODE", "approval").strip().lower()
        mode: Literal["approval", "autonomous"] = (
            "autonomous" if mode_raw == "autonomous" else "approval"
        )

        guardrails = SafetyGuardrails(
            max_daily_account_spend=_f("GROWTH_OS_MAX_DAILY_ACCOUNT_SPEND", 50000.0),
            max_scale_step_pct=_f("GROWTH_OS_MAX_SCALE_STEP_PCT", 0.20),
            default_scale_step_pct=_f("GROWTH_OS_DEFAULT_SCALE_STEP_PCT", 0.18),
            scale_cooldown_hours=_i("GROWTH_OS_SCALE_COOLDOWN_HOURS", 48),
        )

        return cls(
            mode=mode,
            dry_run=_b("GROWTH_OS_DRY_RUN", True),
            currency=os.getenv("GROWTH_OS_CURRENCY", "INR"),
            db_path=db_path,
            content_intel_runs_dir=ci_path.resolve(),
            niche_scrape_runs_dir=ns_path.resolve(),
            guardrails=guardrails,
            webhook_secret=os.getenv("GROWTH_OS_WEBHOOK_SECRET", "change-me-in-production"),
            razorpay_webhook_secret=os.getenv("GROWTH_OS_RAZORPAY_WEBHOOK_SECRET", ""),
            stripe_webhook_secret=os.getenv("GROWTH_OS_STRIPE_WEBHOOK_SECRET", ""),
            meta_access_token=os.getenv("META_ACCESS_TOKEN", ""),
            meta_ad_account_id=os.getenv("META_AD_ACCOUNT_ID", ""),
            meta_pixel_id=os.getenv("META_PIXEL_ID", ""),
            meta_test_event_code=os.getenv("META_TEST_EVENT_CODE", ""),
            google_ads_developer_token=os.getenv("GOOGLE_ADS_DEVELOPER_TOKEN", ""),
            google_ads_client_id=os.getenv("GOOGLE_ADS_CLIENT_ID", ""),
            google_ads_client_secret=os.getenv("GOOGLE_ADS_CLIENT_SECRET", ""),
            google_ads_refresh_token=os.getenv("GOOGLE_ADS_REFRESH_TOKEN", ""),
            google_ads_customer_id=os.getenv("GOOGLE_ADS_CUSTOMER_ID", ""),
            ga4_measurement_id=os.getenv("GA4_MEASUREMENT_ID", ""),
            ga4_api_secret=os.getenv("GA4_API_SECRET", ""),
            linkedin_access_token=os.getenv("LINKEDIN_ACCESS_TOKEN", ""),
            linkedin_ad_account_id=os.getenv("LINKEDIN_AD_ACCOUNT_ID", ""),
            linkedin_conversion_rule_urn=os.getenv("LINKEDIN_CONVERSION_RULE_URN", ""),
            tiktok_access_token=os.getenv("TIKTOK_ACCESS_TOKEN", ""),
            tiktok_advertiser_id=os.getenv("TIKTOK_ADVERTISER_ID", ""),
            tiktok_pixel_code=os.getenv("TIKTOK_PIXEL_CODE", ""),
        )
