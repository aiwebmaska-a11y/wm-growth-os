import io
import json
from pathlib import Path
from typing import Any

from growth_os.config import GrowthOSConfig
from growth_os.intel.competitor_ads import (
    adapt_competitor_to_creative,
    parse_and_score_ad_library_items,
    seed_indian_nbfc_competitors,
)
from growth_os.intel.mcp_connectors import (
    build_readonly_mcp_config,
    ingest_google_ads_mcp_rows,
    ingest_meta_ads_mcp_rows,
    inspect_mcp_environment,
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


def _dispatch(store: GrowthStore, config: GrowthOSConfig, method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
    payload = json.dumps(body).encode("utf-8") if body is not None else b""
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


def test_competitor_ad_library_parser_and_adaptation():
    store = GrowthStore(":memory:")
    seeded = seed_indian_nbfc_competitors(store)
    assert len(seeded) == 4
    assert all(ad["days_running"] >= 20 for ad in seeded)
    assert all(ad["compliance_passed"] is True for ad in seeded)

    # Also test raw scraper JSON ingestion with a policy-violating competitor ad
    raw = [
        {
            "id": "bad_loan_01",
            "advertiser": {"name": "Sketchy Loans"},
            "is_active": True,
            "start_date": "2026-12-01",
            "format": "image",
            "platforms": ["facebook"],
            "title": "Struggling with debt? Guaranteed approval payday loan in 7 days!",
            "body": "Need cash urgently? Get instant loan.",
            "cta": {"text": "Apply Now"},
        }
    ]
    parsed = parse_and_score_ad_library_items(store, raw, niche="Personal Loans")
    assert parsed[0]["compliance_passed"] is False

    adapted = adapt_competitor_to_creative(store, seeded[0]["id"], brand="Mintokredit")
    assert "Mintokredit" in adapted.hook
    assert adapted.status == "ready"
    store.close()


def test_readonly_mcp_env_and_sync_endpoints():
    workspace_root = Path("/Users/webmaska/Desktop/WM Automation")
    cfg = GrowthOSConfig(
        mode="approval",
        dry_run=True,
        content_intel_runs_dir="/Users/webmaska/Desktop/WM Automation/content-intel/runs",
    )
    env = inspect_mcp_environment(workspace_root, cfg)
    assert env["connectors"]["google_ads_mcp"]["repo_present"] is True
    assert env["connectors"]["meta_ads_mcp"]["repo_present"] is True
    assert env["connectors"]["linkedin_ads_mcp"]["repo_present"] is True
    assert env["connectors"]["paid_media_mcp"]["repo_present"] is True
    assert env["connectors"]["facebook_ad_library_scraper"]["repo_present"] is True
    assert env["connectors"]["claude_ads_skills"]["repo_present"] is True
    assert env["connectors"]["marketingskills"]["repo_present"] is True
    assert env["connectors"]["adkit_ads_skills"]["repo_present"] is True

    mcp_cfg = build_readonly_mcp_config(workspace_root)
    assert mcp_cfg["mcpServers"]["google-ads-readonly"]["env"]["GOOGLE_ADS_MCP_READ_ONLY"] == "true"
    assert "paid-media-readonly" in mcp_cfg["mcpServers"]
    assert "linkedin-ads" in mcp_cfg["mcpServers"]

    store = GrowthStore(":memory:")
    g_res = ingest_google_ads_mcp_rows(
        store,
        [
            {
                "campaign": {"id": "yt_101", "name": "YouTube | Demand Gen Shorts"},
                "segments": {"date": "2026-12-10"},
                "metrics": {"cost_micros": 3200000000, "impressions": 29000, "clicks": 350, "conversions": 58},
            }
        ],
    )
    assert g_res == {"entities": 1, "rows": 1}
    assert store.get_metrics("google_yt_101", 1)[0].spend == 3200.0

    m_res = ingest_meta_ads_mcp_rows(
        store,
        [
            {
                "campaign_id": "ig_202",
                "campaign_name": "IG | Mintokredit Reels Scale",
                "date_start": "2026-12-10",
                "spend": "4400.50",
                "impressions": "45000",
                "reach": "34000",
                "clicks": "880",
                "actions": [
                    {"action_type": "lead", "value": "104"},
                    {"action_type": "link_click", "value": "710"},
                    {"action_type": "landing_page_view", "value": "560"},
                ],
            }
        ],
    )
    assert m_res == {"entities": 1, "rows": 1}
    assert store.get_metrics("meta_ig_202", 1)[0].leads == 104

    code1, r1 = _dispatch(store, cfg, "POST", "/api/intel/competitors/fetch", {"mode": "seed"})
    assert code1 == 200 and r1["imported"] == 4

    code2, r2 = _dispatch(store, cfg, "POST", "/api/intel/competitors/nbfc_comp_kreditbee_01/adapt", {"brand": "Mintokredit"})
    assert code2 == 200 and "Mintokredit" in r2["hook"]

    code3, r3 = _dispatch(
        store,
        cfg,
        "POST",
        "/api/mcp/sync-google",
        {
            "rows": [
                {
                    "campaign": {"id": "yt_101", "name": "YouTube | Demand Gen Shorts"},
                    "segments": {"date": "2026-12-11"},
                    "metrics": {"cost_micros": 3100000000, "impressions": 28000, "clicks": 340, "conversions": 60},
                }
            ]
        },
    )
    assert code3 == 200 and r3["synced"]["rows"] == 1

    code4, r4 = _dispatch(
        store,
        cfg,
        "POST",
        "/api/mcp/sync-linkedin",
        {
            "rows": [
                {
                    "campaign_id": "li_303",
                    "campaign_name": "LinkedIn | FinTech Decision Makers",
                    "date": "2026-12-11",
                    "costInLocalCurrency": 2500.0,
                    "impressions": 18000,
                    "clicks": 220,
                    "oneClickLeads": 14,
                }
            ]
        },
    )
    assert code4 == 200 and r4["synced"]["rows"] == 1
    assert store.get_metrics("linkedin_li_303", 1)[0].leads == 14
    store.close()
