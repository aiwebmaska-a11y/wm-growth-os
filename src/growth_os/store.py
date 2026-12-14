"""SQLite warehouse & immutable action/audit store for WM Growth OS."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from typing import Optional

from growth_os.models import (
    ActionProposal,
    AuditLogEntry,
    CampaignEntity,
    CampaignGoal,
    CampaignRole,
    ConversionEvent,
    CreativeVariant,
    DailyMetric,
    EntityStatus,
    GoalTarget,
    Platform,
    ProposalStatus,
)


def _dt_to_str(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat()


def _str_to_dt(raw: Optional[str]) -> Optional[datetime]:
    if not raw:
        return None
    return datetime.fromisoformat(raw)


class GrowthStore:
    """Thread-safe SQLite repository for campaigns, telemetry, conversions, proposals & audit logs."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)
        if str(self.db_path) != ":memory:":
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        cur = self._conn.cursor()
        cur.executescript(
            """
            PRAGMA journal_mode=WAL;

            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS entities (
                id TEXT PRIMARY KEY,
                platform TEXT NOT NULL,
                account_id TEXT NOT NULL,
                name TEXT NOT NULL,
                goal TEXT NOT NULL,
                role TEXT NOT NULL,
                status TEXT NOT NULL,
                daily_budget REAL NOT NULL,
                currency TEXT NOT NULL,
                bid_strategy TEXT NOT NULL,
                bid_cap_amount REAL,
                post_id TEXT,
                parent_campaign_id TEXT,
                creative_id TEXT,
                in_learning_phase INTEGER NOT NULL DEFAULT 0,
                weekly_conversion_events INTEGER NOT NULL DEFAULT 0,
                last_budget_change_at TEXT,
                targets_json TEXT NOT NULL,
                metadata_json TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS daily_metrics (
                entity_id TEXT NOT NULL,
                platform TEXT NOT NULL,
                date TEXT NOT NULL,
                spend REAL NOT NULL,
                impressions INTEGER NOT NULL,
                reach INTEGER NOT NULL,
                clicks INTEGER NOT NULL,
                link_clicks INTEGER NOT NULL,
                landing_page_views INTEGER NOT NULL,
                video_3s_views INTEGER NOT NULL,
                thruplays INTEGER NOT NULL,
                likes INTEGER NOT NULL,
                comments INTEGER NOT NULL,
                shares INTEGER NOT NULL,
                saves INTEGER NOT NULL,
                leads INTEGER NOT NULL,
                qualified_leads INTEGER NOT NULL,
                purchases INTEGER NOT NULL,
                revenue REAL NOT NULL,
                PRIMARY KEY (entity_id, date)
            );

            CREATE TABLE IF NOT EXISTS creative_variants (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                source_run TEXT,
                platform TEXT NOT NULL,
                goal TEXT NOT NULL,
                format TEXT NOT NULL,
                hook TEXT NOT NULL,
                angle TEXT NOT NULL,
                body_summary TEXT NOT NULL,
                cta TEXT NOT NULL,
                pain_point TEXT NOT NULL,
                post_id TEXT,
                status TEXT NOT NULL,
                score REAL NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS conversion_events (
                event_id TEXT PRIMARY KEY,
                event_name TEXT NOT NULL,
                event_time TEXT NOT NULL,
                source TEXT NOT NULL,
                campaign_id TEXT,
                lead_score INTEGER NOT NULL,
                raw_value REAL NOT NULL,
                vbb_value REAL NOT NULL,
                currency TEXT NOT NULL,
                capi_dispatch_json TEXT NOT NULL,
                payload_json TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS proposals (
                id TEXT PRIMARY KEY,
                entity_id TEXT NOT NULL,
                entity_name TEXT NOT NULL,
                platform TEXT NOT NULL,
                goal TEXT NOT NULL,
                action TEXT NOT NULL,
                status TEXT NOT NULL,
                confidence REAL NOT NULL,
                reason TEXT NOT NULL,
                signals_json TEXT NOT NULL,
                current_budget REAL NOT NULL,
                proposed_budget REAL NOT NULL,
                current_status TEXT NOT NULL,
                proposed_status TEXT NOT NULL,
                cooldown_blocked INTEGER NOT NULL,
                requires_human_approval INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                executed_at TEXT,
                rollback_snapshot_json TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS audit_log (
                id TEXT PRIMARY KEY,
                timestamp TEXT NOT NULL,
                actor TEXT NOT NULL,
                event_type TEXT NOT NULL,
                entity_id TEXT,
                proposal_id TEXT,
                details_json TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS competitor_ads (
                id TEXT PRIMARY KEY,
                advertiser_name TEXT NOT NULL,
                niche TEXT NOT NULL,
                format TEXT NOT NULL,
                platforms_json TEXT NOT NULL,
                start_date TEXT,
                days_running INTEGER NOT NULL,
                is_active INTEGER NOT NULL,
                hook_headline TEXT NOT NULL,
                body_text TEXT NOT NULL,
                cta_text TEXT NOT NULL,
                landing_url TEXT NOT NULL,
                winner_signal_score REAL NOT NULL,
                compliance_passed INTEGER NOT NULL,
                compliance_score INTEGER NOT NULL,
                raw_json TEXT NOT NULL,
                ingested_at TEXT NOT NULL
            );
            """
        )
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    # --- Settings ---
    def set_setting(self, key: str, value: str) -> None:
        self._conn.execute(
            "INSERT INTO settings(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )
        self._conn.commit()

    def get_setting(self, key: str, default: Optional[str] = None) -> Optional[str]:
        row = self._conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default

    # --- Entities ---
    def upsert_entity(self, e: CampaignEntity) -> None:
        self._conn.execute(
            """
            INSERT INTO entities (
                id, platform, account_id, name, goal, role, status,
                daily_budget, currency, bid_strategy, bid_cap_amount,
                post_id, parent_campaign_id, creative_id,
                in_learning_phase, weekly_conversion_events,
                last_budget_change_at, targets_json, metadata_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                platform=excluded.platform,
                account_id=excluded.account_id,
                name=excluded.name,
                goal=excluded.goal,
                role=excluded.role,
                status=excluded.status,
                daily_budget=excluded.daily_budget,
                currency=excluded.currency,
                bid_strategy=excluded.bid_strategy,
                bid_cap_amount=excluded.bid_cap_amount,
                post_id=excluded.post_id,
                parent_campaign_id=excluded.parent_campaign_id,
                creative_id=excluded.creative_id,
                in_learning_phase=excluded.in_learning_phase,
                weekly_conversion_events=excluded.weekly_conversion_events,
                last_budget_change_at=excluded.last_budget_change_at,
                targets_json=excluded.targets_json,
                metadata_json=excluded.metadata_json
            """,
            (
                e.id,
                e.platform.value,
                e.account_id,
                e.name,
                e.goal.value,
                e.role.value,
                e.status.value,
                e.daily_budget,
                e.currency,
                e.bid_strategy,
                e.bid_cap_amount,
                e.post_id,
                e.parent_campaign_id,
                e.creative_id,
                1 if e.in_learning_phase else 0,
                e.weekly_conversion_events,
                _dt_to_str(e.last_budget_change_at),
                e.targets.model_dump_json(),
                json.dumps(e.metadata),
            ),
        )
        self._conn.commit()

    def _row_to_entity(self, row: sqlite3.Row) -> CampaignEntity:
        return CampaignEntity(
            id=row["id"],
            platform=Platform(row["platform"]),
            account_id=row["account_id"],
            name=row["name"],
            goal=CampaignGoal(row["goal"]),
            role=CampaignRole(row["role"]),
            status=EntityStatus(row["status"]),
            daily_budget=row["daily_budget"],
            currency=row["currency"],
            bid_strategy=row["bid_strategy"],
            bid_cap_amount=row["bid_cap_amount"],
            post_id=row["post_id"],
            parent_campaign_id=row["parent_campaign_id"],
            creative_id=row["creative_id"],
            in_learning_phase=bool(row["in_learning_phase"]),
            weekly_conversion_events=row["weekly_conversion_events"],
            last_budget_change_at=_str_to_dt(row["last_budget_change_at"]),
            targets=GoalTarget.model_validate_json(row["targets_json"]),
            metadata=json.loads(row["metadata_json"]),
        )

    def get_entity(self, entity_id: str) -> Optional[CampaignEntity]:
        row = self._conn.execute("SELECT * FROM entities WHERE id = ?", (entity_id,)).fetchone()
        return self._row_to_entity(row) if row else None

    def list_entities(self, platform: Optional[Platform] = None) -> list[CampaignEntity]:
        if platform:
            rows = self._conn.execute(
                "SELECT * FROM entities WHERE platform = ? ORDER BY name", (platform.value,)
            ).fetchall()
        else:
            rows = self._conn.execute("SELECT * FROM entities ORDER BY platform, name").fetchall()
        return [self._row_to_entity(r) for r in rows]

    # --- Metrics ---
    def upsert_daily_metric(self, m: DailyMetric) -> None:
        self._conn.execute(
            """
            INSERT INTO daily_metrics (
                entity_id, platform, date, spend, impressions, reach,
                clicks, link_clicks, landing_page_views, video_3s_views,
                thruplays, likes, comments, shares, saves,
                leads, qualified_leads, purchases, revenue
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(entity_id, date) DO UPDATE SET
                platform=excluded.platform,
                spend=excluded.spend,
                impressions=excluded.impressions,
                reach=excluded.reach,
                clicks=excluded.clicks,
                link_clicks=excluded.link_clicks,
                landing_page_views=excluded.landing_page_views,
                video_3s_views=excluded.video_3s_views,
                thruplays=excluded.thruplays,
                likes=excluded.likes,
                comments=excluded.comments,
                shares=excluded.shares,
                saves=excluded.saves,
                leads=excluded.leads,
                qualified_leads=excluded.qualified_leads,
                purchases=excluded.purchases,
                revenue=excluded.revenue
            """,
            (
                m.entity_id,
                m.platform.value,
                m.date,
                m.spend,
                m.impressions,
                m.reach,
                m.clicks,
                m.link_clicks,
                m.landing_page_views,
                m.video_3s_views,
                m.thruplays,
                m.likes,
                m.comments,
                m.shares,
                m.saves,
                m.leads,
                m.qualified_leads,
                m.purchases,
                m.revenue,
            ),
        )
        self._conn.commit()

    def get_metrics(self, entity_id: str, limit_days: int = 30) -> list[DailyMetric]:
        rows = self._conn.execute(
            "SELECT * FROM daily_metrics WHERE entity_id = ? ORDER BY date DESC LIMIT ?",
            (entity_id, limit_days),
        ).fetchall()
        return [
            DailyMetric(
                entity_id=r["entity_id"],
                platform=Platform(r["platform"]),
                date=r["date"],
                spend=r["spend"],
                impressions=r["impressions"],
                reach=r["reach"],
                clicks=r["clicks"],
                link_clicks=r["link_clicks"],
                landing_page_views=r["landing_page_views"],
                video_3s_views=r["video_3s_views"],
                thruplays=r["thruplays"],
                likes=r["likes"],
                comments=r["comments"],
                shares=r["shares"],
                saves=r["saves"],
                leads=r["leads"],
                qualified_leads=r["qualified_leads"],
                purchases=r["purchases"],
                revenue=r["revenue"],
            )
            for r in rows
        ]

    # --- Creatives ---
    def upsert_creative(self, c: CreativeVariant) -> None:
        self._conn.execute(
            """
            INSERT INTO creative_variants (
                id, name, source_run, platform, goal, format, hook, angle,
                body_summary, cta, pain_point, post_id, status, score, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                name=excluded.name,
                status=excluded.status,
                post_id=excluded.post_id,
                score=excluded.score
            """,
            (
                c.id,
                c.name,
                c.source_run,
                c.platform.value,
                c.goal.value,
                c.format,
                c.hook,
                c.angle,
                c.body_summary,
                c.cta,
                c.pain_point,
                c.post_id,
                c.status,
                c.score,
                _dt_to_str(c.created_at),
            ),
        )
        self._conn.commit()

    def list_creatives(self) -> list[CreativeVariant]:
        rows = self._conn.execute(
            "SELECT * FROM creative_variants ORDER BY score DESC, created_at DESC"
        ).fetchall()
        return [
            CreativeVariant(
                id=r["id"],
                name=r["name"],
                source_run=r["source_run"],
                platform=Platform(r["platform"]),
                goal=CampaignGoal(r["goal"]),
                format=r["format"],
                hook=r["hook"],
                angle=r["angle"],
                body_summary=r["body_summary"],
                cta=r["cta"],
                pain_point=r["pain_point"],
                post_id=r["post_id"],
                status=r["status"],
                score=r["score"],
                created_at=_str_to_dt(r["created_at"]) or datetime.now(timezone.utc),
            )
            for r in rows
        ]

    # --- Conversion Events ---
    def record_conversion(self, evt: ConversionEvent, capi_dispatch: dict) -> None:
        self._conn.execute(
            """
            INSERT INTO conversion_events (
                event_id, event_name, event_time, source, campaign_id,
                lead_score, raw_value, vbb_value, currency,
                capi_dispatch_json, payload_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(event_id) DO UPDATE SET
                lead_score=excluded.lead_score,
                vbb_value=excluded.vbb_value,
                capi_dispatch_json=excluded.capi_dispatch_json
            """,
            (
                evt.event_id,
                evt.event_name,
                _dt_to_str(evt.event_time),
                evt.source,
                evt.campaign_id,
                evt.lead_score,
                evt.raw_value,
                evt.vbb_value,
                evt.currency,
                json.dumps(capi_dispatch),
                evt.model_dump_json(),
            ),
        )
        self._conn.commit()

    def list_conversions(self, limit: int = 50) -> list[dict]:
        rows = self._conn.execute(
            "SELECT * FROM conversion_events ORDER BY event_time DESC LIMIT ?", (limit,)
        ).fetchall()
        out = []
        for r in rows:
            out.append(
                {
                    "event_id": r["event_id"],
                    "event_name": r["event_name"],
                    "event_time": r["event_time"],
                    "source": r["source"],
                    "campaign_id": r["campaign_id"],
                    "lead_score": r["lead_score"],
                    "raw_value": r["raw_value"],
                    "vbb_value": r["vbb_value"],
                    "currency": r["currency"],
                    "capi_dispatch": json.loads(r["capi_dispatch_json"]),
                }
            )
        return out

    # --- Proposals ---
    def save_proposal(self, p: ActionProposal) -> None:
        self._conn.execute(
            """
            INSERT INTO proposals (
                id, entity_id, entity_name, platform, goal, action, status,
                confidence, reason, signals_json, current_budget, proposed_budget,
                current_status, proposed_status, cooldown_blocked,
                requires_human_approval, created_at, executed_at, rollback_snapshot_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                status=excluded.status,
                executed_at=excluded.executed_at,
                rollback_snapshot_json=excluded.rollback_snapshot_json
            """,
            (
                p.id,
                p.entity_id,
                p.entity_name,
                p.platform.value,
                p.goal.value,
                p.action.value,
                p.status.value,
                p.confidence,
                p.reason,
                json.dumps(p.signals),
                p.current_budget,
                p.proposed_budget,
                p.current_status.value,
                p.proposed_status.value,
                1 if p.cooldown_blocked else 0,
                1 if p.requires_human_approval else 0,
                _dt_to_str(p.created_at),
                _dt_to_str(p.executed_at),
                json.dumps(p.rollback_snapshot),
            ),
        )
        self._conn.commit()

    def _row_to_proposal(self, r: sqlite3.Row) -> ActionProposal:
        from growth_os.models import ActionType

        return ActionProposal(
            id=r["id"],
            entity_id=r["entity_id"],
            entity_name=r["entity_name"],
            platform=Platform(r["platform"]),
            goal=CampaignGoal(r["goal"]),
            action=ActionType(r["action"]),
            status=ProposalStatus(r["status"]),
            confidence=r["confidence"],
            reason=r["reason"],
            signals=json.loads(r["signals_json"]),
            current_budget=r["current_budget"],
            proposed_budget=r["proposed_budget"],
            current_status=EntityStatus(r["current_status"]),
            proposed_status=EntityStatus(r["proposed_status"]),
            cooldown_blocked=bool(r["cooldown_blocked"]),
            requires_human_approval=bool(r["requires_human_approval"]),
            created_at=_str_to_dt(r["created_at"]) or datetime.now(timezone.utc),
            executed_at=_str_to_dt(r["executed_at"]),
            rollback_snapshot=json.loads(r["rollback_snapshot_json"]),
        )

    def get_proposal(self, proposal_id: str) -> Optional[ActionProposal]:
        r = self._conn.execute("SELECT * FROM proposals WHERE id = ?", (proposal_id,)).fetchone()
        return self._row_to_proposal(r) if r else None

    def list_proposals(self, status: Optional[ProposalStatus] = None, limit: int = 100) -> list[ActionProposal]:
        if status:
            rows = self._conn.execute(
                "SELECT * FROM proposals WHERE status = ? ORDER BY created_at DESC LIMIT ?",
                (status.value, limit),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM proposals ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [self._row_to_proposal(r) for r in rows]

    def clear_pending_proposals(self) -> int:
        cur = self._conn.execute("DELETE FROM proposals WHERE status = 'pending'")
        self._conn.commit()
        return cur.rowcount

    # --- Audit Log ---
    def append_audit(self, entry: AuditLogEntry) -> None:
        self._conn.execute(
            """
            INSERT INTO audit_log (id, timestamp, actor, event_type, entity_id, proposal_id, details_json)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                entry.id,
                _dt_to_str(entry.timestamp),
                entry.actor,
                entry.event_type,
                entry.entity_id,
                entry.proposal_id,
                json.dumps(entry.details),
            ),
        )
        self._conn.commit()

    def list_audit(self, limit: int = 100) -> list[AuditLogEntry]:
        rows = self._conn.execute(
            "SELECT * FROM audit_log ORDER BY timestamp DESC LIMIT ?", (limit,)
        ).fetchall()
        return [
            AuditLogEntry(
                id=r["id"],
                timestamp=_str_to_dt(r["timestamp"]) or datetime.now(timezone.utc),
                actor=r["actor"],
                event_type=r["event_type"],
                entity_id=r["entity_id"],
                proposal_id=r["proposal_id"],
                details=json.loads(r["details_json"]),
            )
            for r in rows
        ]

    # --- Competitor Ads ---
    def upsert_competitor_ad(self, ad: dict) -> None:
        self._conn.execute(
            """
            INSERT INTO competitor_ads (
                id, advertiser_name, niche, format, platforms_json, start_date,
                days_running, is_active, hook_headline, body_text, cta_text,
                landing_url, winner_signal_score, compliance_passed,
                compliance_score, raw_json, ingested_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                days_running=excluded.days_running,
                is_active=excluded.is_active,
                winner_signal_score=excluded.winner_signal_score,
                compliance_passed=excluded.compliance_passed,
                compliance_score=excluded.compliance_score,
                raw_json=excluded.raw_json,
                ingested_at=excluded.ingested_at
            """,
            (
                ad["id"],
                ad["advertiser_name"],
                ad.get("niche", "Personal Loans"),
                ad.get("format", "unknown"),
                json.dumps(ad.get("platforms", [])),
                ad.get("start_date"),
                int(ad.get("days_running", 0)),
                1 if ad.get("is_active", True) else 0,
                ad.get("hook_headline", ""),
                ad.get("body_text", ""),
                ad.get("cta_text", ""),
                ad.get("landing_url", ""),
                float(ad.get("winner_signal_score", 0.0)),
                1 if ad.get("compliance_passed", True) else 0,
                int(ad.get("compliance_score", 100)),
                json.dumps(ad.get("raw", {})),
                ad.get("ingested_at") or datetime.now(timezone.utc).isoformat(),
            ),
        )
        self._conn.commit()

    def list_competitor_ads(self, limit: int = 50) -> list[dict]:
        rows = self._conn.execute(
            "SELECT * FROM competitor_ads ORDER BY winner_signal_score DESC, days_running DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [
            {
                "id": r["id"],
                "advertiser_name": r["advertiser_name"],
                "niche": r["niche"],
                "format": r["format"],
                "platforms": json.loads(r["platforms_json"]),
                "start_date": r["start_date"],
                "days_running": r["days_running"],
                "is_active": bool(r["is_active"]),
                "hook_headline": r["hook_headline"],
                "body_text": r["body_text"],
                "cta_text": r["cta_text"],
                "landing_url": r["landing_url"],
                "winner_signal_score": r["winner_signal_score"],
                "compliance_passed": bool(r["compliance_passed"]),
                "compliance_score": r["compliance_score"],
                "ingested_at": r["ingested_at"],
            }
            for r in rows
        ]

    def get_competitor_ad(self, ad_id: str) -> Optional[dict]:
        r = self._conn.execute("SELECT * FROM competitor_ads WHERE id = ?", (ad_id,)).fetchone()
        if not r:
            return None
        return {
            "id": r["id"],
            "advertiser_name": r["advertiser_name"],
            "niche": r["niche"],
            "format": r["format"],
            "platforms": json.loads(r["platforms_json"]),
            "start_date": r["start_date"],
            "days_running": r["days_running"],
            "is_active": bool(r["is_active"]),
            "hook_headline": r["hook_headline"],
            "body_text": r["body_text"],
            "cta_text": r["cta_text"],
            "landing_url": r["landing_url"],
            "winner_signal_score": r["winner_signal_score"],
            "compliance_passed": bool(r["compliance_passed"]),
            "compliance_score": r["compliance_score"],
            "ingested_at": r["ingested_at"],
        }

    def clear_workspace(self) -> None:
        """Reset all campaigns, metrics, proposals, creatives, competitor ads & conversions."""
        cur = self._conn.cursor()
        for table in (
            "entities",
            "daily_metrics",
            "proposals",
            "creative_variants",
            "competitor_ads",
            "conversion_events",
        ):
            cur.execute(f"DELETE FROM {table}")
        cur.execute("DELETE FROM settings WHERE key = 'active_roadmap'")
        self._conn.commit()
