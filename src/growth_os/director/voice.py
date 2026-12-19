"""Conversational Voice Co-Pilot engine for WM Growth OS (works free offline + optional Gemini API)."""

from __future__ import annotations

import asyncio
import os
import re
from typing import Any

import requests

from growth_os.config import GrowthOSConfig
from growth_os.director.checkin import build_human_action_sheet
from growth_os.director.compliance import lint_ad_creative
from growth_os.director.roadmap import ScalePlanRequest, build_scale_roadmap
from growth_os.engine.health_score import evaluate_account_health
from growth_os.math_stats import aggregate_metrics
from growth_os.models import EntityStatus
from growth_os.store import GrowthStore


NEURAL_VOICES = {
    "en-IN": "en-IN-NeerjaNeural",
    "hi-IN": "hi-IN-SwaraNeural",
}


def synthesize_neural_speech(text: str, lang: str = "en-IN", voice: str | None = None) -> bytes:
    """Generate smooth neural MP3 audio via Microsoft Edge TTS (zero API key)."""
    import edge_tts

    chosen_lang = "hi-IN" if str(lang).lower().startswith("hi") else "en-IN"
    chosen_voice = voice or NEURAL_VOICES[chosen_lang]
    clean = re.sub(r"[*_`#]+", "", (text or "").strip())[:1200]
    if not clean:
        raise ValueError("Text is required for TTS synthesis.")

    async def _run() -> bytes:
        comm = edge_tts.Communicate(clean, chosen_voice, rate="+4%")
        chunks: list[bytes] = []
        async for chunk in comm.stream():
            if chunk.get("type") == "audio" and chunk.get("data"):
                chunks.append(chunk["data"])
        return b"".join(chunks)

    return asyncio.run(_run())


def _is_hindi(query: str, lang: str) -> bool:
    if str(lang).lower().startswith("hi"):
        return True
    return bool(re.search(r"[\u0900-\u097F]", query))


def _parse_indian_amount(text: str) -> float | None:
    """Parse amounts like '3 lakh', '3 लाख', '5L', '900000', '1.5 cr', '50k' from spoken text."""
    lower = text.lower().replace(",", "")
    m = re.search(r"(\d+(?:\.\d+)?)\s*(lakh|lakhs|lac|lacs|लाख|l\b|cr|crore|crores|करोड़|k\b|thousand|हजार)", lower)
    if m:
        val = float(m.group(1))
        unit = m.group(2)
        if unit.startswith("cr") or unit == "करोड़":
            return val * 10_000_000
        if unit.startswith("l") or unit == "लाख":
            return val * 100_000
        return val * 1_000
    m2 = re.search(r"(?:budget|बजट|spend|खर्च|rs\.?|inr|₹)\s*(?:of|is|का)?\s*(\d{4,9}(?:\.\d+)?)", lower)
    if m2:
        return float(m2.group(1))
    return None


def _parse_cpl(text: str) -> float | None:
    m = re.search(r"(?:cpl|cost per lead)\s*(?:of|at|is)?\s*(?:rs\.?|inr|₹)?\s*(\d+(?:\.\d+)?)", text.lower())
    if m:
        return float(m.group(1))
    m2 = re.search(r"(?:rs\.?|inr|₹)?\s*(\d+(?:\.\d+)?)\s*(?:cpl|per lead)", text.lower())
    if m2:
        return float(m2.group(1))
    return None


def _call_gemini_optional(question: str, context_summary: str, lang: str = "en-IN") -> str | None:
    """Use Gemini REST API only if GEMINI_API_KEY is configured in environment."""
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        return None
    model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip() or "gemini-2.5-flash"
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    lang_hint = "Reply in natural spoken Hindi (Devanagari script)." if lang == "hi-IN" else "Reply in natural spoken Indian English."
    prompt = (
        "You are WM Growth OS Voice Co-Pilot for a paid-media agency (Meta IG/FB, YouTube/Google Demand Gen, LinkedIn). "
        f"{lang_hint} Keep replies to 2–3 crisp spoken sentences using ONLY exact numbers from the live snapshot below.\n\n"
        f"LIVE SNAPSHOT:\n{context_summary}\n\n"
        f"USER QUESTION: {question}"
    )
    try:
        resp = requests.post(
            url,
            params={"key": api_key},
            json={"contents": [{"parts": [{"text": prompt}]}]},
            timeout=12,
        )
        if resp.status_code != 200:
            return None
        data = resp.json()
        return str(data["candidates"][0]["content"]["parts"][0]["text"]).strip()
    except Exception:
        return None


def _get_active_roadmap(store: GrowthStore, config: GrowthOSConfig) -> tuple[ScalePlanRequest, dict[str, Any]]:
    saved = store.get_setting("active_roadmap")
    req = ScalePlanRequest.model_validate_json(saved) if saved else ScalePlanRequest(currency=config.currency)
    return req, build_scale_roadmap(req)


def _snapshot_metrics(store: GrowthStore, config: GrowthOSConfig) -> dict[str, Any]:
    entities = store.list_entities()
    spend_7d = 0.0
    leads_7d = 0
    qleads_7d = 0
    active_budget = 0.0
    for e in entities:
        m7 = aggregate_metrics(e.id, store.get_metrics(e.id, limit_days=30), 7)
        spend_7d += m7.spend
        leads_7d += m7.leads
        qleads_7d += m7.qualified_leads
        if e.status == EntityStatus.ACTIVE:
            active_budget += e.daily_budget
    return {
        "active_entities": sum(1 for e in entities if e.status == EntityStatus.ACTIVE),
        "total_entities": len(entities),
        "active_daily_budget": round(active_budget, 2),
        "spend_7d": round(spend_7d, 2),
        "leads_7d": leads_7d,
        "qualified_leads_7d": qleads_7d,
        "blended_cpl_7d": round(spend_7d / leads_7d, 1) if leads_7d > 0 else None,
        "currency": config.currency,
    }


def answer_voice_query(store: GrowthStore, config: GrowthOSConfig, text: str, lang: str = "en-IN") -> dict[str, Any]:
    """Process a spoken or typed command in English or Hindi against live Growth OS state."""
    query = (text or "").strip()
    lower = query.lower()
    hi = _is_hindi(query, lang)
    resp_lang = "hi-IN" if hi else "en-IN"
    voice_name = NEURAL_VOICES[resp_lang]

    if not query:
        msg = (
            "माइक दबाकर पूछें: आज क्या करना है, हमारा हेल्थ स्कोर क्या है, या 3 लाख का बजट प्लान करो।"
            if hi
            else "Tap the mic and ask for today's actions, your health score, or say plan a 3 lakh budget at 45 CPL."
        )
        return {
            "reply": msg,
            "lang": resp_lang,
            "voice": voice_name,
            "action": None,
            "mode": "deterministic",
            "gemini_enabled": bool(os.getenv("GEMINI_API_KEY", "").strip()),
        }

    # 1. Compliance check command
    if any(k in lower for k in ("compliance", "lint", "policy check", "rbi check", "banned", "कॉप्लायंस", "पॉलिसी", "नियम")):
        snippet = re.sub(r"^(?:check|lint|run)?\s*(?:compliance|policy check|rbi check)\s*(?:for|on)?\s*", "", query, flags=re.I).strip() or query
        rep = lint_ad_creative(snippet, niche="Personal Loans")
        if rep.passed:
            note = rep.checklist[0] if rep.checklist else "India loan ad rules"
            reply = f"यह कॉपी पॉलिसी के अनुसार ठीक लग रही है।" if hi else f"Copy looks compliant. Remember: {note}"
        else:
            blockers = "; ".join(i.rule for i in rep.issues[:2])
            reply = (
                f"सावधान: पॉलिसी ब्लॉक मिला है ({blockers})। डिस्ट्रेस या पे-डे लोन जैसे शब्द हटाएं और APR व 6 से 60 महीने की अवधि लिखें।"
                if hi
                else f"Compliance blocker detected: {blockers}. Remove distress or payday language and state APR plus 6 to 60 month tenure."
            )
        return {
            "reply": reply,
            "lang": resp_lang,
            "voice": voice_name,
            "action": {"type": "open_tab", "tab": "creatives"},
            "mode": "deterministic",
            "gemini_enabled": bool(os.getenv("GEMINI_API_KEY", "").strip()),
        }

    # 2. Budget-first planning command (updates roadmap live!)
    parsed_budget = _parse_indian_amount(query)
    if parsed_budget and any(k in lower for k in ("budget", "plan", "split", "allocate", "meta", "google", "spend", "बजट", "प्लान", "योजना", "मेटा", "गूगल", "खर्च")):
        req, _ = _get_active_roadmap(store, config)
        parsed_cpl = _parse_cpl(query)
        updated_req = req.model_copy(
            update={
                "client_total_ad_budget": parsed_budget,
                "target_monthly_disbursals": None,
                "target_cpl": parsed_cpl or req.target_cpl or 45.0,
            }
        )
        store.set_setting("active_roadmap", updated_req.model_dump_json())
        rm = build_scale_roadmap(updated_req)
        mp = rm["media_plan"]
        cs = mp["channel_split"]
        u = rm["unit_economics"]
        cur = config.currency
        if hi:
            parts = [
                f"{int(mp['platform_ad_spend_monthly']):,} रुपये के मासिक एड बजट और {u['required_blended_cpl']:.0f} रुपये सीपीएल पर लगभग {u['target_monthly_leads']:,} लीड्स की उम्मीद है।"
            ]
            ch_parts = [f"मेटा पर {cs['meta_ig_fb']['pct']}% ({int(cs['meta_ig_fb']['monthly']):,} रुपये)"]
            if cs["youtube_google_demand_gen"]["pct"] > 0:
                ch_parts.append(f"यूट्यूब पर {cs['youtube_google_demand_gen']['pct']}% ({int(cs['youtube_google_demand_gen']['monthly']):,} रुपये)")
            if cs["linkedin"]["pct"] > 0:
                ch_parts.append(f"लिंक्डइन पर {cs['linkedin']['pct']}% ({int(cs['linkedin']['monthly']):,} रुपये)")
            parts.append("एड खर्च बांटें: " + ", ".join(ch_parts) + "।")
            parts.append(
                f"क्रिएटिव एसेट्स के लिए अलग से {int(mp['creative_asset_budget_monthly']):,} रुपये ({mp['creative_production_pct']:.0f}%) रखें, जिससे {mp['asset_plan']['monthly_assets_needed']} एसेट्स बनेंगे।"
            )
            reply_text = " ".join(parts)
        else:
            parts = [
                f"For a {cur} {int(mp['platform_ad_spend_monthly']):,} monthly ad budget at {cur} {u['required_blended_cpl']:.0f} CPL, expect about {u['target_monthly_leads']:,} leads."
            ]
            ch_parts = [f"{cs['meta_ig_fb']['pct']}% ({cur} {int(cs['meta_ig_fb']['monthly']):,}) on Meta"]
            if cs["youtube_google_demand_gen"]["pct"] > 0:
                ch_parts.append(f"{cs['youtube_google_demand_gen']['pct']}% ({cur} {int(cs['youtube_google_demand_gen']['monthly']):,}) on YouTube")
            if cs["linkedin"]["pct"] > 0:
                ch_parts.append(f"{cs['linkedin']['pct']}% ({cur} {int(cs['linkedin']['monthly']):,}) on LinkedIn")
            parts.append("Split ad spend " + ", ".join(ch_parts) + ".")
            parts.append(
                f"Budget {cur} {int(mp['creative_asset_budget_monthly']):,} ({mp['creative_production_pct']:.0f}%) separately for {mp['asset_plan']['monthly_assets_needed']} creative assets."
            )
            reply_text = " ".join(parts)
        return {
            "reply": reply_text,
            "lang": resp_lang,
            "voice": voice_name,
            "action": {"type": "roadmap_updated", "tab": "roadmap", "roadmap": rm},
            "mode": "deterministic",
            "gemini_enabled": bool(os.getenv("GEMINI_API_KEY", "").strip()),
        }

    # 3. Direct tab navigation commands
    nav_map = [
        (("plan", "roadmap", "target", "tab 1", "step 1", "टैब 1", "प्लान"), "roadmap", "स्टेप 1 प्लान और टारगेट्स खोल रहा हूँ।" if hi else "Opening Step 1: Plan and Targets."),
        (("creative", "hook", "script", "setup", "tab 2", "step 2", "टैब 2", "क्रिएटिव"), "creatives", "स्टेप 2 क्रिएटिव्स और सेटअप खोल रहा हूँ।" if hi else "Opening Step 2: Creatives and Setup."),
        (("check in", "check-in", "csv", "upload", "log today", "tab 3", "step 3", "टैब 3", "चेक इन"), "checkin", "स्टेप 3 डेली चेक-इन और सीएसवी खोल रहा हूँ।" if hi else "Opening Step 3: Daily Check-In and CSV."),
        (("director", "brief", "today", "what should i do", "action", "tab 4", "step 4", "टैब 4", "डायरेक्टर"), "director", None),
        (("campaign", "fatigue", "tab 5", "टैब 5", "कैंपेन"), "campaigns", "टैब 5 कैंपेन और फटीग खोल रहा हूँ।" if hi else "Opening Tab 5: Campaigns and Fatigue."),
        (("competitor", "spy", "mcp", "tab 6", "टैब 6", "कॉम्पिटिटर"), "intel", "टैब 6 कॉम्पिटिटर स्पाई और एमसीपी खोल रहा हूँ।" if hi else "Opening Tab 6: Competitor Spy and Read-Only MCP."),
        (("capi", "audit", "attribution", "disbursal", "tab 7", "टैब 7", "ऑडिट"), "attribution", "टैब 7 एट्रिब्यूशन और ऑडिट खोल रहा हूँ।" if hi else "Opening Tab 7: CAPI, Disbursals and Audit."),
    ]
    for keywords, tab, nav_msg in nav_map:
        if any(k in lower for k in keywords) and any(v in lower for v in ("open", "go to", "show", "switch", "tab", "step", "खोलो", "दिखाओ", "टैब")):
            if nav_msg:
                return {
                    "reply": nav_msg,
                    "lang": resp_lang,
                    "voice": voice_name,
                    "action": {"type": "open_tab", "tab": tab},
                    "mode": "deterministic",
                    "gemini_enabled": bool(os.getenv("GEMINI_API_KEY", "").strip()),
                }

    # 4. Asset / creative budget question
    if any(k in lower for k in ("asset", "creative budget", "production", "shoot", "how many video", "how many reel", "एसेट", "वीडियो", "रील", "शूट", "क्रिएटिव बजट")):
        _, rm = _get_active_roadmap(store, config)
        mp = rm["media_plan"]
        ap = mp["asset_plan"]
        cur = config.currency
        if hi:
            reply_text = (
                f"{int(mp['platform_ad_spend_monthly']):,} रुपये के मासिक एड बजट पर क्रिएटिव प्रोडक्शन के लिए अलग से "
                f"{int(mp['creative_asset_budget_monthly']):,} रुपये ({mp['creative_production_pct']:.0f}%) रखें। "
                f"इसमें करीब {ap['monthly_assets_needed']} एसेट्स बनेंगे: {ap['mix']['ugc_reels_9_16']} यूजीसी रील्स, "
                f"{ap['mix']['screen_demos_and_yt']} डेमो या यूट्यूब वीडियो, और {ap['mix']['static_proof_and_carousels']} स्टैटिक या कैरोसेल।"
            )
        else:
            reply_text = (
                f"On {cur} {int(mp['platform_ad_spend_monthly']):,} monthly ad spend, set aside {cur} {int(mp['creative_asset_budget_monthly']):,} "
                f"({mp['creative_production_pct']:.0f}%) separately for creative production. That covers roughly {ap['monthly_assets_needed']} assets "
                f"at {cur} {int(ap['target_cost_per_asset']):,} each: {ap['mix']['ugc_reels_9_16']} UGC reels, "
                f"{ap['mix']['screen_demos_and_yt']} demos or YouTube cuts, and {ap['mix']['static_proof_and_carousels']} statics or carousels."
            )
        return {
            "reply": reply_text,
            "lang": resp_lang,
            "voice": voice_name,
            "action": {"type": "open_tab", "tab": "roadmap"},
            "mode": "deterministic",
            "gemini_enabled": bool(os.getenv("GEMINI_API_KEY", "").strip()),
        }

    # 5. Today's Director Brief / What should I do
    if any(k in lower for k in ("what should i do", "today", "brief", "action", "scale", "pause", "cooldown", "आज", "क्या करना", "ब्रीफ", "स्केल", "पॉज")):
        dir_sheet = build_human_action_sheet(store)
        do_now = dir_sheet.get("do_now") or []
        dnt = dir_sheet.get("do_not_touch") or []
        if not do_now and not dnt:
            reply = (
                "अभी कोई सक्रिय कैंपेन नहीं है। शुरू करने के लिए कहें 3 लाख का बजट प्लान करो।"
                if hi
                else "No active campaigns yet. Say plan a 3 lakh budget at 45 CPL or load the Mintokredit demo to start."
            )
        else:
            top_items = [f"{i.get('action_label') or i.get('action')} on {i.get('campaign_name')}" for i in do_now[:3]]
            if hi:
                reply = f"आज आपके पास {len(do_now)} एक्शन हैं और {len(dnt)} कैंपेन 48 घंटे के कूलडाउन में हैं।"
                if top_items:
                    reply += " मुख्य एक्शन: " + "; ".join(top_items) + "।"
            else:
                reply = f"You have {len(do_now)} actions today and {len(dnt)} campaigns locked in cooldown."
                if top_items:
                    reply += " Top actions: " + "; ".join(top_items) + "."
        return {
            "reply": reply,
            "lang": resp_lang,
            "voice": voice_name,
            "action": {"type": "open_tab", "tab": "director"},
            "mode": "deterministic",
            "gemini_enabled": bool(os.getenv("GEMINI_API_KEY", "").strip()),
        }

    # 6. Health score / KPIs / CPL / Leads summary
    if any(k in lower for k in ("health", "cpl", "lead", "spend", "score", "status", "summary", "how are we doing", "performance", "हेल्थ", "स्कोर", "लीड", "सीपीएल", "रिपोर्ट", "कैसा चल")):
        snap = _snapshot_metrics(store, config)
        hs = evaluate_account_health(store, config)
        if hi:
            hs_txt = f"100 में से {hs.get('health_score'):.1f}" if hs.get("health_score") is not None else "डेटा का इंतज़ार है"
            cpl_txt = f"{snap['blended_cpl_7d']:.1f} रुपये" if snap["blended_cpl_7d"] is not None else "अभी उपलब्ध नहीं है"
            reply_text = (
                f"अकाउंट हेल्थ स्कोर {hs_txt} है और {snap['active_entities']} कैंपेन चालू हैं। "
                f"पिछले 7 दिनों में {snap['spend_7d']:,.0f} रुपये खर्च हुए, जिससे {snap['leads_7d']:,} लीड्स "
                f"({snap['qualified_leads_7d']:,} क्वालिफाइड) मिलीं और औसत सीपीएल {cpl_txt} रहा।"
            )
        else:
            hs_txt = f"{hs.get('health_score'):.1f} out of 100" if hs.get("health_score") is not None else "pending data"
            cpl_txt = f"{snap['currency']} {snap['blended_cpl_7d']:.1f}" if snap["blended_cpl_7d"] is not None else "not available yet"
            reply_text = (
                f"Account health is {hs_txt} with {snap['active_entities']} active campaigns. "
                f"Over the last 7 days you spent {snap['currency']} {snap['spend_7d']:,.0f}, generating {snap['leads_7d']:,} leads "
                f"({snap['qualified_leads_7d']:,} qualified) at a blended CPL of {cpl_txt}."
            )
        return {
            "reply": reply_text,
            "lang": resp_lang,
            "voice": voice_name,
            "action": None,
            "mode": "deterministic",
            "gemini_enabled": bool(os.getenv("GEMINI_API_KEY", "").strip()),
        }

    # 7. Optional Gemini fallback for open-ended questions when GEMINI_API_KEY is set
    snap = _snapshot_metrics(store, config)
    hs = evaluate_account_health(store, config)
    dir_sheet = build_human_action_sheet(store)
    _, rm = _get_active_roadmap(store, config)
    ctx = (
        f"7d spend={snap['spend_7d']} {snap['currency']}, leads={snap['leads_7d']}, qualified={snap['qualified_leads_7d']}, "
        f"blended_cpl={snap['blended_cpl_7d']}, health_score={hs.get('health_score')}, "
        f"do_now_count={len(dir_sheet.get('do_now') or [])}, cooldown_count={len(dir_sheet.get('do_not_touch') or [])}, "
        f"roadmap_ad_spend={rm['media_plan']['platform_ad_spend_monthly']}, creative_budget={rm['media_plan']['creative_asset_budget_monthly']}, "
        f"channel_split={rm['media_plan']['channel_split']}."
    )
    gemini_reply = _call_gemini_optional(query, ctx, lang=resp_lang)
    if gemini_reply:
        return {
            "reply": gemini_reply,
            "lang": resp_lang,
            "voice": voice_name,
            "action": None,
            "mode": "gemini",
            "gemini_enabled": True,
        }

    fallback_msg = (
        "आप पूछ सकते हैं: आज क्या करना है, हेल्थ स्कोर और सीपीएल बताओ, या 3 लाख का बजट प्लान करो।"
        if hi
        else "I can answer live metrics, read today's Director Brief, check ad compliance, switch tabs, "
             "or plan budgets—for example, say 'Plan a 3 lakh budget at 45 CPL' or 'What should I do today?'"
    )
    return {
        "reply": fallback_msg,
        "lang": resp_lang,
        "voice": voice_name,
        "action": None,
        "mode": "deterministic",
        "gemini_enabled": bool(os.getenv("GEMINI_API_KEY", "").strip()),
    }
