# OTP / Email Delivery — Provider Comparison

> **Yug only sends transactional email (signup verification + password reset).**
> No marketing, no bulk. So you don't need a marketing-grade ESP — you need a
> deliverable transactional sender with a fair free/cheap tier.

---

## TL;DR — what to pick

| Stage | Recommendation | Why |
|---|---|---|
| **Beta (0–500 users)** | **Resend** (free tier) or **SendGrid** (free 100/day) | Fastest setup, generous free, already wired in code |
| **Growth (500–10k users)** | **AWS SES** | $0.10 per 1,000 emails — cheapest at scale, lives in your AWS account |
| **If India SMS later** | **MSG91** | TRAI/DLT compliant, ~₹0.20/SMS, India-focused |

---

## Already integrated: SendGrid

Yug's backend (`auth/otp.py`) already supports SendGrid out of the box:

```bash
OTP_EMAIL_BACKEND=sendgrid
SENDGRID_API_KEY=SG.xxx
OTP_FROM_EMAIL=otp@yug.arthaura.in
OTP_FROM_NAME="Yug by Arthaura"
```

That's it. The pyproject.toml has `sendgrid` declared.

---

## Detailed comparison — Email providers

### 1. **Resend** ⭐ Best for beta
- **Free:** 3,000 emails/month, 100/day
- **Paid:** $20/month → 50,000 emails
- **Setup:** ~10 minutes (sign up, verify domain DNS, get API key)
- **Pros:** Modern API, clean dashboard, good DX, dev-friendly
- **Cons:** Younger product (founded 2023), smaller deliverability reputation than SendGrid
- **Use when:** You're just starting. Pleasant to work with.
- **Switch cost from SendGrid:** ~30 min (similar HTTP API)

### 2. **SendGrid** ⭐ Industry standard
- **Free:** 100 emails/day forever
- **Paid:** ~$20/month → 50,000 emails
- **Setup:** ~30 min (sign up, sender authentication via DNS)
- **Pros:** Mature, excellent deliverability into Gmail/Outlook, big India presence
- **Cons:** Dashboard feels dated; account approval can take 24–48 hours
- **Use when:** You want a trusted brand and free tier covers your beta volume
- **Already integrated** in `auth/otp.py`

### 3. **AWS SES** ⭐ Best long-term cost
- **Free:** 200 emails/day (only from EC2/Lambda); else, 62,000/month free in first year
- **Paid:** **$0.10 per 1,000 emails** (cheapest at scale)
- **Setup:** ~1 hour (verify domain, set up DKIM in Route 53, request production access — initially sandbox-only)
- **Pros:** Cheapest, lives in same AWS account (ap-south-1), built-in IAM auth
- **Cons:** "Sandbox mode" approval takes 24h; deliverability requires careful warming
- **Use when:** You've passed ~5,000 emails/month and want to cut costs
- **Switch effort:** ~1 hour — replace the SendGrid client call in `auth/otp.py` with `boto3.client('ses')`

### 4. **Postmark**
- **Free:** 100 emails/month
- **Paid:** $15/month → 10,000 emails
- **Pros:** Best-in-class deliverability for transactional email
- **Cons:** Tiny free tier, pricier than Resend
- **Use when:** Deliverability problems with SendGrid into corporate Outlook

### 5. **MailerSend**
- **Free:** 3,000 emails/month
- **Paid:** $28/month → 50,000 emails
- **Pros:** Simple API, good free tier
- **Cons:** Less Indian-focused than SendGrid
- **Use when:** Resend's free tier feels limiting

### 6. **Brevo (formerly Sendinblue)**
- **Free:** 300 emails/day (transactional)
- **Paid:** $25/month → 20,000 emails
- **Pros:** Generous free, French-based, GDPR-friendly
- **Cons:** Dashboard is a bit cluttered (combined marketing+transactional)

---

## When to switch to SMS

You **don't need SMS** for V1. Email is enough because:
- Signup is one-time
- Password reset is rare
- Daily Brief is a push notification (not SMS)

**Switch to SMS when:**
- You add 2FA for trades
- Users complain about email deliverability
- You launch a tier where SMS confirmation is part of "premium" feel

### India SMS providers (when you need them)

| Provider | Cost per SMS | Notes |
|---|---|---|
| **MSG91** | ~₹0.20 | India-focused, TRAI/DLT compliant, has dedicated OTP API |
| **Fast2SMS** | ~₹0.15 | Cheapest, slightly fewer features |
| **Twilio** | $0.0079 (~₹0.65) | Global, premium |
| **Twilio Verify** | $0.05 per verification | Includes retries, fraud detection |
| **MessageBird** | $0.0625 | Mid-range, good API |

**Recommendation for India:** **MSG91 OTP API** — handles delivery + verification in a single call, no need to manage OTP storage yourself.

---

## DLT / TRAI compliance (India SMS)

If you send any transactional SMS in India, you MUST register on the TRAI DLT
(Distributed Ledger Technology) portal. This is a one-time setup:

1. Register your business entity on a DLT registrar (Jio, Airtel, etc.)
2. Submit and approve your SMS templates ("Your Yug code is {OTP}")
3. Get a Sender ID (6 chars, e.g. "ARTHRA")
4. Plug those into MSG91/Fast2SMS

**Cost:** ~₹5,000 one-time + ~₹3,000/year. Skip until you actually need SMS.

---

## Recommended migration path

```
Today (dev only)
   ↓  OTP_EMAIL_BACKEND=log  →  console banner
   
Beta launch (50–500 users)
   ↓  OTP_EMAIL_BACKEND=sendgrid (free tier covers this)
   
Growth (500–5,000 users)
   ↓  OTP_EMAIL_BACKEND=sendgrid (paid $20/mo, plenty of headroom)
   
Scale (5,000+ users)
   ↓  OTP_EMAIL_BACKEND=ses  (~$0.50 / 5,000 emails — 40× cheaper)
   
Add SMS for trading 2FA (later, if needed)
   ↓  + MSG91 for India SMS  (post DLT registration)
```

---

## What the code actually does

```python
# backend/services/yug_api/auth/otp.py

backend = os.getenv("OTP_EMAIL_BACKEND", "log")

if backend == "sendgrid":
    await asyncio.to_thread(_send_otp_sendgrid, email, purpose, code)
else:
    # Development — print a prominent banner so the OTP is easy to copy
    _print_dev_banner(email, purpose, code)
```

To add another provider (e.g. Resend or SES), add a branch:

```python
elif backend == "resend":
    await asyncio.to_thread(_send_otp_resend, email, purpose, code)
elif backend == "ses":
    await asyncio.to_thread(_send_otp_ses, email, purpose, code)
```

Both follow the same pattern as `_send_otp_sendgrid` — pure HTTP/SDK call, no
storage logic.

---

## Cost projection (Yug-specific)

Yug's email volume per user is **very low**:

- 1 signup verification email per new user (lifetime)
- ~0.1 password resets per user per month (estimated)
- Zero marketing

**Per 1,000 monthly active users → ~1,100 emails/month.**

| Provider | 1k MAU | 10k MAU | 100k MAU |
|---|---|---|---|
| SendGrid free | ✅ free | needs paid (~$20/mo) | needs paid (~$50/mo) |
| Resend free | ✅ free | needs paid (~$20/mo) | needs paid (~$50/mo) |
| AWS SES | $0.11 | $1.10 | $11 |

**At 100k MAU, AWS SES saves ~$540/year vs SendGrid.** Worth the 1-hour migration.

---

## Action items

For beta launch:
1. ☐ Sign up for SendGrid (free tier)
2. ☐ Verify `otp@yug.arthaura.in` (or use your domain) — add SPF/DKIM DNS records
3. ☐ Put the API key in AWS Secrets Manager as `yug-production/sendgrid-api-key`
4. ☐ Set `OTP_EMAIL_BACKEND=sendgrid` in the ECS task definition
5. ☐ Test by signing up with a real email

For 6 months out:
1. ☐ Monitor SendGrid usage; switch to AWS SES when bill > $20/mo
