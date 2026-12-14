"""CLI entrypoint (`wm-growth`) for WM Growth OS."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import threading
import webbrowser

from rich.console import Console
from rich.table import Table

from growth_os.attribution.capi import dispatch_capi_events
from growth_os.attribution.webhooks import normalize_website_lead_webhook
from growth_os.config import GrowthOSConfig
from growth_os.creative.pipeline import import_content_intel_run
from growth_os.director.checkin import import_ads_csv, seed_mintokredit_preset
from growth_os.engine.simulator import seed_demo_workspace
from growth_os.intel.competitor_ads import seed_indian_nbfc_competitors
from growth_os.executor import (
    approve_and_execute,
    reject_proposal,
    rollback_proposal,
    run_evaluation_cycle,
)
from growth_os.models import CampaignGoal, Platform
from growth_os.server import create_server
from growth_os.store import GrowthStore

console = Console()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="wm-growth", description="WM Growth OS Control Plane")
    parser.add_argument("--dir", type=Path, default=Path.cwd(), help="Project directory")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("seed-demo", help="Seed 10-day multi-platform demo data")
    sub.add_parser("seed-mintokredit", help="Seed Mintokredit Personal Loans IG -> YT -> LinkedIn preset")
    sub.add_parser("evaluate", help="Evaluate all campaigns and generate scaling proposals")

    p_csv = sub.add_parser("import-csv", help="Import Ads Manager CSV export")
    p_csv.add_argument("csv_path", type=Path)
    p_csv.add_argument("--platform", default="meta")
    p_csv.add_argument("--goal", default="leads")
    p_csv.add_argument("--target-cpl", type=float, default=55.0)

    p_app = sub.add_parser("approve", help="Approve and execute a proposal")
    p_app.add_argument("proposal_id")

    p_rej = sub.add_parser("reject", help="Reject a proposal")
    p_rej.add_argument("proposal_id")

    p_rb = sub.add_parser("rollback", help="Rollback an executed proposal")
    p_rb.add_argument("proposal_id")

    p_cr = sub.add_parser("import-creatives", help="Import content-intel run into 3:2:2 ad matrix")
    p_cr.add_argument("--run", default=None)
    p_cr.add_argument("--platform", default="meta")
    p_cr.add_argument("--goal", default="leads")

    p_wh = sub.add_parser("test-lead", help="Simulate a lead webhook -> VBB score -> CAPI payloads")
    p_wh.add_argument("--email", default="founder@acmeindia.in")
    p_wh.add_argument("--phone", default="+919876543210")

    p_ui = sub.add_parser("ui", help="Launch Control Plane web UI & webhook server")
    default_host = "0.0.0.0" if (os.getenv("PORT") or os.getenv("RENDER")) else "127.0.0.1"
    default_port = int(os.getenv("PORT") or "8787")
    p_ui.add_argument("--host", default=default_host)
    p_ui.add_argument("--port", type=int, default=default_port)
    p_ui.add_argument("--no-browser", action="store_true")

    args = parser.parse_args(argv)
    config = GrowthOSConfig.from_env(args.dir)
    store = GrowthStore(config.db_path)

    try:
        if args.cmd == "seed-demo":
            res = seed_demo_workspace(store)
            console.print(f"[green]Seeded demo workspace:[/green] {res}")
            return 0

        if args.cmd == "seed-mintokredit":
            res = seed_mintokredit_preset(store, config)
            comp = seed_indian_nbfc_competitors(store)
            res["competitor_ads"] = len(comp)
            console.print(f"[green]Seeded Mintokredit IG -> YT -> LinkedIn preset:[/green] {res}")
            return 0

        if args.cmd == "import-csv":
            csv_text = args.csv_path.read_text(encoding="utf-8")
            res = import_ads_csv(
                store,
                csv_text,
                platform=Platform(args.platform),
                default_goal=CampaignGoal(args.goal),
                default_target_cpl=args.target_cpl,
            )
            console.print(f"[green]Imported CSV telemetry:[/green] {res}")
            return 0

        if args.cmd == "evaluate":
            proposals = run_evaluation_cycle(store, config)
            table = Table(title="WM Growth OS — Scaling & Guardrail Proposals")
            table.add_column("ID", style="cyan")
            table.add_column("Entity")
            table.add_column("Action")
            table.add_column("Conf")
            table.add_column("Budget")
            table.add_column("Status")
            for p in proposals:
                table.add_row(
                    p.id,
                    p.entity_name[:38],
                    p.action.value.upper(),
                    f"{p.confidence*100:.0f}%",
                    f"{p.current_budget:.0f} -> {p.proposed_budget:.0f}",
                    p.status.value,
                )
            console.print(table)
            return 0

        if args.cmd == "approve":
            res = approve_and_execute(store, config, args.proposal_id, actor="cli")
            console.print(f"[green]Executed:[/green] {res.id} -> {res.status.value}")
            return 0

        if args.cmd == "reject":
            res = reject_proposal(store, args.proposal_id, actor="cli")
            console.print(f"[yellow]Rejected:[/yellow] {res.id}")
            return 0

        if args.cmd == "rollback":
            res = rollback_proposal(store, config, args.proposal_id, actor="cli")
            console.print(f"[magenta]Rolled back:[/magenta] {res.id}")
            return 0

        if args.cmd == "import-creatives":
            variants = import_content_intel_run(
                store,
                config.content_intel_runs_dir,
                run_name=args.run,
                platform=Platform(args.platform),
                goal=CampaignGoal(args.goal),
            )
            console.print(f"[green]Imported {len(variants)} modular 3:2:2 creative variants.[/green]")
            return 0

        if args.cmd == "test-lead":
            evt = normalize_website_lead_webhook(
                {
                    "email": args.email,
                    "phone": args.phone,
                    "fbp": "fb.1.1700000000.12345",
                    "metadata": {"budget_tier": "high", "booked_call": True},
                }
            )
            capi = dispatch_capi_events(evt, config)
            store.record_conversion(evt, capi)
            console.print_json(json.dumps({"event": evt.model_dump(mode="json"), "capi": capi}, default=str))
            return 0

        if args.cmd == "ui":
            if (
                os.getenv("GROWTH_OS_AUTO_SEED", "").strip().lower() in {"1", "true", "yes"}
                and not store.list_entities()
            ):
                seed_mintokredit_preset(store, config)
                seed_indian_nbfc_competitors(store)
                run_evaluation_cycle(store, config)

            srv = None
            actual_port = args.port
            for candidate in range(args.port, args.port + 21):
                try:
                    srv = create_server(store, config, host=args.host, port=candidate)
                    actual_port = srv.server_address[1]
                    break
                except OSError:
                    continue
            if srv is None:
                raise RuntimeError(f"No free port available in range {args.port}-{args.port + 20}.")
            if actual_port != args.port:
                console.print(f"[yellow]Port {args.port} is already in use; switched to {actual_port}.[/yellow]")
            url = f"http://{args.host}:{actual_port}"
            console.print(f"[bold green]WM Growth OS running at {url}[/bold green] (Ctrl+C to stop)")
            if not args.no_browser:
                threading.Timer(0.6, lambda: webbrowser.open(url)).start()
            try:
                srv.serve_forever()
            except KeyboardInterrupt:
                srv.shutdown()
            return 0
    finally:
        store.close()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
