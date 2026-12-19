import io
import json
from typing import Any

from growth_os.config import GrowthOSConfig
from growth_os.director.checkin import seed_mintokredit_preset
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


def _dispatch(store: GrowthStore, config: GrowthOSConfig, method: str, path: str, body: dict | None = None) -> tuple[int, str]:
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
    raw = sock._wfile.getvalue().decode("utf-8", errors="replace")
    head, _, resp_body = raw.partition("\r\n\r\n")
    return int(head.splitlines()[0].split()[1]), resp_body


def test_voice_copilot_endpoints_and_pwa_manifest():
    store = GrowthStore(":memory:")
    cfg = GrowthOSConfig(mode="approval", dry_run=True)
    seed_mintokredit_preset(store, cfg)
    run_evaluation_cycle(store, cfg)

    try:
        # 1. Budget-first voice command updates roadmap and returns Meta/YT/Asset split
        code, r_plan = _dispatch(store, cfg, "POST", "/api/voice/ask", {"text": "Plan a 3 lakh budget at 45 CPL"})
        assert code == 200
        d_plan = json.loads(r_plan)
        assert d_plan["action"]["type"] == "roadmap_updated"
        assert "Meta" in d_plan["reply"]
        assert "YouTube" in d_plan["reply"]
        assert "42,000" in d_plan["reply"]

        # 2. Creative asset follow-up
        code, r_asset = _dispatch(store, cfg, "POST", "/api/voice/ask", {"text": "How much should we spend on creative assets?"})
        assert code == 200
        assert "12 assets" in json.loads(r_asset)["reply"]

        # 3. Director Brief voice command
        code, r_dir = _dispatch(store, cfg, "POST", "/api/voice/ask", {"text": "What should I do today?"})
        assert code == 200
        d_dir = json.loads(r_dir)
        assert d_dir["action"]["tab"] == "director"
        assert "actions today" in d_dir["reply"]

        # 4. Health & CPL voice command
        code, r_hs = _dispatch(store, cfg, "POST", "/api/voice/ask", {"text": "What is our health score and CPL?"})
        assert code == 200
        assert "blended CPL" in json.loads(r_hs)["reply"]

        # 5. Compliance check via voice
        code, r_comp = _dispatch(store, cfg, "POST", "/api/voice/ask", {"text": "Check compliance for guaranteed approval payday loan"})
        assert code == 200
        assert "blocker" in json.loads(r_comp)["reply"].lower()

        # 6. Hindi budget-first & Director Brief commands
        code, r_hi_plan = _dispatch(store, cfg, "POST", "/api/voice/ask", {"text": "3 लाख का बजट प्लान करो 45 सीपीएल पर", "lang": "hi-IN"})
        assert code == 200
        d_hi = json.loads(r_hi_plan)
        assert d_hi["lang"] == "hi-IN"
        assert d_hi["voice"] == "hi-IN-SwaraNeural"
        assert "मेटा" in d_hi["reply"] and "42,000" in d_hi["reply"]

        code, r_hi_dir = _dispatch(store, cfg, "POST", "/api/voice/ask", {"text": "आज क्या करना है?", "lang": "hi-IN"})
        assert code == 200
        assert json.loads(r_hi_dir)["action"]["tab"] == "director"

        # 7. PWA manifest served cleanly
        code, man_raw = _dispatch(store, cfg, "GET", "/static/manifest.json")
        assert code == 200
        assert json.loads(man_raw)["short_name"] == "Growth OS"
    finally:
        store.close()
