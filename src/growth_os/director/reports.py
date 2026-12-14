"""Formula-safe CSV action sheet exporter, Weekly Cadence planner, and 1-Minute Friday Readout."""

from __future__ import annotations

import csv
from datetime import datetime, timezone
import io
from typing import Any

from growth_os.config import GrowthOSConfig
from growth_os.director.checkin import build_human_action_sheet
from growth_os.engine.diagnostics import run_ordered_operating_check
from growth_os.engine.health_score import evaluate_account_health
from growth_os.store import GrowthStore

_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def safe_csv_cell(value: Any) -> str:
    """Neutralize spreadsheet formula-injection triggers (=, +, -, @, tab, CR)."""
    if value is None:
        return ""
    text = str(value).replace("\r\n", " ").replace("\r", " ").replace("\n", " ")
    stripped = text.lstrip()
    if (text and text[0] in _FORMULA_PREFIXES) or (stripped and stripped[0] in _FORMULA_PREFIXES):
        return "'" + text
    return text


def get_weekly_cadence(now: datetime | None = None) -> dict[str, Any]:
    """Return the Monday-Decision / Wednesday-Launch / Friday-Scale operating cadence."""
    dt = now or datetime.now(timezone.utc)
    weekday = dt.strftime("%A")
    focus_map = {
        "Monday": "DECISION DAY — Pull 7d/14d telemetry, pause bleeders, and flag fatigued creatives.",
        "Tuesday": "CREATIVE PREP — Produce & lint replacements for any fatigued hooks flagged Monday.",
        "Wednesday": "LAUNCH DAY — Upload new 3:2:2 / multi-format tests into Sandbox; check Day-7 delivery.",
        "Thursday": "QUALITY AUDIT — Sync CRM SQL/Qualified lead counts & verify LPV/CAPI health.",
        "Friday": "SCALING DAY — Apply +15–20% budget increases on 48h-eligible winners & send 1-Min Readout.",
        "Saturday": "OBSERVE ONLY — Protect learning phase across weekend/payday shifts.",
        "Sunday": "OBSERVE ONLY — Let algorithms stabilize before Monday decision check.",
    }
    return {
        "today": weekday,
        "todays_cadence_focus": focus_map.get(weekday, "DAILY CHECK"),
        "schedule": {
            "Monday": "Decision Day (Evaluate 7d/14d data + Fatigue Check)",
            "Wednesday": "Launch Day (Deploy new creative tests + Day-7 delivery check)",
            "Friday": "Scaling Day (+15-20% smooth budget steps + 1-Min Stakeholder Readout)",
        },
    }


def export_safe_action_csv(store: GrowthStore, config: GrowthOSConfig) -> str:
    """Generate RFC-4180 formula-safe CSV of human media-buyer actions."""
    sheet = build_human_action_sheet(store)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "Proposal ID",
            "Priority",
            "Platform",
            "Campaign / Ad Set",
            "Action Instruction",
            "Why (Evidence)",
            "Confidence",
            "Currency",
        ]
    )
    for item in sheet["do_now"]:
        writer.writerow(
            [
                safe_csv_cell(item["proposal_id"]),
                safe_csv_cell(item["priority"]),
                safe_csv_cell(item["platform"]),
                safe_csv_cell(item["entity_name"]),
                safe_csv_cell(item["instruction"]),
                safe_csv_cell(item["why"]),
                f"{item['confidence']*100:.0f}%",
                safe_csv_cell(config.currency),
            ]
        )
    for item in sheet["make_creatives"]:
        writer.writerow(
            [
                safe_csv_cell(item["proposal_id"]),
                "CREATIVE",
                safe_csv_cell(item["platform"]),
                safe_csv_cell(item["entity_name"]),
                safe_csv_cell(item["instruction"]),
                safe_csv_cell(item["why"]),
                "N/A",
                safe_csv_cell(config.currency),
            ]
        )
    for item in sheet["do_not_touch"]:
        writer.writerow(
            [
                safe_csv_cell(item["proposal_id"]),
                "HOLD",
                safe_csv_cell(item["platform"]),
                safe_csv_cell(item["entity_name"]),
                safe_csv_cell(item["instruction"]),
                safe_csv_cell(item["why"]),
                "N/A",
                safe_csv_cell(config.currency),
            ]
        )
    return buf.getvalue()


def build_friday_readout(store: GrowthStore, config: GrowthOSConfig) -> str:
    """Generate a concise 1-Minute Stakeholder Readout in Markdown."""
    op = run_ordered_operating_check(store, config)
    health = evaluate_account_health(store, config)
    sheet = build_human_action_sheet(store)
    cadence = get_weekly_cadence()

    lines = [
        f"# WM Growth OS — 1-Minute Stakeholder Readout ({datetime.now(timezone.utc).strftime('%Y-%m-%d')})",
        "",
        f"**Operating Call:** `{op['call']}` — {op['reason']}",
        f"**Account Health Score:** `{health['health_score']}/100` (Evidence Coverage: `{health['evidence_coverage_pct']}%` — `{health['coverage_status']}`)",
        f"**Today's Cadence ({cadence['today']}):** {cadence['todays_cadence_focus']}",
        "",
        "## 1. Facts (Observed in Data)",
        *[f"- {f}" for f in op["facts"]],
        "",
        "## 2. Hypotheses & Creative Capacity",
        *[f"- {h}" for h in op["hypotheses"]],
        f"- Ad-Count Ceiling: max **{op['ad_count_capacity']['ad_count_ceiling']}** active ads (recommended **{op['ad_count_capacity']['recommended_active_ads']}**); monthly test capacity **{op['ad_count_capacity']['monthly_test_slots']}** concepts.",
        "",
        "## 3. Actions for Human Execution in Ads Manager",
    ]
    if sheet["do_now"]:
        for item in sheet["do_now"]:
            lines.append(f"- **[{item['priority']} | {item['platform']}] {item['entity_name']}:** {item['instruction']}")
    else:
        lines.append("- No immediate budget or status edits required today.")

    if sheet["make_creatives"]:
        lines.append("")
        lines.append("## 4. Creative Refresh Queue")
        for item in sheet["make_creatives"]:
            lines.append(f"- **[{item['platform']}] {item['entity_name']}:** {item['instruction']}")

    lines.extend(["", "## 5. Missing Data / Blind Spots", *[f"- {m}" for m in op["missing_data"]]])
    return "\n".join(lines) + "\n"
