from datetime import datetime, timedelta, timezone
import io
import json
from pathlib import Path
from typing import Any

from growth_os.config import GrowthOSConfig, SafetyGuardrails
from growth_os.creative.pipeline import compute_creative_diversity_report, import_content_intel_run
from growth_os.director.compliance import lint_ad_creative
from growth_os.engine.scaler import evaluate_entity
from growth_os.models import (
    ActionType,
    CampaignEntity,
    CampaignGoal,
    CampaignRole,
    DailyMetric,
    EntityStatus,
    GoalTarget,
    Platform,
)
from growth_os.server import GrowthOSHandler
from growth_os.store import GrowthStore


class _DummySocket:
    def __init__(self, request_bytes: bytes) -> None:
        self._rfile = io.BytesIO(request_bytes)
        self._wfile = io.BytesIO()

    def makefile(self, mode: str, *args: Any, **kwargs: Any):
        return self._rfile if "r" in mode else self._wfile

    def sendall(self, data: bytes) -> None:
        self._wfile.write(data)


def _dispatch(store: GrowthStore, config: GrowthOSConfig, method: str, path: str, body: dict) -> tuple[int, dict]:
    payload = json.dumps(body).encode("utf-8")
    raw_req = (
        f"{method} {path} HTTP/1.1\r\nHost: localhost\r\nContent-Type: application/json\r\n"
        f"Content-Length: {len(payload)}\r\n\r\n"
    ).encode("utf-8") + payload

    class Bound(GrowthOSHandler):
        pass

    Bound.store = store
    Bound.config = config
    sock = _DummySocket(raw_req)
    Bound(sock, ("127.0.0.1", 0), None)
    raw = sock._wfile.getvalue().decode("utf-8")
    head, _, resp_body = raw.partition("\r\n\r\n")
    return int(head.splitlines()[0].split()[1]), json.loads(resp_body)


def test_lead_quality_gate_blocks_cheap_junk_scaling():
    now = datetime.now(timezone.utc)
    entity = CampaignEntity(
        id="junk_cpl_trap",
        platform=Platform.META,
        account_id="act_1",
        name="IG | Too-Cheap Junk Leads",
        goal=CampaignGoal.LEADS,
        role=CampaignRole.SCALING,
        status=EntityStatus.ACTIVE,
        daily_budget=2000.0,
        last_budget_change_at=now - timedelta(hours=72),
        targets=GoalTarget(target_cpa=55.0, max_cpa=90.0, min_qualified_rate=0.20),
    )
    # 7 days: ₹1000/day, 40 raw leads/day (₹25 CPL!), but only 2 qualified/day (5% < 20%!)
    metrics = [
        DailyMetric(
            entity_id="junk_cpl_trap",
            platform=Platform.META,
            date=(now - timedelta(days=d)).strftime("%Y-%m-%d"),
            spend=1000.0,
            impressions=20000,
            reach=16000,
            link_clicks=400,
            leads=40,
            qualified_leads=2,
        )
        for d in range(7)
    ]
    prop, _ = evaluate_entity(entity, metrics, SafetyGuardrails(), total_active_daily_budget=2000.0, now=now)
    assert prop.action != ActionType.SCALE_UP
    assert "Lead Quality Gate" in prop.reason


def test_compliance_linter_catches_india_loan_blockers():
    bad = lint_ad_creative(
        "Struggling with debt? Need cash urgently? Guaranteed approval payday loan in 7 days!",
        niche="Personal Loans",
    )
    assert bad.passed is False
    assert bad.score < 50
    assert len(bad.issues) >= 3

    good = lint_ad_creative(
        "Check your eligible Mintokredit personal loan limit in 60 seconds. APR 12%–24% p.a., flexible tenure 6 to 60 months.",
        niche="Personal Loans",
    )
    assert good.passed is True
    assert good.score == 100


def test_andromeda_multi_format_diversity_and_crm_capi():
    store = GrowthStore(":memory:")
    cfg = GrowthOSConfig(
        mode="approval",
        dry_run=True,
        content_intel_runs_dir="/Users/webmaska/Desktop/WM Automation/content-intel/runs",
    )
    variants = import_content_intel_run(
        store,
        Path("/Users/webmaska/Desktop/WM Automation/content-intel/runs"),
        run_name="personal-loans_20261210_194107",
        platform=Platform.META,
        goal=CampaignGoal.LEADS,
    )
    div = compute_creative_diversity_report(variants)
    assert len(div["distinct_formats"]) >= 3
    assert div["andromeda_diverse"] is True

    code, res = _dispatch(
        store,
        cfg,
        "POST",
        "/webhooks/crm-stage",
        {
            "email": "applicant@tcs.com",
            "phone": "+919876543210",
            "lead_id": "448912345678901",
            "crm_stage": "QualifiedLead",
        },
    )
    assert code == 200
    meta_data = res["capi_dispatch"]["meta"]["payload"]["data"][0]
    assert meta_data["action_source"] == "system_generated"
    assert meta_data["user_data"]["lead_id"] == 448912345678901
    assert meta_data["custom_data"]["event_source"] == "crm"

    code2, lint_res = _dispatch(
        store,
        cfg,
        "POST",
        "/api/lint-copy",
        {"text": "Need cash urgently? Get a 30-day loan today!", "niche": "Personal Loans"},
    )
    assert code2 == 200
    assert lint_res["passed"] is False
    store.close()
