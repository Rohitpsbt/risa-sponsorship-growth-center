# Deck ↔ app consistency checklist

**Slide 3 placeholder "[live app screenshot goes here]":** use `docs/screenshots/dashboard.png` (Dashboard, as of 15 Mar). Alternatives: `analyst-chat.png` (GOD mode, the copilot, explaining scale/change/stop) and `campaign-workspace.png` (decision log).

| Deck claim or threshold | Where it lives in the app | Status |
|---|---|---|
| Warm network: ≥ 2 intros a week → scale; < 2 for 3 weeks → change; never stop | Campaign health flags (Dashboard → Campaigns tab, Campaigns page) | ✅ Same thresholds |
| Early cash: PO raised ≤ 7 days; ≥ 70% / 40–70% / < 40% by week 8 | Dashboard → Cash tab ("PO within 7 days" plus the early-cash rule), "no PO after 7 days" suggestion | ✅ Needs collections recorded (or the simulated sample) |
| Cold machine: reply ≥ 5% and ≥ 2 proposals per 1,000 → scale; 3–5% → cut; < 3% or 0 by week 6 → stop | Health flags for cold email, LinkedIn and revival | ✅ Plus a **caution**: those channels meet "scale" but converted 0 proposals. Worth one line on the slide. |
| 14 days with no movement → escalate | Stalled deals (Pipeline tab, Deals board in red, per-owner suggestions) | ✅ |
| 50% of slots by week 8 | Pace chart (goal step line) and the "behind pace" suggestion (pro-rata) | ✅ Pace is pro-rata of the goal, a slightly stricter reading |
| "AI copilot explains: which signed deals have no PO after 7 days?" | Ask GOD mode. It uses `get_cash_status` | ✅ With collections recorded |
| "Monday review decides → task created & tracked → analytics update" | Record decision → review task → Actions board → evidence updates | ✅ |
| "Tested on last year: warm 24 vs cold 0" | Campaigns tab: all 24 confirmations came from warm, referral and inbound sources; cold email, LinkedIn and revival show 0 | ✅ Matches the data |
| "Deals that closed: 5 days vs stalled 33 days" | Not shown directly. The projection uses the related 90th-percentile time-in-stage | ⚠️ Fine to keep; the README explains the method |
| ₹ figures (₹1.13 Cr base, ₹1.78 Cr stretch) | Strategy for the *next* fest; the app runs on CampusFest 2025 data | ℹ️ Different scope, which is expected. Say on the slide that the app is the operating tool, calibrated on last year's data. |
