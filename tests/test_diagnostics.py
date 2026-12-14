import io
import json
from typing import Any

from growth_os.config import GrowthOSConfig
from growth_os.director.checkin import seed_mintokredit_preset
from growth_os.engine.diagnostics import (
    compute_ad_count_ceiling,
    compute_meta_attribution_inflation,
    reconcile_mer_ncac,
    run_ordered_operating_check,
)
from growth_os.executor import run_evaluation_cycle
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


def test_ad_count_ceiling_and_inflation_math():
    cap = compute_ad_count_ceiling(daily_budget=5000.0, tcpl=50.0)
    assert cap["ad_count_ceiling"] == 700
    assert cap["recommended_active_ads"] == 490
    assert cap["monthly_test_slots"] == 200

    # 45/120 = 37.5% >= 30% -> flagged!
    inf = compute_meta_attribution_inflation(conv_1d_view=45, conv_7d_click=75)
    assert inf["flagged"] is True
    assert inf["view_through_share_pct"] == 37.5

    # Small sample (<30) -> abstained
    inf_small = compute_meta_attribution_inflation(conv_1d_view=10, conv_7d_click=5)
    assert inf_small["abstained"] is True
    assert inf_small["flagged"] is False

    # MER & overclaim: platform claims 420k vs actual 310k = +35.48% (>20% -> flagged!)
    mer = reconcile_mer_ncac(
        platform_spend=100000.0,
        platform_revenue=420000.0,
        business_revenue=310000.0,
        new_customers=50,
    )
    assert mer["blended_mer"] == 3.1
    assert mer["overclaim_flag"] is True
    assert mer["ncac"] == 2000.0


def test_ordered_operating_check_and_http_audit_endpoint():
    store = GrowthStore(":memory:")
    cfg = GrowthOSConfig(
        mode="approval",
        dry_run=True,
        content_intel_runs_dir="/Users/webmaska/Desktop/WM Automation/content-intel/runs",
    )
    seed_mintokredit_preset(store, cfg)
    run_evaluation_cycle(store, cfg)

    op = run_ordered_operating_check(store, cfg)
    assert op["call"] in {"HOLD", "FIX", "TEST", "INVESTIGATE"}
    assert len(op["facts"]) >= 1
    assert op["ad_count_capacity"]["ad_count_ceiling"] > 0

    code, res = _dispatch(
        store,
        cfg,
        "POST",
        "/api/diagnostics/attribution-audit",
        {
            "conv_1d_view": 45,
            "conv_7d_click": 75,
            "platform_spend": 100000,
            "platform_revenue": 420000,
            "business_revenue": 310000,
        },
    )
    assert code == 200
    assert res["view_inflation_audit"]["flagged"] is True
    assert res["mer_reconciliation"]["overclaim_flag"] is True
    store.close()
