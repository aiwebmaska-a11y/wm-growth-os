import base64
import io
import json
from typing import Any

from growth_os.config import GrowthOSConfig
from growth_os.server import STATIC_DIR, GrowthOSHandler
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
    raw = sock._wfile.getvalue().decode("utf-8", errors="replace")
    head, _, resp_body = raw.partition("\r\n\r\n")
    status_code = int(head.splitlines()[0].split()[1])
    return status_code, resp_body


def test_http_control_plane_end_to_end():
    store = GrowthStore(":memory:")
    cfg = GrowthOSConfig(mode="approval", dry_run=True)

    try:
        code, html = _dispatch_http(store, cfg, "GET", "/")
        assert code == 200
        assert "WM Growth OS" in html

        code, seed_raw = _dispatch_http(store, cfg, "POST", "/api/seed-demo", {})
        assert code == 200
        assert json.loads(seed_raw)["seeded"]["entities"] == 7

        code, ov_raw = _dispatch_http(store, cfg, "GET", "/api/overview")
        assert code == 200
        ov = json.loads(ov_raw)
        assert ov["summary"]["pending_proposals"] >= 4

        scale_p = next(p for p in ov["proposals"] if p["entity_id"] == "meta_cbo_leads_scale")
        code, app_raw = _dispatch_http(store, cfg, "POST", f"/api/proposals/{scale_p['id']}/approve", {})
        assert code == 200
        assert json.loads(app_raw)["status"] == "executed"

        code, rb_raw = _dispatch_http(store, cfg, "POST", f"/api/proposals/{scale_p['id']}/rollback", {})
        assert code == 200
        assert json.loads(rb_raw)["status"] == "rolled_back"

        code, wh_raw = _dispatch_http(
            store,
            cfg,
            "POST",
            "/webhooks/lead",
            {"email": "vp@growthcorp.io", "phone": "+919876543210", "metadata": {"budget_tier": "high"}},
        )
        assert code == 200
        assert json.loads(wh_raw)["event"]["lead_score"] >= 70
    finally:
        store.close()


def test_brand_logo_upload_and_static_serving():
    store = GrowthStore(":memory:")
    cfg = GrowthOSConfig(mode="approval", dry_run=True)
    prior_logos = {
        p: p.read_bytes()
        for p in STATIC_DIR.glob("brand-logo.*")
        if p.is_file()
    }
    sample_png = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+ip1sAAAAASUVORK5CYII="
    )
    data_url = "data:image/png;base64," + base64.b64encode(sample_png).decode("ascii")

    try:
        code, bad_raw = _dispatch_http(store, cfg, "POST", "/api/brand/logo", {"data_url": "not-an-image"})
        assert code == 400
        assert "error" in json.loads(bad_raw)

        code, up_raw = _dispatch_http(store, cfg, "POST", "/api/brand/logo", {"data_url": data_url})
        assert code == 200
        assert json.loads(up_raw)["logo_url"] == "/static/brand-logo.png"

        code, ov_raw = _dispatch_http(store, cfg, "GET", "/api/overview")
        assert code == 200
        assert json.loads(ov_raw)["config"]["brand_logo_url"] == "/static/brand-logo.png"

        code, img_raw = _dispatch_http(store, cfg, "GET", "/static/brand-logo.png")
        assert code == 200
        assert "PNG" in img_raw

        code, trav_raw = _dispatch_http(store, cfg, "GET", "/static/../server.py")
        assert code == 404
    finally:
        for p in STATIC_DIR.glob("brand-logo.*"):
            p.unlink(missing_ok=True)
        for p, content in prior_logos.items():
            p.write_bytes(content)
        store.close()
