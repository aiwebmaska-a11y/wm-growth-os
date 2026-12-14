"""Normalized cross-platform domain models for WM Growth OS."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional
import uuid

from pydantic import BaseModel, Field


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Platform(str, Enum):
    META = "meta"
    GOOGLE = "google"
    LINKEDIN = "linkedin"
    TIKTOK = "tiktok"


class CampaignGoal(str, Enum):
    AWARENESS = "awareness"
    ENGAGEMENT = "engagement"
    TRAFFIC = "traffic"
    LEADS = "leads"
    REVENUE = "revenue"


class CampaignRole(str, Enum):
    TESTING = "testing"
    SCALING = "scaling"
    SEEDING = "seeding"
    BID_CAP_SURF = "bid_cap_surf"
    RETARGETING = "retargeting"


class EntityStatus(str, Enum):
    ACTIVE = "active"
    PAUSED = "paused"
    ARCHIVED = "archived"


class ActionType(str, Enum):
    SCALE_UP = "scale_up"
    SCALE_DOWN = "scale_down"
    PAUSE = "pause"
    PROMOTE_WINNER = "promote_winner"
    ROTATE_CREATIVE = "rotate_creative"
    SHIFT_BUDGET = "shift_budget"
    HOLD = "hold"


class ProposalStatus(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXECUTED = "executed"
    FAILED = "failed"
    ROLLED_BACK = "rolled_back"


class GoalTarget(BaseModel):
    """Target KPIs and hard guardrails for a campaign based on its goal."""

    target_cpa: Optional[float] = None        # Target Cost per Lead / Acquisition
    max_cpa: Optional[float] = None           # Hard kill ceiling
    target_cpql: Optional[float] = None       # Target Cost per Qualified Lead
    min_qualified_rate: float = 0.20          # Minimum SQL/Qualified rate before blocking Scale Up
    target_roas: Optional[float] = None       # Target Return on Ad Spend
    min_roas: Optional[float] = None          # Hard floor ROAS
    target_ctr: Optional[float] = None        # e.g. 0.015 = 1.5%
    min_ctr: Optional[float] = None           # Early-exit soft-KPI floor
    target_cpc: Optional[float] = None
    max_cpc: Optional[float] = None
    target_cpm: Optional[float] = None
    max_cpm: Optional[float] = None
    target_cpe: Optional[float] = None
    max_frequency: float = 3.2
    min_hook_rate: float = 0.25               # 3s video views / impressions
    min_lpv_rate: float = 0.65                # Landing page views / link clicks


class CampaignEntity(BaseModel):
    """Normalized Campaign or AdSet entity managed by the Control Plane."""

    id: str
    platform: Platform
    account_id: str
    name: str
    goal: CampaignGoal
    role: CampaignRole = CampaignRole.SCALING
    status: EntityStatus = EntityStatus.ACTIVE
    daily_budget: float = Field(gt=0)
    currency: str = "INR"
    bid_strategy: str = "lowest_cost"         # lowest_cost | cost_cap | bid_cap | max_conversion_value
    bid_cap_amount: Optional[float] = None
    post_id: Optional[str] = None             # Preserved social proof Post ID (Meta/TikTok)
    parent_campaign_id: Optional[str] = None
    creative_id: Optional[str] = None
    in_learning_phase: bool = False
    weekly_conversion_events: int = 0
    last_budget_change_at: Optional[datetime] = None
    targets: GoalTarget = Field(default_factory=GoalTarget)
    metadata: dict[str, Any] = Field(default_factory=dict)


class DailyMetric(BaseModel):
    """Normalized daily performance telemetry across any ad platform."""

    entity_id: str
    platform: Platform
    date: str                                 # YYYY-MM-DD
    spend: float = 0.0
    impressions: int = 0
    reach: int = 0
    clicks: int = 0
    link_clicks: int = 0
    landing_page_views: int = 0
    video_3s_views: int = 0
    thruplays: int = 0
    likes: int = 0
    comments: int = 0
    shares: int = 0
    saves: int = 0
    leads: int = 0
    qualified_leads: int = 0
    purchases: int = 0
    revenue: float = 0.0

    @property
    def total_engagements(self) -> int:
        return self.likes + self.comments + self.shares + self.saves

    @property
    def frequency(self) -> float:
        return (self.impressions / self.reach) if self.reach > 0 else 1.0

    @property
    def ctr(self) -> float:
        base_clicks = self.link_clicks if self.link_clicks > 0 else self.clicks
        return (base_clicks / self.impressions) if self.impressions > 0 else 0.0

    @property
    def lpv_rate(self) -> float:
        if self.link_clicks <= 0:
            return 0.0
        return self.landing_page_views / self.link_clicks

    @property
    def hook_rate(self) -> float:
        return (self.video_3s_views / self.impressions) if self.impressions > 0 else 0.0

    @property
    def hold_rate(self) -> float:
        return (self.thruplays / self.video_3s_views) if self.video_3s_views > 0 else 0.0

    @property
    def cpm(self) -> float:
        return (self.spend * 1000.0 / self.impressions) if self.impressions > 0 else 0.0

    @property
    def cpc(self) -> float:
        base_clicks = self.link_clicks if self.link_clicks > 0 else self.clicks
        return (self.spend / base_clicks) if base_clicks > 0 else 0.0

    @property
    def cpl(self) -> Optional[float]:
        return (self.spend / self.leads) if self.leads > 0 else None

    @property
    def cpql(self) -> Optional[float]:
        return (self.spend / self.qualified_leads) if self.qualified_leads > 0 else None

    @property
    def cpe(self) -> Optional[float]:
        eng = self.total_engagements
        return (self.spend / eng) if eng > 0 else None

    @property
    def roas(self) -> float:
        return (self.revenue / self.spend) if self.spend > 0 else 0.0


class AggregatedMetrics(BaseModel):
    """Windowed rollup (e.g. 3d, 7d, 14d) computed from DailyMetric rows."""

    entity_id: str
    window_days: int
    spend: float = 0.0
    impressions: int = 0
    reach: int = 0
    clicks: int = 0
    link_clicks: int = 0
    landing_page_views: int = 0
    video_3s_views: int = 0
    thruplays: int = 0
    engagements: int = 0
    leads: int = 0
    qualified_leads: int = 0
    purchases: int = 0
    revenue: float = 0.0

    frequency: float = 1.0
    ctr: float = 0.0
    lpv_rate: float = 0.0
    hook_rate: float = 0.0
    hold_rate: float = 0.0
    cpm: float = 0.0
    cpc: float = 0.0
    cpl: Optional[float] = None
    cpql: Optional[float] = None
    cpe: Optional[float] = None
    roas: float = 0.0
    qualified_lead_rate: float = 0.0


class CreativeVariant(BaseModel):
    """Modular ad creative unit linked to content-intel research & post IDs."""

    id: str = Field(default_factory=lambda: f"cr_{uuid.uuid4().hex[:10]}")
    name: str
    source_run: Optional[str] = None
    platform: Platform = Platform.META
    goal: CampaignGoal = CampaignGoal.LEADS
    format: str = "vertical_video_9_16"       # vertical_video_9_16 | carousel | static | search_rsa
    hook: str
    angle: str
    body_summary: str
    cta: str
    pain_point: str = ""
    post_id: Optional[str] = None
    status: str = "ready"                     # ready | testing | winner | fatigued | retired
    score: float = 0.0
    created_at: datetime = Field(default_factory=utc_now)


class ConversionEvent(BaseModel):
    """Normalized first-party conversion event for CAPI / Enhanced Conversions / VBB."""

    event_id: str = Field(default_factory=lambda: f"evt_{uuid.uuid4().hex[:12]}")
    event_name: str                           # Lead | QualifiedLead | Schedule | Purchase
    event_time: datetime = Field(default_factory=utc_now)
    source: str = "website_form"              # website_form | stripe | razorpay | ga4 | crm
    email: Optional[str] = None
    phone: Optional[str] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    city: Optional[str] = None
    state: Optional[str] = None
    zip_code: Optional[str] = None
    country: str = "IN"
    client_ip: Optional[str] = None
    user_agent: Optional[str] = None
    fbp: Optional[str] = None
    fbc: Optional[str] = None
    meta_lead_id: Optional[str] = None        # 15-17 digit Meta Instant Form Lead ID for CAPI for CRM
    action_source: str = "website"            # website | system_generated (CRM Conversion Leads)
    crm_stage: Optional[str] = None           # e.g. Lead | QualifiedLead | Disbursed
    gclid: Optional[str] = None
    li_fat_id: Optional[str] = None
    ttclid: Optional[str] = None
    campaign_id: Optional[str] = None
    utm_source: Optional[str] = None
    utm_medium: Optional[str] = None
    utm_campaign: Optional[str] = None
    utm_content: Optional[str] = None
    lead_score: int = 0                       # 0-100 lead quality score
    raw_value: float = 0.0
    vbb_value: float = 0.0                    # Value-Based Bidding value sent to platforms
    currency: str = "INR"
    metadata: dict[str, Any] = Field(default_factory=dict)


class ActionProposal(BaseModel):
    """Proposed or executed media-buying action with statistical rationale & rollback snapshot."""

    id: str = Field(default_factory=lambda: f"act_{uuid.uuid4().hex[:10]}")
    entity_id: str
    entity_name: str
    platform: Platform
    goal: CampaignGoal
    action: ActionType
    status: ProposalStatus = ProposalStatus.PENDING
    confidence: float = Field(ge=0.0, le=1.0)
    reason: str
    signals: dict[str, Any] = Field(default_factory=dict)
    current_budget: float
    proposed_budget: float
    current_status: EntityStatus
    proposed_status: EntityStatus
    cooldown_blocked: bool = False
    requires_human_approval: bool = True
    created_at: datetime = Field(default_factory=utc_now)
    executed_at: Optional[datetime] = None
    rollback_snapshot: dict[str, Any] = Field(default_factory=dict)


class AuditLogEntry(BaseModel):
    """Immutable audit trail entry for every decision, approval, execution, or rollback."""

    id: str = Field(default_factory=lambda: f"aud_{uuid.uuid4().hex[:10]}")
    timestamp: datetime = Field(default_factory=utc_now)
    actor: str                                # "system" | "human" | "webhook"
    event_type: str
    entity_id: Optional[str] = None
    proposal_id: Optional[str] = None
    details: dict[str, Any] = Field(default_factory=dict)
