# CampusFest Sponsorship Growth Center

RISA Growth APM assignment, Challenge B (sponsorship growth), by Kartik Padiya.

**Live app:** https://risa-growth-center-five-beta.vercel.app

This is the command centre a festival sponsorship team would use to run the season. It has an analytics dashboard, a campaign and deal management tool, and an embedded AI growth analyst called **GOD mode**. All three work on the provided CampusFest 2025 sponsor dataset (and on any changed copy of it you upload).

![Dashboard](docs/screenshots/dashboard.png)

---

## 1. What's in the product

| Screen | What it answers | Highlights |
|---|---|---|
| **Dashboard** | How are we doing, what should I do now, and why? | Status sentence, 5 KPIs (confirmed vs goal, qualified vs goal, **cash collected**, open pipeline, projected at event), "Do next" suggestions with one-click **Add task**, due tasks, and deep-dive tabs (Pace, Funnel, Campaigns, Pipeline, Team, Cash, Budget). |
| **Actions** | What are we doing about it? | Suggested actions next to a To do / In progress / Done board. Each task re-checks its own evidence against live data (e.g. "4 of 5 stalled deals moved"). Suggestions can be snoozed or dismissed. |
| **Campaigns** | Which campaigns do we scale, change or stop? | Status, owner, dates, goals and budget, all editable. **Record decision** (scale / change / stop / keep) saves the reason with the data at that moment, then shows "in the N days since: +X confirmed". |
| **Deals** | Where is each sponsor? | Pipeline board with drag or "Move to…", confirmed value, lost reason, **Undo**, PO / invoice / payment recording, and a full deal history. |
| **GOD mode** (**Ask AI** button bottom-right, ⌘K anywhere) | Explain it, dig deeper, act on it | Grounded answers. Every number links to its source, and a badge says whether the answer is grounded, a judgement, or something the data can't answer. Tasks, deal moves and campaign changes are **proposed and only applied when you confirm**. |
| **Data panel** (sidebar) | Can I test with my own data? | Upload a changed workbook (`.xlsx` or a `.zip` of CSVs). It's validated and dry-run before you switch. Also: restore original, reset deal edits, load or remove a **demo workspace** (sample team tasks across To do / In progress / Done, three past campaign decisions and campaign goals; sample activity, not part of the dataset) and a simulated cash sample. |

**Guided tips:** the first time you open each screen, a 2–3 step tour explains what it does and points to **Ask AI / GOD mode**. The **?** button in the header replays it.

**As-of date** (top right): every number is recomputed as it stood at the end of that day (IST), with nothing from later dates leaking in. **View as** filters actions, tasks, campaigns and deals to one owner.

## 2. Data sources, and facts vs assumptions

| Item | Source | Type |
|---|---|---|
| Brands, contacts, campaigns, outreach, qualification, opportunities and history, activations, targets | `Sponsor Dataset.xlsx` (provided) | **Fact** |
| Campaign budgets and spend | `data/assumptions.json`. The dataset has no spend data; each line states its basis (e.g. LinkedIn Sales Navigator about ₹6,500 a month × 3). Spend accrues evenly over the days a campaign is active. | **Assumption**, tagged in the UI |
| Scale / change / stop thresholds | The strategy deck (slide 3), in `data/thresholds.json`, editable | **Team rule** |
| POs, invoices, payments ("cash collected") | Entered in the app. The dataset has **no payment data**, so the app shows "Not tracked" until something is recorded. An optional **simulated** sample (assumed lags) can be loaded and removed. | **Team-entered / Simulated**, tagged |
| Demo workspace: sample tasks, three past campaign decisions, campaign goals | Created by `Data → Load demo workspace`, so a first-time viewer sees a working board. Tagged `source='demo'` and removable in one click. | **Sample**, labelled in the Data panel |

Rules from the dataset's own notes that the app enforces:
- identical repeated IDs (import retries) are removed; 6 rows were dropped;
- history tables are full-state, so the app takes the **latest version on or before** the selected date and never sums versions;
- attempts, contacts, brands, qualified brands and confirmed deals are kept as different populations;
- confirmed value is **not** cash;
- an activation is an association, not causal uplift;
- targets are versioned (the launch plan was 40 / 20; the revised plan from 15 Mar is 55 / 28).

## 3. Key calculations

- **Outreach funnel** (attempts): attempts → reached the contact → replied → positive reply → meeting held. Each attempt counts at the **furthest step it reached**. Introductions and inbound forms arrive warm, so they count as reached without a "delivered" event.
- **Deal funnel:** deals by furthest stage reached. "Reached confirmed" includes deals later withdrawn, and the UI notes the difference.
- **Bottleneck:** the step with the lowest conversion, flagged only if it is below 100%.
- **Projection** (confirmed at event day) = confirmed so far + Σ over open deals of P(confirmed | deal reached its stage). Deals stuck longer than the 90th-percentile time that successful deals spent in that stage count as unlikely to close. Everything is learned only from data up to the as-of date. Backtest against the actual result (24 at event):

  | Projected on | Confirmed then | Time-aware (used) | Naive win-rate |
  |---|---|---|---|
  | 1 Mar | 10 | 14.1 | 27.7 |
  | 15 Mar | 17 | **21.5** | 41.3 |
  | 29 Mar | 22 | **24.6** | 45.6 |

  The naive method assumes every open deal eventually closes, so it overshoots. The time-aware method is accurate from mid-March, and runs low early because deals that don't exist yet aren't modelled.
- **Health flags** (deck rules):
  - Cold and revive channels: positive reply rate ≥ 5% **and** ≥ 2 proposals per 1,000 attempts → Scale; 3–5% → Change; < 3%, or no proposals by week 6 → Stop.
  - Warm network: ≥ 2 intros a week → Scale; under 2 for 3 weeks → Change; never Stop.
  - Inbound: Keep.
  - A team decision (stopped or paused) overrides the rule.
  - A **caution** is raised when the data contradicts the rule. For example, cold email, LinkedIn and revival meet the "scale" rule, but their 21 proposals produced **0** confirmed partnerships.
- **Cash:** collected = recorded payments. Collection rate = collected ÷ confirmed value. The deck's bet-2 rule, **"PO raised within 7 days"**: ≥ 70% Scale, 40–70% Change, < 40% by week 8 Stop. Suggestions fire for "no PO after 7 days" and for overdue invoices.
- **Suggestions:**
  - behind pace (against pro-rata of the goal);
  - no confirmations for 14 days;
  - stalled deals per owner (> 14 days in a stage);
  - campaigns to stop or review;
  - reversed partnerships;
  - decision reviews 14 days after a decision;
  - cash alerts.

**What the data shows** (CampusFest 2025):
- The event finished at 24 of 28 confirmed (85.7%), with ₹22.4 L of confirmed (reported) value.
- Confirmations stopped after 2 April.
- All 24 confirmations came from warm introductions, creator referrals and inbound forms.
- Cold email gets a 17% reply rate and converted 0 of its deals.
- Riya Kapoor owns 10 of the 26 deals still stalled.

## 4. Prioritisation framework

The strategy (deck, slide 2) ranks five bets by **ICE** (Impact × Confidence × Ease):

| Bet | ICE |
|---|---|
| Warm network | 540 |
| Early close + cash | 432 |
| Renew & revive | 224 |
| AI-first tech | 180 |
| Cold machine | 112 |

The product makes those bets measurable. The campaign health flags apply the slide 3 thresholds, the Cash tab tracks bet 2 ("PO within 7 days"), and Record decision plus decision reviews close the scale / change / stop loop.

## 5. GOD mode (the AI analyst): how it stays grounded

- **Architecture (adapted from MeMo, arXiv 2605.15156):** a planner LLM (Gemini) calls about 25 typed tools that compute from the live database, instead of a model that memorises facts. Answers stay correct when data changes, and calculations are exact. Tools cover the funnel, targets, pipeline, campaign health, projection, alerts, budgets, cash, tasks, campaign detail, recent changes, read-only SQL (as a last resort), and data limits.
- **Provenance:** after each answer, every number is matched to a tool result (or marked as calculated from cited numbers). Unmatched numbers are flagged orange. The badge is computed from this check, not by the model rating itself.
- **Uncertainty:** a `data_limits` tool lists what the data doesn't contain (bank receipts, actual spend, causal uplift, dates outside the data). For example, "How much cash is in the bank?" gets "not recorded: unknown, not zero".
- **Execution with confirmation:** `propose_task`, `propose_campaign_change` and `propose_deal_update` render cards. Nothing is written until the user clicks Confirm, and every change is logged.
- **Follow-ups and changed data:** the conversation history is kept. Each answer stores the data version it saw; if the data changes later, the answer offers **"re-run with current data"** and shows what changed (e.g. 24 → 25).
- **Free-tier resilience:** the chatbot rotates across 12 Gemini models × 2 API keys, with a per-call timeout and a 45-second deadline. When all are busy, a clear rate-limit card with a countdown is shown instead of an error.

## 6. Testing

| Suite | Result |
|---|---|
| `pytest` (metrics, analytics, actions, management, cash, upload, API) | **48 passed** on SQLite |
| Postgres (Supabase) smoke test in an isolated schema: same numbers as SQLite, writes, undo, decisions, cash, read-only SQL, upload and restore, version triggers | **26 / 26 passed** |
| Chatbot stress test, 3 scenarios (original, edited data, synthetic dataset), including traps, refusals, prompt injection, Hinglish, ambiguity, out-of-range dates, follow-ups | First run 17/23 (then quota ran out). Fixes: an empty-answer retry, the abstention checker, and SQL views that stop counting history versions. Reruns: **21/22**, then **8/8** on the remaining SQL and follow-up cases (`evals/`). |
| Live end-to-end (Playwright on the deployed URL) | Edit persists after reload, undo, decision → Stopped, cash sample, upload dry run, chatbot answers. **0 server errors.** |

Bugs found during testing and fixed included:
- a funnel step counting warm channels as "undelivered";
- a "biggest drop-off" label shown at 100% conversion;
- NaN breaking JSON;
- a cold-start race on serverless;
- a stale-response race when changing dates;
- an owner who owned deals but no brands, missing from the owners view;
- a misleading "back on pace" after the event.

## 7. Architecture and setup

```
web/ (React + Vite + Tailwind + Recharts) ──► api/index.py ──► server/api.py (FastAPI)
                                                     │
            app/metrics.py · app/analytics.py · app/manage.py · app/datasets.py · app/chat.py (Gemini)
                                                     │
                     app/db.py: SQLite (local) or Postgres / Supabase (DB_BACKEND=postgres)
                     + a local read mirror, so analytics reads stay fast over the network
```

**Run locally**
```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
cp .env.example .env            # add GEMINI_API_KEY (and optionally GEMINI_API_KEY_2)
.venv/bin/python app/ingest.py  # builds data/risa.db from the workbook
.venv/bin/uvicorn server.api:app --port 8000
cd web && npm ci && npm run dev # http://localhost:5173  (or: npm run build, then open :8000)
.venv/bin/python -m pytest -q tests
```

**Deploy** (as used here): Vercel (frontend plus a Python function in region `hnd1`) and Supabase Postgres (Tokyo, transaction pooler). Environment variables: `DB_BACKEND=postgres`, `DATABASE_URL`, `GEMINI_API_KEY`, `GEMINI_API_KEY_2`, `DB_POOL_MAX=2`. Load the data once with `DB_BACKEND=postgres python app/ingest.py`. Row-level security is on for every table, which closes Supabase's public Data API.

## 8. Tools used

- **Claude Code (Claude Opus):** pair programming for the code, tests, evals and this README. Every feature was verified with tests, screenshots and live checks.
- **Google Gemini API** (free tier, via Google AI Studio): the LLM behind GOD mode.
- **Vercel** (Hobby) and **Supabase** (Free).
- **Open-source libraries:** FastAPI, pandas, psycopg, React, Vite, Tailwind CSS, Recharts, react-markdown, lucide-react, Playwright (testing).

No templates were used; the UI and analytics were written for this brief.

## 9. Known limitations

- **Cash and budgets are not in the source data.** Cash is team-entered (with an optional simulated sample), and budgets are simulated assumptions. Both are tagged everywhere.
- **The projection doesn't model deals that haven't been created yet,** so it runs low early in the season (see the backtest).
- **Free Gemini tier:** about 20 requests per model per day per key. The app spreads load over 12 models × 2 keys, but heavy same-day use can still show the rate-limit card. A paid key removes this.
- **Serverless:** the first view of a date nobody has opened since the last data change takes about 2–6 s to compute; it's then cached for everyone. The first request after idle has a cold start of a few seconds.
- **No user accounts:** "View as" is a filter, not authentication. Anyone with the link can edit; use **Data → Restore original dataset** to reset.
- **Campaign owner and planned-date edits** apply to all dates (they aren't versioned like deal stages and campaign status).
