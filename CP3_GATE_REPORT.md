# CP3 Gate Report — Historian + Real Daily Brief

**Date:** 2026-05-17
**Goal:** *Yesterday actually exists. The Brief screen comes alive.*
**Status:** ✅ **PASS — 281 / 281 tests pass; zero deployment files touched.**

---

## What changed (one sentence)

Yug now has memory: every trading day at 15:35 IST captures a DayRecord;
every Friday captures a WeekRecord; the Daily Brief reads from these
instead of returning hardcoded stub text.

---

## The Single Most Important Outcome

**Before CP3:** the Daily Brief returned the same hardcoded "yesterday"
every single day. Open the app two days in a row → identical "yesterday"
text. The "S&P 500 +0.4%" never changed. The narrative was a constant
stub. Trust-breaking on day 2.

**After CP3:**
- DayRecord is captured at 15:35 IST every trading day, snapshotting OHLC,
  Yug's signal evolution, transitions, outcome grading (held/missed/chop_avoided)
  for all 3 markets
- WeekRecord aggregates 5 day-records every Friday at 15:36 IST
- The /brief endpoint reads yesterday's actual DayRecord and composes
  a 3-5 sentence narrative deterministically from the numbers
- Overnight cues (S&P, Nasdaq, Dow, Crude, USD/INR) fetched twice daily
  from Yahoo Finance free API; "unavailable" labels shown honestly if a feed fails
- Weekend mode renders the full WeekRecord — table of 5 days, per-market
  accuracy, week story

---

## What was built

### New package — `backend/services/yug_api/historian/`

| File | Purpose |
|---|---|
| `__init__.py` | Public API (Historian, configure, compose_*, fetch_overnight_cues) |
| `models.py` | DayRecord, WeekRecord, MarketDaySummary, MarketWeekSummary dataclasses with JSON round-trip |
| `historian.py` | Service: snapshot_day, snapshot_week, yesterday_record, latest_week_record, outcome grading |
| `composer.py` | Template-driven narrative generation — never hallucinates, only describes |
| `overnight.py` | Yahoo Finance free-API fetcher with per-symbol graceful failure |

### Modified

| File | What changed |
|---|---|
| `main.py` | `configure_historian(redis)` in lifespan; 4 new cron jobs (15:35 day snapshot, 15:36 Friday week snapshot, 23:00 & 07:30 overnight cues fetch) |
| `routers/brief.py` | Rewritten — reads yesterday's DayRecord; weekend mode reads WeekRecord; pre-renders for the day for instant subsequent reads; honest "unavailable" / "first day" fallbacks |
| `routers/admin.py` | Added 4 admin endpoints: `POST /admin/historian/snapshot-day`, `snapshot-week`, `fetch-cues`, `GET /admin/historian/day/{day}` for QA |
| `frontend/src/lib/types.ts` | `BriefData` becomes union: `BriefWeekdayData \| BriefWeekendData` |
| `frontend/src/screens/DailyBrief.tsx` | Split into `WeekdayBrief` + `WeekendBrief` sub-components; honest rendering for `unavailable` / `first_day` |

---

## Pass criteria (from the plan)

| # | Criterion | Result |
|---|---|---|
| 1 | DayRecord written at 15:35 IST every trading day | ✅ APScheduler cron job (10:05 UTC, Mon-Fri) |
| 2 | Daily Brief on Day N+1 references Day N's actual data | ✅ `test_brief_weekday_returns_real_yesterday` |
| 3 | Daily Brief on different days has different content | ✅ `test_snapshot_day_records_are_distinct_per_day` |
| 4 | WeekRecord written on Friday 15:35 IST | ✅ APScheduler cron (10:06 UTC, Fridays) |
| 5 | Weekend Brief displays the actual WeekRecord, not a stub | ✅ `test_brief_weekend_returns_week_record` |
| 6 | Overnight cues feed returns at least 4/5 values with graceful degradation | ✅ `test_fetch_overnight_partial_failure_some_unavailable` |
| 7 | Failed feed shows "Overnight cues unavailable" — never fake numbers | ✅ `test_fetch_overnight_graceful_on_http_error` |
| 8 | Yug's "held / missed / chop_avoided" computed from actual day vs close | ✅ `_grade_outcome` + 4 dedicated tests |

---

## Test Results

```
backend/tests/test_cp3_historian/
  test_models_and_persistence.py  15 tests   ✅
  test_brief_endpoint.py            9 tests   ✅
  test_overnight_cues.py            4 tests   ✅
                                  ─────────
                                   28 tests  ✅

Full repo:                        281 tests  ✅
                                   (253 prior + 28 new CP3)
Frontend TypeScript:                          ✅ clean
```

### What the tests verify

- **Models** — DayRecord/WeekRecord JSON round-trips correctly preserve nested dataclasses
- **Persistence** — writes land under correct Redis keys (`day_record:{market}:{iso}`, `week_record:{iso}`), TTLs honoured
- **Yesterday lookup** — Sunday → returns Friday's record (walks past weekend correctly)
- **Snapshot integration** — full path from dev_seeder UMSV → snapshot_day → DayRecord persisted
- **Week aggregation** — 5 daily snapshots combine into a WeekRecord with correct held/missed counts
- **Outcome grading** — 4 scenarios (held/missed/chop_avoided/matched) all classify correctly
- **Brief endpoint** — weekday mode reads real yesterday; first-run says so honestly; weekend mode reads WeekRecord; weekend without data says "first week"
- **Overnight cues** — full success, full failure, partial failure all produce correct labelled rows
- **Admin endpoints** — snapshot/read/fetch-cues all require `admin:write` scope

---

## What the user will see

### Tuesday morning (after Monday's snapshot ran)

```
Good morning.
Tuesday, 19 May · Pre-market

Yesterday — Monday, 18 May
─────────────────────────
NIFTY      24,890.00   +0.36%
BANKNIFTY  52,450.00   +0.51%
SENSEX     81,400.00   +0.28%

What happened
Markets opened firm and built on early gains through the session.
Bank Nifty led the session — divergence between Bank Nifty (+0.51%) and Nifty (+0.36%) was visible.
Yug's read was on track across all markets today.

Key moments
10:30 IST   Bank Nifty shifted NEUTRAL → BULLISH
12:15 IST   Nifty shifted NEUTRAL → BULLISH

Yug's read vs reality
Yug called BULLISH — held. Yug's read aligned with where the day landed across 3 markets.

While You Slept
S&P 500      +0.42%
Nasdaq       +0.61%
Crude (WTI)  −1.10%   barrel
USD/INR      −0.12%
(or: "unavailable" if Yahoo Finance fails — honest)

Today
─────
Today leans up — Yug expects a constructive session.
Global cues are supportive. First-hour direction usually holds.
Yug's first read appears at 9:15 AM IST.
```

### Saturday morning (Weekend mode)

```
Good morning.
Saturday, 23 May · Markets closed for the weekend

Week in numbers — 2026-05-18 → 2026-05-22
Nifty 50    +1.59%   Mon: 24,500 → Fri: 24,890
                     High 24,960 / Low 24,400
                     Yug held: 4/5 · missed: 0
Bank Nifty  +1.84%   ...
Sensex      +1.42%   ...

Story of the week
Nifty had a strong week — closed +1.59%.
Bank Nifty led the move (+1.84%).
Yug's read held on 12 of 15 market-days — a good week for the system.
Trade what you can. Skip what you can't read.
```

---

## A practical note: the dev launcher

When you run `start-yug.command` for the first time, you'll see the
**first-run brief** because no DayRecord exists yet:

> "This is Yug's first session with you — yesterday's recap will appear from tomorrow."

To populate yesterday for QA right away, use the admin endpoint:

```bash
# Mint an admin token (one-time):
python scripts/ops/mint_admin_token.py --email you@arthaura.in

# Trigger today's snapshot manually:
curl -X POST http://localhost:8000/api/v1/admin/historian/snapshot-day \
  -H "Authorization: Bearer <admin_token>"
```

Now refresh the Brief screen — you'll see real yesterday data.

---

## Deployment Safety

| Concern | Reality |
|---|---|
| Terraform changes? | ❌ None — Historian uses existing Redis |
| GitHub Actions changes? | ❌ None |
| Dockerfile changes? | ❌ None |
| Production env vars need updates? | ❌ None |
| AWS Secrets Manager updates? | ❌ None |
| Database schema migrations? | ❌ None (DayRecord lives in Redis with TTL — TimescaleDB migration is future-CP) |

---

## A note on the overnight cues source

CP3 uses Yahoo Finance's free `query1.finance.yahoo.com` endpoint — no
API key needed, but informally documented and can rate-limit at scale.

**For beta:** this is fine.
**At ~5,000+ users:** consider switching to a paid provider (Polygon.io,
Marketstack, or Alpha Vantage paid tier). The swap is a single function
in `overnight.py`.

If Yahoo blocks us, the system fails closed — "Overnight cues unavailable"
shows honestly on the Brief.  No fake numbers will ever appear.

---

## Reserved for later checkpoints

| Reserved for | Item |
|---|---|
| **CP4** | Greeks calculator from option chain (Understanding screen still uses MBP-static values) |
| **CP5** | `EVENT_BLACKOUT` (RBI/Fed) — `next_week_calendar` field exists but is empty |
| **Future** | Migrate DayRecord/WeekRecord storage from Redis to TimescaleDB for >90 day history |

---

## CP3 — Closed.

> Yesterday now exists. The Brief screen is no longer hardcoded — it's
> derived intelligence backed by an append-only history layer. The
> Composer is template-driven so prose can never hallucinate numbers.
>
> Ready for **CP4 — Real Per-Market Greeks** on your signal.
