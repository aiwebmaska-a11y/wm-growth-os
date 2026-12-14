# WM Growth OS — Campaign Scaling, Attribution & Creative Control Plane

State-of-the-art multi-platform paid campaign scaling system supporting **Meta Ads, Google Ads (Search/YouTube/PMax), LinkedIn Ads, and TikTok Ads** across all 5 core goals (**Awareness, Engagement, Traffic/CTR, Leads/CPL, Revenue/ROAS**).

## Architecture
1. **Signal & Attribution Layer (`growth_os.attribution`)**
   - SHA-256 PII normalization per Meta CAPI & Google Enhanced Conversions specs.
   - Lead Quality Scoring (`0–100`) & **Value-Based Bidding (VBB)** multiplier.
   - Webhook receivers (`/webhooks/lead`, `/webhooks/stripe`, `/webhooks/razorpay`) with HMAC signature verification and server-side forwarders for Meta CAPI, GA4 Measurement Protocol, LinkedIn CAPI, and TikTok Events API.
2. **Smooth Scaling, Cooldown & Guardrail Engine (`growth_os.engine`)**
   - Pure-Python **Bayesian Beta-Binomial & Gamma-Poisson** confidence scoring so winners/bleeders aren't judged on noisy small samples.
   - Smooth vertical scaling (**+15% to +20%** per step) gated by configurable **48h cooldowns** to prevent learning-phase resets.
   - Leading-indicator **Creative Fatigue Detector** (3s Hook Rate, CTR slope, Frequency ceiling, CPM inflation) flagging decay before CPL spikes.
   - Testing → Scaling **Winner Promotion** preserving Post IDs / social proof.
3. **Human-in-the-Loop Ledger & Autonomous Guardrails (`growth_os.executor`)**
   - Default `approval` mode with 1-click **Approve & Execute**, **Reject**, and **Rollback** (using exact pre-execution snapshots).
   - Toggleable `autonomous` mode constrained by hard daily account caps & step ceilings.
4. **Creative-to-Campaign Pipeline (`growth_os.creative`)**
   - Directly imports `content-intel` runs (`full_result.json`) into 3:2:2 modular `Hook × Angle × CTA` matrices and Testing/Scaling campaign blueprints.

## Quick Start
```bash
cd "/Users/webmaska/Desktop/WM Automation/growth-os"
.venv/bin/wm-growth seed-demo
.venv/bin/wm-growth evaluate
.venv/bin/wm-growth ui --port 8787
```
Or double-click `Start Growth OS.command` in `WM Automation/`.
