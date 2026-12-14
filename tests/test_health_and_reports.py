import io
import json
from typing import Any

from growth_os.config import GrowthOSConfig
from growth_os.director.checkin import seed_mintokredit_preset
from growth_os.director.reports import (
    build_friday_readout,
    export_safe_action_csv,
    get_weekly_cadence,
    safe_csv_cell,
)
from growth_os.engine.health_score import CATEGORY_WEIGHTS, evaluate_account_health
from growth_os.executor import run_evaluation_cycle
from growth_os.models import CampaignEntity, CampaignGoal, CampaignRole, EntityStatus, Platform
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


def _dispatch_get(store: GrowthStore, config: GrowthOSConfig, path: str) -> tuple[int, str]:
    raw_req = f"GET {path} HTTP/1.1\r\nHost: localhost\r\n\r\n".encode("utf-8")

    class Bound(GrowthOSHandler):
        pass

    Bound.store = store
    Bound.config = config
    sock = _DummySocket(raw_req)
    Bound(sock, ("127.0.0.1", 0), None)
    raw = sock._wfile.getvalue().decode("utf-8")
    head, _, resp_body = raw.partition("\r\n\r\n")
    return int(head.splitlines()[0].split()[1]), resp_body


def test_health_score_and_formula_safe_csv():
    assert sum(CATEGORY_WEIGHTS.values()) == 100
    assert safe_csv_cell("=CMD|' /C calc'!A0") == "'=CMD|' /C calc'!A0"
    assert safe_csv_cell("+1+1") == "'+1+1"
    assert safe_csv_cell("@evil") == "'@evil"
    assert safe_csv_cell("Normal Campaign") == "Normal Campaign"

    store = GrowthStore(":memory:")
    cfg = GrowthOSConfig(
        mode="approval",
        dry_run=True,
        content_intel_runs_dir="/Users/webmaska/Desktop/WM Automation/content-intel/runs",
    )
    seed_mintokredit_preset(store, cfg)
    # Inject a formula-injection campaign name to test CSV neutralization
    store.upsert_entity(
        CampaignEntity(
            id="evil_csv_camp",
            platform=Platform.META,
            account_id="act_1",
            name="=HYPERLINK(\"http://evil\",\"Click\")",
            goal=CampaignGoal.LEADS,
            role=CampaignRole.SCALING,
            status=EntityStatus.ACTIVE,
            daily_budget=1000.0,
        )
    )
    run_evaluation_cycle(store, cfg)

    hs = evaluate_account_health(store, cfg)
    assert hs["health_score"] is not None
    assert 0.0 <= hs["health_score"] <= 100.0
    assert hs["coverage_status"] in {"graded", "provisional"}

    # Empty store (<60% coverage) must suppress numerical health_score
    empty_store = GrowthStore(":memory:")
    hs_empty = evaluate_account_health(empty_store, cfg)
    assert hs_empty["coverage_status"] == "insufficient_evidence"
    assert hs_empty["health_score"] is None
    empty_store.close()

    csv_out = export_safe_action_csv(store, cfg)
    assert "'=HYPERLINK" in csv_out

    md_out = build_friday_readout(store, cfg)
    assert "1-Minute Stakeholder Readout" in md_out
    assert "Account Health Score" in md_out

    cadence = get_weekly_cadence()
    assert "today" in cadence and "todays_cadence_focus" in cadence

    code_csv, body_csv = _dispatch_get(store, cfg, "/api/export/actions.csv")
    assert code_csv == 200
    assert "Proposal ID" in body_csv

    code_md, body_md = _dispatch_get(store, cfg, "/api/report/friday.md")
    assert code_md == 200
    assert "Operating Call" in body_md

    code_ov, body_ov = _dispatch_get(store, cfg, "/api/overview")
    assert code_ov == 200
    ov = json.loads(body_ov)
    assert "health_score" in ov and "weekly_cadence" in ov
    store.close()
