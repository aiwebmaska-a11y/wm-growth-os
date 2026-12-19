"""Control Plane HTTP API, webhook receiver, and Command Center UI server."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import base64
import json
import mimetypes
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from growth_os.attribution.capi import dispatch_capi_events
from growth_os.attribution.webhooks import (
    normalize_crm_stage_webhook,
    normalize_razorpay_webhook,
    normalize_stripe_webhook,
    normalize_website_lead_webhook,
    verify_razorpay_signature,
    verify_stripe_signature,
)
from growth_os.config import GrowthOSConfig
from growth_os.creative.pipeline import (
    compute_creative_diversity_report,
    generate_campaign_blueprint,
    import_content_intel_run,
    list_all_intel_runs,
    list_content_intel_runs,
)
from growth_os.director.checkin import (
    build_human_action_sheet,
    import_ads_csv,
    record_manual_checkin,
    seed_mintokredit_preset,
)
from growth_os.director.compliance import lint_ad_creative
from growth_os.director.reports import (
    build_friday_readout,
    export_safe_action_csv,
    get_weekly_cadence,
)
from growth_os.director.roadmap import ScalePlanRequest, build_scale_roadmap
from growth_os.director.voice import answer_voice_query, synthesize_neural_speech
from growth_os.engine.diagnostics import (
    compute_meta_attribution_inflation,
    reconcile_mer_ncac,
    run_ordered_operating_check,
)
from growth_os.engine.fatigue import detect_creative_fatigue
from growth_os.engine.health_score import evaluate_account_health
from growth_os.intel.competitor_ads import (
    adapt_competitor_to_creative,
    fetch_from_ad_library_server,
    parse_and_score_ad_library_items,
    seed_indian_nbfc_competitors,
)
from growth_os.intel.mcp_connectors import (
    build_readonly_mcp_config,
    ingest_google_ads_mcp_rows,
    ingest_linkedin_ads_mcp_rows,
    ingest_meta_ads_mcp_rows,
    inspect_mcp_environment,
)
from growth_os.engine.simulator import seed_demo_workspace
from growth_os.executor import (
    approve_and_execute,
    reject_proposal,
    rollback_proposal,
    run_evaluation_cycle,
)
from growth_os.math_stats import aggregate_metrics, compute_mer
from growth_os.models import (
    AuditLogEntry,
    CampaignEntity,
    CampaignGoal,
    CampaignRole,
    EntityStatus,
    GoalTarget,
    Platform,
)
from growth_os.store import GrowthStore


STATIC_DIR = Path(__file__).parent / "static"
ALLOWED_LOGO_EXTS = ("png", "svg", "jpg", "jpeg", "webp", "ico")


def _find_brand_logo_url() -> str | None:
    for prefix in ("brand-logo", "logo"):
        for ext in ALLOWED_LOGO_EXTS:
            candidate = STATIC_DIR / f"{prefix}.{ext}"
            if candidate.exists():
                return f"/static/{candidate.name}"
    return None


def build_overview_payload(store: GrowthStore, config: GrowthOSConfig) -> dict[str, Any]:
    entities = store.list_entities()
    enriched_entities = []
    total_spend_7d = 0.0
    total_rev_7d = 0.0
    total_leads_7d = 0
    total_qleads_7d = 0
    active_daily_budget = 0.0

    for e in entities:
        metrics = store.get_metrics(e.id, limit_days=30)
        m3 = aggregate_metrics(e.id, metrics, 3)
        m7 = aggregate_metrics(e.id, metrics, 7)
        fatigue = detect_creative_fatigue(e, metrics)

        total_spend_7d += m7.spend
        total_rev_7d += m7.revenue
        total_leads_7d += m7.leads
        total_qleads_7d += m7.qualified_leads
        if e.status == EntityStatus.ACTIVE:
            active_daily_budget += e.daily_budget

        enriched_entities.append(
            {
                **e.model_dump(mode="json"),
                "m3": m3.model_dump(mode="json"),
                "m7": m7.model_dump(mode="json"),
                "fatigue": fatigue.model_dump(mode="json"),
            }
        )

    proposals = [p.model_dump(mode="json") for p in store.list_proposals(limit=100)]
    creatives = [c.model_dump(mode="json") for c in store.list_creatives()]
    conversions = store.list_conversions(limit=30)
    audit = [a.model_dump(mode="json") for a in store.list_audit(limit=40)]
    mode = store.get_setting("execution_mode", config.mode) or config.mode

    saved_rm = store.get_setting("active_roadmap")
    if saved_rm:
        rm_req = ScalePlanRequest.model_validate_json(saved_rm)
    else:
        rm_req = ScalePlanRequest(currency=config.currency)

    return {
        "config": {
            "mode": mode,
            "dry_run": config.dry_run,
            "currency": config.currency,
            "brand_logo_url": _find_brand_logo_url(),
            "guardrails": config.guardrails.model_dump(mode="json"),
            "content_intel_runs": list_all_intel_runs(config.all_intel_runs_dirs),
        },
        "summary": {
            "active_entities": sum(1 for e in entities if e.status == EntityStatus.ACTIVE),
            "total_entities": len(entities),
            "active_daily_budget": round(active_daily_budget, 2),
            "spend_7d": round(total_spend_7d, 2),
            "revenue_7d": round(total_rev_7d, 2),
            "leads_7d": total_leads_7d,
            "qualified_leads_7d": total_qleads_7d,
            "blended_cpl_7d": round(total_spend_7d / total_leads_7d, 2) if total_leads_7d > 0 else None,
            "blended_mer_7d": compute_mer(total_rev_7d, total_spend_7d),
            "pending_proposals": sum(1 for p in proposals if p["status"] == "pending" and p["action"] != "hold"),
        },
        "entities": enriched_entities,
        "proposals": proposals,
        "director": build_human_action_sheet(store),
        "operating_check": run_ordered_operating_check(store, config),
        "health_score": evaluate_account_health(store, config),
        "weekly_cadence": get_weekly_cadence(),
        "roadmap": build_scale_roadmap(rm_req),
        "creatives": [c.model_dump(mode="json") for c in store.list_creatives()],
        "creative_diversity": compute_creative_diversity_report(store.list_creatives()),
        "competitor_ads": store.list_competitor_ads(limit=30),
        "mcp_environment": inspect_mcp_environment(config.content_intel_runs_dir.parent.parent, config),
        "readonly_mcp_config": build_readonly_mcp_config(config.content_intel_runs_dir.parent.parent),
        "conversions": conversions,
        "audit": audit,
    }


class GrowthOSHandler(BaseHTTPRequestHandler):
    store: GrowthStore
    config: GrowthOSConfig

    def log_message(self, format: str, *args: Any) -> None:
        return  # Keep terminal clean

    def _send_json(self, status: int, data: Any) -> None:
        body = json.dumps(data, default=str).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_html(self, html: str) -> None:
        body = html.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_text(self, content_type: str, text: str, filename: str | None = None) -> None:
        body = text.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", f"{content_type}; charset=utf-8")
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_body(self) -> bytes:
        length = int(self.headers.get("Content-Length", "0") or 0)
        return self.rfile.read(length) if length > 0 else b""

    def _read_json(self) -> dict[str, Any]:
        raw = self._read_body()
        if not raw:
            return {}
        return json.loads(raw.decode("utf-8"))

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path == "/" or path == "/index.html":
            index_file = STATIC_DIR / "index.html"
            if index_file.exists():
                self._send_html(index_file.read_text(encoding="utf-8"))
            else:
                self._send_json(404, {"error": "UI bundle missing"})
            return

        if path == "/api/overview":
            self._send_json(200, build_overview_payload(self.store, self.config))
            return

        if path == "/api/health":
            self._send_json(200, {"status": "ok", "dry_run": self.config.dry_run})
            return

        if path == "/api/export/actions.csv":
            csv_text = export_safe_action_csv(self.store, self.config)
            self._send_text("text/csv", csv_text, filename="wm_growth_actions.csv")
            return

        if path == "/api/report/friday.md":
            md_text = build_friday_readout(self.store, self.config)
            self._send_text("text/markdown", md_text, filename="wm_growth_friday_readout.md")
            return

        if path.startswith("/static/"):
            rel = path[len("/static/"):].strip("/")
            if not rel or "/" in rel or ".." in rel:
                self._send_json(404, {"error": "Not found"})
                return
            target = (STATIC_DIR / rel).resolve()
            if target.parent != STATIC_DIR.resolve() or not target.is_file():
                self._send_json(404, {"error": "Asset not found"})
                return
            ctype, _ = mimetypes.guess_type(target.name)
            data = target.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", ctype or "application/octet-stream")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        self._send_json(404, {"error": "Not found"})

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        try:
            if path == "/api/evaluate":
                proposals = run_evaluation_cycle(self.store, self.config)
                self._send_json(200, {"proposals": [p.model_dump(mode="json") for p in proposals]})
                return

            if path == "/api/seed-demo":
                seeded = seed_demo_workspace(self.store)
                proposals = run_evaluation_cycle(self.store, self.config)
                self._send_json(200, {"seeded": seeded, "proposals": len(proposals)})
                return

            if path == "/api/seed-mintokredit":
                seeded = seed_mintokredit_preset(self.store, self.config)
                comp_ads = seed_indian_nbfc_competitors(self.store)
                proposals = run_evaluation_cycle(self.store, self.config)
                self._send_json(200, {"seeded": {**seeded, "competitor_ads": len(comp_ads)}, "proposals": len(proposals)})
                return

            if path == "/api/workspace/reset":
                self.store.clear_workspace()
                self.store.append_audit(
                    AuditLogEntry(actor="human", event_type="workspace_reset", details={"fresh": True})
                )
                self._send_json(200, {"status": "reset"})
                return

            if path == "/api/brand/logo":
                body = self._read_json()
                data_url = str(body.get("data_url") or "")
                if not data_url.startswith("data:image/") or ";base64," not in data_url:
                    self._send_json(400, {"error": "Provide a base64 image data_url (PNG, SVG, JPG, or WebP)."})
                    return
                header, b64 = data_url.split(";base64,", 1)
                mime = header.replace("data:", "").lower()
                ext_map = {
                    "image/png": "png",
                    "image/svg+xml": "svg",
                    "image/jpeg": "jpg",
                    "image/jpg": "jpg",
                    "image/webp": "webp",
                    "image/x-icon": "ico",
                }
                ext = ext_map.get(mime)
                if not ext:
                    self._send_json(400, {"error": f"Unsupported image type: {mime}"})
                    return
                raw_bytes = base64.b64decode(b64)
                if len(raw_bytes) > 2 * 1024 * 1024:
                    self._send_json(400, {"error": "Logo file must be <= 2 MB."})
                    return
                for old_ext in ALLOWED_LOGO_EXTS:
                    old_file = STATIC_DIR / f"brand-logo.{old_ext}"
                    if old_file.exists():
                        old_file.unlink()
                dest = STATIC_DIR / f"brand-logo.{ext}"
                dest.write_bytes(raw_bytes)
                self.store.append_audit(
                    AuditLogEntry(actor="human", event_type="brand_logo_updated", details={"file": dest.name})
                )
                self._send_json(200, {"logo_url": f"/static/{dest.name}"})
                return

            if path == "/api/voice/ask":
                body = self._read_json()
                res = answer_voice_query(
                    self.store,
                    self.config,
                    str(body.get("text") or ""),
                    lang=str(body.get("lang") or "en-IN"),
                )
                self._send_json(200, res)
                return

            if path == "/api/voice/tts":
                body = self._read_json()
                mp3 = synthesize_neural_speech(
                    str(body.get("text") or ""),
                    lang=str(body.get("lang") or "en-IN"),
                    voice=body.get("voice") or None,
                )
                self.send_response(200)
                self.send_header("Content-Type", "audio/mpeg")
                self.send_header("Content-Length", str(len(mp3)))
                self.end_headers()
                self.wfile.write(mp3)
                return

            if path == "/api/roadmap":
                body = self._read_json()
                def _opt_float(val: Any) -> float | None:
                    if val in (None, "", 0, "0"):
                        return None
                    f = float(val)
                    return f if f > 0 else None

                req = ScalePlanRequest(
                    brand=str(body.get("brand") or "My Brand"),
                    niche=str(body.get("niche") or "Lead Generation"),
                    client_total_ad_budget=_opt_float(body.get("client_total_ad_budget")),
                    creative_production_pct=(float(body["creative_production_pct"]) / 100.0 if body.get("creative_production_pct") not in (None, "", 0, "0") else None),
                    start_monthly_budget=_opt_float(body.get("start_monthly_budget")),
                    target_monthly_budget=_opt_float(body.get("target_monthly_budget")),
                    target_monthly_leads=int(body.get("target_monthly_leads") or 1000),
                    target_monthly_disbursals=int(body["target_monthly_disbursals"]) if body.get("target_monthly_disbursals") not in (None, "", 0, "0") else None,
                    target_cpl=_opt_float(body.get("target_cpl")),
                    expected_qualified_rate=float(body.get("expected_qualified_rate") or 0.35),
                    expected_disbursal_rate=float(body.get("expected_disbursal_rate") or 0.06),
                    currency=self.config.currency,
                )
                self.store.set_setting("active_roadmap", req.model_dump_json())
                self._send_json(200, build_scale_roadmap(req))
                return

            if path == "/api/campaigns/create":
                body = self._read_json()
                platform = Platform(body.get("platform", "meta"))
                goal = CampaignGoal(body.get("goal", "leads"))
                name = str(body.get("name") or f"{body.get('brand') or 'New'} | {platform.value.upper()} | {goal.value.title()}")
                eid = str(body.get("id") or f"{platform.value}_{name.lower().replace(' ', '_')[:28]}")
                target_cpa = float(body["target_cpa"]) if body.get("target_cpa") else None
                entity = CampaignEntity(
                    id=eid,
                    platform=platform,
                    account_id=f"manual_{platform.value}",
                    name=name,
                    goal=goal,
                    role=CampaignRole(body.get("role", "scaling")),
                    status=EntityStatus.ACTIVE,
                    daily_budget=float(body.get("daily_budget") or 1000.0),
                    targets=GoalTarget(
                        target_cpa=target_cpa,
                        max_cpa=round(target_cpa * 1.7, 2) if target_cpa else None,
                    ),
                )
                self.store.upsert_entity(entity)
                proposals = run_evaluation_cycle(self.store, self.config)
                self.store.append_audit(
                    AuditLogEntry(
                        actor="human",
                        event_type="campaign_created",
                        entity_id=entity.id,
                        details={"daily_budget": entity.daily_budget, "target_cpa": target_cpa},
                    )
                )
                self._send_json(200, {"entity": entity.model_dump(mode="json"), "proposals": len(proposals)})
                return

            if path == "/api/checkin/csv":
                body = self._read_json()
                res = import_ads_csv(
                    self.store,
                    str(body.get("csv_text") or ""),
                    platform=Platform(body.get("platform", "meta")),
                    default_goal=CampaignGoal(body.get("default_goal", "leads")),
                    default_target_cpl=float(body.get("default_target_cpl", 55.0)),
                )
                proposals = run_evaluation_cycle(self.store, self.config)
                self._send_json(200, {"imported": res, "proposals": len(proposals)})
                return

            if path == "/api/checkin/manual":
                body = self._read_json()
                metric = record_manual_checkin(
                    self.store,
                    entity_id=str(body.get("entity_id") or "ig_manual_campaign"),
                    entity_name=body.get("entity_name"),
                    platform=Platform(body.get("platform", "meta")),
                    goal=CampaignGoal(body.get("goal", "leads")),
                    daily_budget=float(body.get("daily_budget") or 2000.0),
                    target_cpa=float(body["target_cpa"]) if body.get("target_cpa") else 55.0,
                    date=body.get("date"),
                    spend=float(body.get("spend") or 0.0),
                    impressions=int(body.get("impressions") or 0),
                    link_clicks=int(body.get("link_clicks") or 0),
                    landing_page_views=int(body.get("landing_page_views") or 0),
                    video_3s_views=int(body.get("video_3s_views") or 0),
                    likes=int(body.get("likes") or 0),
                    leads=int(body.get("leads") or 0),
                    qualified_leads=int(body.get("qualified_leads") or 0),
                    revenue=float(body.get("revenue") or 0.0),
                )
                proposals = run_evaluation_cycle(self.store, self.config)
                self._send_json(200, {"metric": metric.model_dump(mode="json"), "proposals": len(proposals)})
                return

            if path == "/api/mode":
                body = self._read_json()
                mode = str(body.get("mode", "approval")).lower()
                if mode not in {"approval", "autonomous"}:
                    self._send_json(400, {"error": "mode must be 'approval' or 'autonomous'"})
                    return
                self.store.set_setting("execution_mode", mode)
                self.store.append_audit(
                    AuditLogEntry(actor="human", event_type="mode_changed", details={"mode": mode})
                )
                self._send_json(200, {"mode": mode})
                return

            if path.startswith("/api/proposals/") and path.endswith("/approve"):
                pid = path.split("/")[3]
                res = approve_and_execute(self.store, self.config, pid, actor="human_ui")
                self._send_json(200, res.model_dump(mode="json"))
                return

            if path.startswith("/api/proposals/") and path.endswith("/reject"):
                pid = path.split("/")[3]
                res = reject_proposal(self.store, pid, actor="human_ui")
                self._send_json(200, res.model_dump(mode="json"))
                return

            if path.startswith("/api/proposals/") and path.endswith("/rollback"):
                pid = path.split("/")[3]
                res = rollback_proposal(self.store, self.config, pid, actor="human_ui")
                self._send_json(200, res.model_dump(mode="json"))
                return

            if path == "/api/creatives/import":
                body = self._read_json()
                platform = Platform(body.get("platform", "meta"))
                goal = CampaignGoal(body.get("goal", "leads"))
                run_name = body.get("run_name") or None
                variants = import_content_intel_run(
                    self.store,
                    self.config.all_intel_runs_dirs,
                    run_name=run_name,
                    platform=platform,
                    goal=goal,
                )
                self._send_json(200, {"imported": len(variants), "variants": [v.model_dump(mode="json") for v in variants]})
                return

            if path == "/api/blueprint":
                body = self._read_json()
                bp = generate_campaign_blueprint(
                    niche=str(body.get("niche") or "AI Automation"),
                    platform=Platform(body.get("platform", "meta")),
                    goal=CampaignGoal(body.get("goal", "leads")),
                    daily_budget=float(body.get("daily_budget", 3000.0)),
                    currency=self.config.currency,
                )
                self._send_json(200, bp)
                return

            if path == "/api/lint-copy":
                body = self._read_json()
                rep = lint_ad_creative(
                    str(body.get("text") or ""),
                    niche=str(body.get("niche") or "Personal Loans"),
                    has_apr_disclosure=bool(body.get("has_apr_disclosure", False)),
                    has_tenure_over_90d=bool(body.get("has_tenure_over_90d", False)),
                )
                self._send_json(200, rep.model_dump(mode="json"))
                return

            if path == "/api/diagnostics/attribution-audit":
                body = self._read_json()
                view_audit = compute_meta_attribution_inflation(
                    conv_1d_view=int(body.get("conv_1d_view") or 0),
                    conv_7d_click=int(body.get("conv_7d_click") or 0),
                )
                mer_audit = reconcile_mer_ncac(
                    platform_spend=float(body.get("platform_spend") or 0.0),
                    platform_revenue=float(body.get("platform_revenue") or 0.0),
                    business_revenue=float(body.get("business_revenue") or 0.0),
                    new_customers=int(body["new_customers"]) if body.get("new_customers") else None,
                )
                self._send_json(200, {"view_inflation_audit": view_audit, "mer_reconciliation": mer_audit})
                return

            if path == "/api/intel/competitors/fetch":
                body = self._read_json()
                if body.get("mode") == "seed":
                    ads = seed_indian_nbfc_competitors(self.store)
                    self._send_json(200, {"status": "ok", "source": "indian_nbfc_seed", "imported": len(ads), "ads": ads})
                    return
                res = fetch_from_ad_library_server(
                    self.store,
                    query=str(body.get("query") or "personal loan"),
                    country=str(body.get("country") or "IN"),
                    api_url=str(body.get("api_url") or "http://127.0.0.1:8000"),
                    niche=str(body.get("niche") or "Personal Loans"),
                )
                self._send_json(200, res)
                return

            if path == "/api/intel/competitors/ingest-json":
                body = self._read_json()
                items = body.get("items") or body.get("ads") or body.get("data") or []
                saved = parse_and_score_ad_library_items(
                    self.store, items, niche=str(body.get("niche") or "Personal Loans")
                )
                self._send_json(200, {"imported": len(saved), "ads": saved})
                return

            if path.startswith("/api/intel/competitors/") and path.endswith("/adapt"):
                cid = path.split("/")[4]
                body = self._read_json()
                variant = adapt_competitor_to_creative(
                    self.store,
                    cid,
                    brand=str(body.get("brand") or "Mintokredit"),
                    platform=Platform(body.get("platform", "meta")),
                    goal=CampaignGoal(body.get("goal", "leads")),
                )
                self._send_json(200, variant.model_dump(mode="json"))
                return

            if path == "/api/mcp/sync-google":
                body = self._read_json()
                res = ingest_google_ads_mcp_rows(
                    self.store,
                    body.get("rows") or [],
                    default_goal=CampaignGoal(body.get("default_goal", "leads")),
                    default_target_cpl=float(body.get("default_target_cpl", 62.0)),
                )
                proposals = run_evaluation_cycle(self.store, self.config)
                self._send_json(200, {"synced": res, "proposals": len(proposals)})
                return

            if path == "/api/mcp/sync-meta":
                body = self._read_json()
                res = ingest_meta_ads_mcp_rows(
                    self.store,
                    body.get("rows") or [],
                    default_goal=CampaignGoal(body.get("default_goal", "leads")),
                    default_target_cpl=float(body.get("default_target_cpl", 52.0)),
                )
                proposals = run_evaluation_cycle(self.store, self.config)
                self._send_json(200, {"synced": res, "proposals": len(proposals)})
                return

            if path == "/api/mcp/sync-linkedin":
                body = self._read_json()
                res = ingest_linkedin_ads_mcp_rows(
                    self.store,
                    body.get("rows") or [],
                    default_goal=CampaignGoal(body.get("default_goal", "leads")),
                    default_target_cpl=float(body.get("default_target_cpl", 180.0)),
                )
                proposals = run_evaluation_cycle(self.store, self.config)
                self._send_json(200, {"synced": res, "proposals": len(proposals)})
                return

            if path == "/webhooks/crm-stage":
                body = self._read_json()
                evt = normalize_crm_stage_webhook(body)
                capi = dispatch_capi_events(evt, self.config)
                self.store.record_conversion(evt, capi)
                self.store.append_audit(
                    AuditLogEntry(
                        actor="webhook",
                        event_type="crm_stage_synced",
                        entity_id=evt.campaign_id,
                        details={"event_id": evt.event_id, "stage": evt.crm_stage, "lead_id": evt.meta_lead_id},
                    )
                )
                self._send_json(200, {"event": evt.model_dump(mode="json"), "capi_dispatch": capi})
                return

            if path == "/webhooks/lead":
                body = self._read_json()
                evt = normalize_website_lead_webhook(body)
                capi = dispatch_capi_events(evt, self.config)
                self.store.record_conversion(evt, capi)
                self.store.append_audit(
                    AuditLogEntry(
                        actor="webhook",
                        event_type="lead_ingested",
                        entity_id=evt.campaign_id,
                        details={"event_id": evt.event_id, "lead_score": evt.lead_score, "vbb_value": evt.vbb_value},
                    )
                )
                self._send_json(200, {"event": evt.model_dump(mode="json"), "capi_dispatch": capi})
                return

            if path == "/webhooks/stripe":
                raw = self._read_body()
                sig = self.headers.get("Stripe-Signature", "")
                if not verify_stripe_signature(raw, sig, self.config.stripe_webhook_secret):
                    self._send_json(401, {"error": "Invalid Stripe signature"})
                    return
                evt = normalize_stripe_webhook(json.loads(raw.decode("utf-8")))
                capi = dispatch_capi_events(evt, self.config)
                self.store.record_conversion(evt, capi)
                self._send_json(200, {"event": evt.model_dump(mode="json"), "capi_dispatch": capi})
                return

            if path == "/webhooks/razorpay":
                raw = self._read_body()
                sig = self.headers.get("X-Razorpay-Signature", "")
                if not verify_razorpay_signature(raw, sig, self.config.razorpay_webhook_secret):
                    self._send_json(401, {"error": "Invalid Razorpay signature"})
                    return
                evt = normalize_razorpay_webhook(json.loads(raw.decode("utf-8")))
                capi = dispatch_capi_events(evt, self.config)
                self.store.record_conversion(evt, capi)
                self._send_json(200, {"event": evt.model_dump(mode="json"), "capi_dispatch": capi})
                return

            self._send_json(404, {"error": "Not found"})
        except ValueError as exc:
            self._send_json(400, {"error": str(exc)})
        except Exception as exc:
            self._send_json(500, {"error": str(exc)})


def create_server(
    store: GrowthStore,
    config: GrowthOSConfig,
    host: str = "127.0.0.1",
    port: int = 8787,
) -> ThreadingHTTPServer:
    class ConfiguredHandler(GrowthOSHandler):
        pass

    ConfiguredHandler.store = store
    ConfiguredHandler.config = config
    return ThreadingHTTPServer((host, port), ConfiguredHandler)
