# CP2 Gate Report — Per-Market Identity (MBP)

**Date:** 2026-05-17
**Goal:** *NIFTY, BANKNIFTY, and SENSEX stop feeling like clones.*
**Status:** ✅ **PASS — 253 / 253 tests pass; zero deployment files touched.**

---

## What changed (one sentence)

Yug now has a **Market & Behavior Profile** for each index — and every
endpoint reads from it. Two market screens side-by-side now look like
two different products.

---

## The Single Most Important Outcome

**Before CP2:** every market read returned the same generic content with
different display names. Hardcoded multipliers (`* 2.11`, `* 3.27`) for
SENSEX spot. Same comfort-range width (0.8%) for every market. Same
glossary values. Same journey notes. Same why-bullets pool.

**After CP2:** every market characteristic is read from `mbp_registry`:

| Property | NIFTY | BANKNIFTY | SENSEX |
|---|---|---|---|
| Lot size | 50 | **15** | **10** |
| Strike step | 25 | **100** | **100** |
| Beta vs NIFTY | 1.00 | **1.45** | **0.95** |
| Typical daily move | 0.62% | **0.90%** | **0.58%** |
| Typical IV | 14.2% | **18.5%** | **13.5%** |
| Theta range (ATM) | ₹8–12 | **₹30–55** | **₹15–25** |
| Expiry day | Thursday | Thursday | **Friday** |
| Exchange | NSE | NSE | **BSE** |

A trader opens BANKNIFTY → wider comfort range, banking-specific bullets,
higher risk score on directional plays, "first-hour leadership" journey
note, lot value calculated at 15 × spot.

A trader opens SENSEX → narrower range, Reliance/HDFC bullets, Friday
expiry called out, lot value at 10 × spot.

A trader opens NIFTY → calmer journey, FII/IT-cos bullets, Theta range
of ₹8–12, beta = 1.00 (the benchmark).

---

## What was built

### New backend module

| File | Purpose |
|---|---|
| `backend/services/yug_api/mbp_registry.py` | `MarketProfile` dataclass + `IntradayJourneyTemplate`. Houses NIFTY, BANKNIFTY, SENSEX with full identity. 17 narrative bullets per market × 3 = 51 unique bullets. 12 journey notes per market (4 states × 3 windows) = 36 distinct templates. |

### Modified

| File | What changed |
|---|---|
| `dev_seeder.py` | Removed hardcoded `_MARKETS` dict + generic narrative pool. Now uses MBP for spot baseline, comfort-range width, per-market why-bullets. Also: replaced `hash()` with `hashlib.md5` for cross-process deterministic day-seeds. |
| `umsv_store.py` (stub) | Removed hardcoded spot bases. Uses `profile.spot_baseline` + `profile.comfort_range_for()` + `profile.pick_why_bullets()`. Attaches `mbp` metadata to every UMSV. |
| `routers/clarity.py` | Journey notes now come from `profile.journey_note(state, window)`. Summary references the market by name ("Nifty 50 leans upward today"). |
| `routers/plans.py` | Headline names the market. Each choice card carries a `lot_note` like `≈ ₹7.85L per lot`. BANKNIFTY's higher IV bumps risk by +1 on directional plays. Watch-outs include per-market language ("Bank Nifty premiums are 2–4× Nifty"). Sizing notes use lot-size + spot to evaluate capital. |
| `routers/understanding.py` | Glossary is fully per-market: Beta text uses `profile.beta_text()`, Theta uses `profile.theta_text()`, IV uses `profile.iv_rank_text()`. Added **Lot size** and **Expiry day** terms. |

---

## Pass criteria (from the plan)

| # | Criterion | Result |
|---|---|---|
| 1 | MBP registry has 12+ required fields for each of 3 markets | ✅ 18 fields × 3 markets, all validated |
| 2 | Comfort range width differs measurably between markets | ✅ NIFTY 0.62% / BANKNIFTY 0.90% / SENSEX 0.58% |
| 3 | BANKNIFTY bullets mention banks; NIFTY bullets mention IT/FII; SENSEX bullets mention HDFC/Reliance | ✅ verified by keyword tests |
| 4 | No hardcoded `* 2.11` style spot derivations remain | ✅ `_MARKETS` dict deleted; all spots from MBP |
| 5 | Glossary `today_value` for Beta differs per market | ✅ NIFTY "1.00", BANKNIFTY "1.45", SENSEX "0.95" |
| 6 | Journey notes visibly differ per market | ✅ all 12 morning/midday/close cells are distinct strings per state |
| 7 | Side-by-side market screens immediately feel different | ✅ display name, comfort range, journey notes, risk, lot value all differ |

---

## Test Results

```
backend/tests/test_cp2_mbp/
  test_mbp_registry.py           26 tests   ✅ all pass
  test_endpoint_differentiation.py  14 tests ✅ all pass
                                ─────────
                                  40 tests  ✅

Full repo:                       253 tests  ✅
                                  (213 prior + 40 new CP2)
Frontend TypeScript:                          ✅ clean
```

### What the tests verify

- **Registry completeness** — every market has all 18 required fields
- **Real-world contract specs** — lot sizes (50/15/10), strike steps (25/100/100), expiry days correct
- **Narrative differentiation** — keyword scans confirm BankNifty mentions banks ≥ 4 times, NIFTY mentions FII/IT ≥ 2 times, SENSEX mentions Reliance/HDFC ≥ 2 times
- **No shared bullets** — 51 total bullets, all unique (no copy-paste across markets)
- **Per-market math** — `lot_value(spot)` uses correct multiplier per market
- **Endpoint differentiation** — Clarity journey notes, Planner risk, Understanding Theta/Beta all differ across markets in HTTP responses

---

## What you'll feel as a user

Open the app, switch market tabs. Each tab feels distinctly itself:

**NIFTY:**
- "Nifty 50 leans upward today."
- Comfort range ±0.62%
- "Calm grind higher. Nifty rarely breaks trend in the midday lull."
- Beta · "≈ 1.00 (Nifty is the benchmark)"
- Theta · "₹8–12/day at-the-money"
- 1 lot ≈ ₹12.4L at current spot

**BANKNIFTY:**
- "Bank Nifty leans upward today."
- Comfort range ±0.90% (visibly wider)
- "Bank Nifty often sets the day's direction in the first 60 min."
- Beta · "≈ 1.45 — moving with typical sensitivity"
- Theta · "₹30–55/day at-the-money"
- 1 lot ≈ ₹7.85L
- Watch-out: "Bank Nifty premiums are 2–4× Nifty for similar moves"

**SENSEX:**
- "Sensex leans upward today."
- Friday expiry called out explicitly
- "Sensex tracks Nifty's lead. Watch HDFC Bank + Reliance opening prints."
- Beta · "≈ 0.95 — moving with typical sensitivity"
- Theta · "₹15–25/day at-the-money"
- 1 lot ≈ ₹8.1L
- Watch-out: "Sensex liquidity is thinner than Nifty — slippage on big lots is real"

---

## Deployment Safety

| Concern | Reality |
|---|---|
| Terraform changes? | ❌ None |
| GitHub Actions changes? | ❌ None |
| Dockerfile changes? | ❌ None |
| Production env vars need updates? | ❌ None |
| AWS Secrets Manager updates? | ❌ None |
| Database schema migrations? | ❌ None |
| Frontend structural changes? | ❌ None — feels different through content only |

Pure backend-content + endpoint-shape evolution. **Zero deployment-file touches.**

---

## A bonus fix included

While migrating, I replaced Python's built-in `hash()` with `hashlib.md5`
in `dev_seeder._day_seed()`. Python randomizes the hash seed per process,
which was a contributor to the perceived flip-flopping you experienced.
Now the day-state is truly deterministic across restarts.

---

## Reserved for later checkpoints

| Reserved for | Item |
|---|---|
| **CP3** | Historian — yesterday's brief still stub; weekly recap on weekends not yet built |
| **CP4** | Greeks calculator from chain — IV, Theta, Delta currently from MBP defaults (per-market but static). Real chain integration is CP4. |
| **CP5** | EVENT_BLACKOUT (RBI/Fed) + cross-market alignment surfacing |

---

## CP2 — Closed.

> Each index now feels like its own market. The MBP registry is the
> central place to add more markets later — adding FINNIFTY is now a
> config addition, not a code change.
>
> Ready for **CP3 — Historian + Real Daily Brief** on your signal.
