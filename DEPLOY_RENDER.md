# Deploy Yug to Render — Step by Step

**Time required:** ~45 minutes (most of it waiting for DNS).
**Cost:** ~$14/mo (Starter web + Starter Redis) or $0/mo for static frontend.
**Result:** A live production deploy at `yug.app` + `api.yug.app` (or whatever domains you own).

---

## Prerequisites

- [ ] GitHub account with this repo pushed to `main`
- [ ] Render account (free tier signup at render.com)
- [ ] Dhan HQ account with API credentials
- [ ] Google AI Studio API key — get at https://aistudio.google.com/apikey
- [ ] (Optional) SendGrid free-tier account for OTP email
- [ ] (Optional) A domain you own (e.g. yug.app)

---

## Step 1 — Generate the secrets you'll need (5 min, local terminal)

Run these locally and **save the outputs in a password manager** — you'll paste them into Render.

```bash
# JWT signing keys (RSA-2048)
openssl genrsa -out jwt_private.pem 2048
openssl rsa -in jwt_private.pem -pubout -out jwt_public.pem
cat jwt_private.pem  # paste into JWT_PRIVATE_KEY_PEM
cat jwt_public.pem   # paste into JWT_PUBLIC_KEY_PEM

# VAPID keys for Web Push (requires Node.js + web-push package)
npx web-push generate-vapid-keys
# Copy "Public Key" → VAPID_PUBLIC_KEY
# Copy "Private Key" → VAPID_PRIVATE_KEY
```

Have ready:
- Your Dhan client ID (e.g. `1100123456`)
- Today's Dhan access token (from web.dhan.co)
- Gemini API key
- Admin password (or accept the default `YugAdmin2026!`)

---

## Step 2 — Push the latest code to GitHub (1 min)

```bash
cd "/Users/aditya1206/Documents/Yug V1"
git add render.yaml DEPLOY_RENDER.md backend/Dockerfile frontend/src/lib/api.ts .github/workflows/
git commit -m "Add Render blueprint and deploy config"
git push origin main
```

---

## Step 3 — Create the Render Blueprint (5 min)

1. Go to https://dashboard.render.com
2. Click **New** → **Blueprint**
3. Connect this GitHub repo
4. Render reads `render.yaml` and shows you 3 services + 1 database
5. Click **Apply**
6. Render prompts you for every env var marked `sync: false`. Fill them in:

| Variable | Value |
|---|---|
| `ADMIN_DEFAULT_PASSWORD` | `YugAdmin2026!` (or your stronger password) |
| `DHAN_CLIENT_ID` | Your Dhan ID, e.g. `1100123456` |
| `DHAN_ACCESS_TOKEN` | Today's Dhan token (will hot-rotate tomorrow via UI) |
| `GEMINI_API_KEY` | From aistudio.google.com/apikey |
| `JWT_PRIVATE_KEY_PEM` | Full PEM contents incl. `-----BEGIN/END-----` |
| `JWT_PUBLIC_KEY_PEM` | Full PEM contents incl. `-----BEGIN/END-----` |
| `VAPID_PRIVATE_KEY` | From `web-push generate-vapid-keys` |
| `VAPID_PUBLIC_KEY` | From `web-push generate-vapid-keys` |
| `SENDGRID_API_KEY` | From sendgrid.com (optional — admin can skip) |
| `SENTRY_DSN` | From sentry.io (optional) |
| `CORS_ORIGINS` | `https://yug.app,https://www.yug.app` (your frontend domain) |
| `VITE_API_BASE_URL` | `https://api.yug.app` (your backend domain, NO trailing slash) |

7. Click **Create New Resources**
8. Render starts building. First build takes ~5–8 minutes.

---

## Step 4 — Custom domain (10 min + DNS propagation)

In Render dashboard:

1. **yug-frontend** service → **Settings** → **Custom Domain** → add `yug.app`
2. **yug-api** service → **Settings** → **Custom Domain** → add `api.yug.app`
3. Render shows the DNS records you need to add at your registrar:
   - `yug.app` → CNAME → `<your-static>.onrender.com`
   - `api.yug.app` → CNAME → `<your-api>.onrender.com`
4. Add those records at your DNS provider (GoDaddy / Cloudflare / etc.)
5. Wait 5–30 minutes for propagation
6. Render auto-provisions Let's Encrypt SSL once DNS resolves

---

## Step 5 — First boot verification (5 min)

Once the API is healthy (green dot on dashboard):

```bash
# Health check
curl https://api.yug.app/health
# Expected: {"status":"ok","service":"yug-api","version":"1.0.0"}

# Should auto-seed admin user from env vars
# Login via the UI:
open https://yug.app/login
```

Sign in as `adityashelar1206@gmail.com` with `YugAdmin2026!` (or your chosen password).

You should see:
- All 4 nav tabs (Brief, Clarity, Plan, Learn) + the admin-only "Token" tab
- `/brief` populated with overnight cues + news (first cron fires within minutes; meanwhile triggerable manually below)
- `/clarity` showing market state
- `/understanding` showing today's locked insight (or static fallback if Gemini batch hasn't run yet)

---

## Step 6 — Manually trigger the data fetches (so screens populate immediately)

The cron jobs fire at scheduled IST times. To populate immediately on first deploy:

```bash
# Get an admin JWT — login via UI and copy from devtools, OR:
TOKEN=$(curl -sX POST https://api.yug.app/api/v1/auth/login \
  -H "Content-Type: application/json" \
  -d '{"email":"adityashelar1206@gmail.com","password":"YugAdmin2026!"}' \
  | jq -r '.access_token')

# Trigger news fetch (Daily Brief)
curl -X POST https://api.yug.app/api/v1/admin/historian/fetch-news \
  -H "Authorization: Bearer $TOKEN"

# Trigger overnight cues fetch
curl -X POST https://api.yug.app/api/v1/admin/historian/fetch-cues \
  -H "Authorization: Bearer $TOKEN"

# Trigger AI insights generation
curl -X POST https://api.yug.app/api/v1/admin/insights/regenerate \
  -H "Authorization: Bearer $TOKEN"

# Check option chain cache status
curl https://api.yug.app/api/v1/admin/dhan/chain/status \
  -H "Authorization: Bearer $TOKEN"
```

---

## Daily operations (~30 seconds/day)

**Every morning before 09:15 IST market open:**

1. Phone push notification at 08:00 IST: "Rotate Dhan token"
2. Tap → opens `yug.app/settings/dhan-token`
3. Switch tabs to Dhan portal → copy fresh JWT
4. Paste → tap **Rotate Now**
5. ✓ Done. Feed reconnects in ~5 seconds.

That's it. Everything else is automatic.

---

## What auto-fires on schedule

| Time (IST) | Job | Source |
|---|---|---|
| 07:00 | Overnight cues fetch (morning) | `_fetch_cues_for_today` |
| 07:00 | RSS news fetch | `_fetch_news_for_today` |
| 08:00 | Dhan token rotation reminder push | `_remind_dhan_token_rotation` |
| 08:30 | Daily Brief push to all users | `_push_daily_brief` |
| 12:30 | RSS news fetch (refresh) | `_fetch_news_for_today` |
| 15:30 | Freeze all market signals for weekend | `_freeze_all_markets` |
| 15:35 | Capture DayRecord snapshot | `_snapshot_day` |
| 15:36 | Capture WeekRecord (Fridays only) | `_snapshot_week` |
| 15:40 | EOD IV sample for 30-day history | `_sample_eod_iv` |
| 15:45 | Generate AI insights (Gemini, 9 calls) | `_generate_daily_insights` |
| 23:00 | Overnight cues fetch (evening) | `_fetch_cues_for_today` |
| every 5 min during writable session | Refresh Dhan option chain cache | `dhan_chain_refresh_loop` |
| every 2 sec | Engine cycle (computes UMSV) | `_engine_loop` |

---

## Troubleshooting

| Problem | Likely cause | Fix |
|---|---|---|
| `/health` returns 503 | App still starting (cold start ~30s on Starter plan) | Wait |
| "Feed unavailable" on /clarity | Dhan token expired, or option chain not subscribed yet | Rotate token via `/settings/dhan-token`; CP7 (option chain subscription) is in progress |
| /brief shows no news | Cron hasn't fired yet on first deploy | Hit `POST /admin/historian/fetch-news` once |
| /understanding shows static text | `GEMINI_API_KEY` not set, or `_generate_daily_insights` cron hasn't fired | Set env var + `POST /admin/insights/regenerate` |
| OTP signup email never arrives | `SENDGRID_API_KEY` not set | Set it, or use admin account (auto-verified) |
| WebSocket /ws/signal fails | `VITE_API_BASE_URL` wrong, or CORS_ORIGINS missing your domain | Check both env vars |
| Token rotation 403 | You're logged in as a non-admin user | Sign in with `ADMIN_EMAIL` exactly |

---

## What does NOT need touching post-deploy

- Render Dashboard (after initial setup)
- Env vars (except secret rotation as company policy dictates)
- DNS (once propagated)
- The codebase (auto-deploys on push to main)

**The only recurring manual task is the 30-second Dhan token rotation.**

---

## Disabled artifacts (for reference)

- `.github/workflows/deploy-backend.yml.aws-disabled` — old AWS ECS deploy (renamed so it doesn't fire)
- `.github/workflows/deploy-frontend.yml.aws-disabled` — old S3+CloudFront deploy
- `infrastructure/terraform/*.tf` — AWS infrastructure-as-code, not used by Render

Safe to delete once you're confident on Render. Keep them in git history.
