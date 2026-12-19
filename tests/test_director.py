import io
import json
from typing import Any

from growth_os.config import GrowthOSConfig
from growth_os.director.checkin import (
    build_human_action_sheet,
    import_ads_csv,
    record_manual_checkin,
)
from growth_os.director.roadmap import ScalePlanRequest, build_scale_roadmap
from growth_os.executor import run_evaluation_cycle
from growth_os.models import CampaignGoal, Platform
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


def _dispatch_http(
    store: GrowthStore,
    config: GrowthOSConfig,
    method: str,
    path: str,
    body: dict | None = None,
) -> tuple[int, str]:
    payload = json.dumps(body).encode("utf-8") if body is not None else b""
    headers = (
        f"{method} {path} HTTP/1.1\r\n"
        f"Host: localhost\r\n"
        f"Content-Type: application/json\r\n"
        f"Content-Length: {len(payload)}\r\n\r\n"
    ).encode("utf-8") + payload

    class BoundHandler(GrowthOSHandler):
        pass

    BoundHandler.store = store
    BoundHandler.config = config
    sock = _DummySocket(headers)
    BoundHandler(sock, ("127.0.0.1", 0), None)
    raw = sock._wfile.getvalue().decode("utf-8")
    head, _, resp_body = raw.partition("\r\n\r\n")
    status_code = int(head.splitlines()[0].split()[1])
    return status_code, resp_body


def test_scale_roadmap_mintokredit_math():
    rm = build_scale_roadmap(
        ScalePlanRequest(
            brand="Mintokredit",
            niche="Personal Loans",
            start_monthly_budget=150000.0,
            target_monthly_budget=900000.0,
            target_monthly_leads=20000,
        )
    )
    u = rm["unit_economics"]
    assert u["start_daily_budget"] == 5000.0
    assert u["target_daily_budget"] == 30000.0
    assert u["required_blended_cpl"] == 45.0
    assert len(rm["stages"]) == 4
    assert "Instagram" in rm["stages"][0]["channels"][0]
    assert any("YouTube" in ch for ch in rm["stages"][2]["channels"])
    assert any("LinkedIn" in ch for ch in rm["stages"][3]["channels"])


def test_csv_import_and_manual_checkin_and_action_sheet():
    store = GrowthStore(":memory:")
    cfg = GrowthOSConfig(
        mode="approval",
        dry_run=True,
        content_intel_runs_dir="/Users/webmaska/Desktop/WM Automation/content-intel/runs",
    )

    csv_text = (
        "Campaign name,Day,Amount spent (INR),Impressions,Reach,Link clicks,3-second video plays,Leads\n"
        "IG | Loan Hook Test A,2026-12-08,1000,15000,12000,300,5200,26\n"
        "IG | Loan Hook Test A,2026-12-09,1000,15500,12200,310,5400,27\n"
        "IG | Loan Hook Test A,2026-12-10,1000,16000,12500,320,5500,28\n"
    )
    res = import_ads_csv(store, csv_text, platform=Platform.META, default_goal=CampaignGoal.LEADS, default_target_cpl=55.0)
    assert res["entities"] == 1
    assert res["rows"] == 3

    record_manual_checkin(
        store,
        entity_id="meta_ig_loan_hook_test_a",
        spend=1000,
        impressions=16200,
        link_clicks=330,
        video_3s_views=5600,
        leads=30,
        qualified_leads=12,
    )
    run_evaluation_cycle(store, cfg)
    sheet = build_human_action_sheet(store)
    assert len(sheet["do_now"]) >= 1
    store.close()


def test_mintokredit_seed_and_http_director_endpoints():
    store = GrowthStore(":memory:")
    cfg = GrowthOSConfig(
        mode="approval",
        dry_run=True,
        content_intel_runs_dir="/Users/webmaska/Desktop/WM Automation/content-intel/runs",
    )
    code, body = _dispatch_http(store, cfg, "POST", "/api/seed-mintokredit", {})
    assert code == 200
    data = json.loads(body)
    assert data["seeded"]["entities"] == 6
    assert data["seeded"]["creatives_imported"] >= 4

    code, ov_raw = _dispatch_http(store, cfg, "GET", "/api/overview")
    assert code == 200
    ov = json.loads(ov_raw)
    assert len(ov["director"]["do_now"]) >= 3
    assert len(ov["director"]["do_not_touch"]) >= 1
    assert len(ov["director"]["make_creatives"]) >= 1
    assert ov["roadmap"]["unit_economics"]["required_blended_cpl"] == 45.0

    code, rm_raw = _dispatch_http(
        store,
        cfg,
        "POST",
        "/api/roadmap",
        {"start_monthly_budget": 200000, "target_monthly_budget": 1000000, "target_monthly_leads": 25000},
    )
    assert code == 200
    assert json.loads(rm_raw)["unit_economics"]["required_blended_cpl"] == 40.0

    # Test Target-CPL + Disbursal back-calculation without budgets
    rm_disb = build_scale_roadmap(
        ScalePlanRequest(
            brand="ClientX",
            niche="Personal Loans",
            target_monthly_disbursals=420,
            target_cpl=45.0,
        )
    )
    assert rm_disb["unit_economics"]["target_monthly_leads"] == 20000
    assert rm_disb["unit_economics"]["target_monthly_budget"] == 900000.0
    assert rm_disb["unit_economics"]["start_monthly_budget"] == 135000.0
    assert rm_disb["realism_status"] == "aggressive"

    # Test unrealistic CPL warning
    rm_bad = build_scale_roadmap(ScalePlanRequest(target_monthly_leads=10000, target_cpl=15.0))
    assert rm_bad["realism_status"] == "unrealistic_risk"

    # Test workspace reset & 0-history campaign creation
    code_rst, _ = _dispatch_http(store, cfg, "POST", "/api/workspace/reset", {})
    assert code_rst == 200
    assert len(store.list_entities()) == 0

    code_new, new_raw = _dispatch_http(
        store,
        cfg,
        "POST",
        "/api/campaigns/create",
        {"brand": "ClientX", "platform": "meta", "goal": "leads", "daily_budget": 4500, "target_cpa": 45},
    )
    assert code_new == 200
    assert len(store.list_entities()) == 1

    # Test Budget-First mode + Media Plan (Meta/YouTube/LinkedIn vs Creative Asset Production)
    rm_lean = build_scale_roadmap(ScalePlanRequest(client_total_ad_budget=150000, target_cpl=50))
    assert rm_lean["planning_mode"] == "budget_first"
    assert rm_lean["unit_economics"]["target_monthly_leads"] == 3000
    assert rm_lean["media_plan"]["channel_split"]["meta_ig_fb"]["pct"] == 100
    assert rm_lean["media_plan"]["creative_asset_budget_monthly"] == 27000.0
    assert rm_lean["media_plan"]["total_client_outlay_monthly"] == 177000.0

    rm_growth = build_scale_roadmap(ScalePlanRequest(client_total_ad_budget=300000, target_cpl=50))
    assert rm_growth["media_plan"]["channel_split"]["meta_ig_fb"]["pct"] == 75
    assert rm_growth["media_plan"]["channel_split"]["youtube_google_demand_gen"]["pct"] == 25
    assert rm_growth["media_plan"]["creative_asset_budget_monthly"] == 42000.0
    assert rm_growth["media_plan"]["media_split"]["scaling_winners_70pct"] == 210000.0
    assert rm_growth["media_plan"]["media_split"]["testing_sandbox_30pct"] == 90000.0

    rm_scale = build_scale_roadmap(ScalePlanRequest(client_total_ad_budget=900000, target_cpl=45))
    assert rm_scale["media_plan"]["channel_split"]["meta_ig_fb"]["pct"] == 60
    assert rm_scale["media_plan"]["channel_split"]["youtube_google_demand_gen"]["pct"] == 25
    assert rm_scale["media_plan"]["channel_split"]["linkedin"]["pct"] == 15
    assert rm_scale["media_plan"]["creative_asset_budget_monthly"] == 90000.0
    store.close()
