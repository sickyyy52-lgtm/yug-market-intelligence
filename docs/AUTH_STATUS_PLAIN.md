# Yug Auth & OTP — Plain English Status

**For:** Anyone on the team. No tech background needed.
**TL;DR:** Everything works. Local = no OTP needed. Production = OTP via SendGrid (just plug in an API key).

---

## 1. The big picture in 30 seconds

Yug has two **completely separate** ways of running:

### 🏠 Locally (on your Mac, for development)
- Double-click `start-yug.command`
- Type any email + password → you're in
- **No OTP. No email. No internet account needed.**

### 🌎 Production (when you deploy to AWS)
- Real user signs up with email + password
- We send them a 6-digit code via email
- They type the code → they're in
- All other logins after that are **just email + password** (no OTP)
- They only see OTP again if they forget their password

The same code does both. Just one tiny config switch (`DEV_AUTO_VERIFY`) decides.

---

## 2. Is OTP integrated? Yes. Here's the truth.

### What's in the code right now

| Thing | Status | Notes |
|---|---|---|
| Signup with password | ✅ Built | Works |
| Sending OTP via email | ✅ Built | Code is ready; needs SendGrid key for real emails |
| Verifying OTP | ✅ Built | Works |
| Password login (no OTP every time) | ✅ Built | Works |
| Forgot password → OTP → reset | ✅ Built | Works |
| Logout that actually kills the token | ✅ Built | Works |
| Local "skip OTP entirely" mode | ✅ Built | **Auto-enabled when you run the launcher** |

### Is it talking to a real email service?

**Right now: No.** Because no one has signed up for a SendGrid account yet.

**The code is already plugged in though.** All you do when you're ready:

1. Go to [sendgrid.com](https://sendgrid.com), create a free account
2. Get an API key (it looks like `SG.abc123...`)
3. Tell the server about it via one environment variable: `SENDGRID_API_KEY=SG.abc123...`
4. Flip `OTP_EMAIL_BACKEND=sendgrid`
5. Real emails start flying

**No code changes.** The integration is already done — we just haven't switched it on for production because there's no production yet.

### Free email tiers we already support

| Service | Free amount | Setup time |
|---|---|---|
| **SendGrid** (recommended) | 100 emails/day, forever | 30 minutes |
| **Resend** | 3,000 emails/month free | 10 minutes |
| **AWS SES** | $0.10 per 1,000 emails (basically free at our scale) | 1 hour |

We've already coded for SendGrid. The other two are about an hour of work each if we ever want to switch. **For our beta size, SendGrid free tier is enough for the next 3+ months.**

Full breakdown: see `docs/OTP_PROVIDERS.md`

---

## 3. The new "no OTP needed locally" feature 🎉

Here's the thing that just got built today:

### Before today
- Run `start-yug.command`
- Try to sign up
- Backend prints OTP in the terminal window
- You copy it, paste it in the browser
- Annoying, but it worked

### After today
- Run `start-yug.command`
- Try to sign up
- **You're in immediately.** No OTP step. Just email + password.

### How it works (in 3 sentences)

The launcher writes a config file (`backend/.env.local`) that sets a flag called `DEV_AUTO_VERIFY=true`. When the server sees that flag, it skips the OTP step for new signups and just gives you the login tokens directly. **This flag only works when `ENVIRONMENT=development`** — so even if it accidentally got copied to production by mistake, it would do nothing.

### Why this is safe for production

Three layers of defense:

1. **The flag is OFF by default.** If `DEV_AUTO_VERIFY` isn't set, OTP is required. Production never sets it.
2. **The flag only fires in dev mode.** The code checks `ENVIRONMENT=development` first. Production sets `ENVIRONMENT=production`.
3. **`.env.local` is gitignored.** The file the launcher creates never enters git, never goes to production.

> **We tested this.** Set `DEV_AUTO_VERIFY=true` AND `ENVIRONMENT=production` → server still required OTP. ✅

### How to test the real OTP flow locally

If you want to test the actual OTP flow (for QA, demos, etc.):

1. Open `backend/.env.local` after running the launcher once
2. Change `DEV_AUTO_VERIFY=true` to `DEV_AUTO_VERIFY=false`
3. Restart the launcher
4. Signup will now require the 6-digit code (printed in the launcher window)

---

## 4. The 4 things a user sees

### Sign in (no OTP)
```
┌─────────────────────────────┐
│   Y  U  G                   │
│                             │
│   Email:    [_____________] │
│   Password: [_____________] │
│                             │
│       [ Sign in ]           │
│                             │
│   Forgot password?  Create  │
└─────────────────────────────┘
```

### Sign up
```
┌─────────────────────────────┐
│   Y  U  G                   │
│                             │
│   Create your account       │
│                             │
│   Email:    [_____________] │
│   Password: [_____________] │
│   · At least 8 characters   │
│   · One uppercase letter    │
│   · One lowercase letter    │
│   · One digit               │
│                             │
│   [ Create account ]        │
└─────────────────────────────┘
```

Then either:
- **Local:** Boom, you're in. No OTP screen.
- **Production:** Shows OTP screen → user types code → in.

### Forgot password
```
Step 1:                       Step 2:
┌──────────────────────────┐  ┌──────────────────────────┐
│ Reset your password      │  │ Set a new password       │
│                          │  │                          │
│ Email: [______________]  │  │ Code:     [______]       │
│                          │  │ New pw:   [___________]  │
│ [ Send reset code ]      │  │                          │
└──────────────────────────┘  │ [ Reset & sign in ]      │
                              └──────────────────────────┘
```

---

## 5. The deployment side (for whoever pushes to AWS)

### What you actually need to do for production

Three things, all one-time:

1. **Sign up for SendGrid** (free), verify your sending domain (`otp@yug.arthaura.in` or whatever), get an API key

2. **Put the key in AWS Secrets Manager**:
   - The secret `yug-production/sendgrid-api-key` already exists in Terraform
   - Just put the actual key value into it via the AWS Console or CLI

3. **Set two env vars in your ECS task definition** (these are read by the API):
   ```
   ENVIRONMENT=production
   OTP_EMAIL_BACKEND=sendgrid
   ```
   (The `SENDGRID_API_KEY` is injected automatically from Secrets Manager — already wired in Terraform.)

That's it. Real emails will start sending. The Terraform infrastructure is already prepared for all of this.

### What you should NOT do

- ❌ Don't set `DEV_AUTO_VERIFY=true` in production (it won't fire anyway, but don't)
- ❌ Don't set `ENVIRONMENT=development` in production
- ❌ Don't commit `.env.local` to git (it's gitignored already)

### What's still pending (for you to do later)

| To do | When | Difficulty |
|---|---|---|
| Sign up for SendGrid | Before beta launch | 10 minutes |
| Verify sender domain DNS | Before beta launch | 30 min (one DNS record) |
| Put API key in Secrets Manager | Before beta launch | 5 minutes |
| Test the full flow once on staging | Before beta launch | 15 minutes |

**Total: about 1 hour** of human time before you can send real emails.

---

## 6. The "is anything broken?" checklist

We ran tests just now:

```
✅ 155 / 155 automated tests pass
✅ TypeScript compiles with zero errors
✅ Local no-OTP signup works (6/6 checks)
✅ Production guard works — DEV_AUTO_VERIFY ignored when ENVIRONMENT=production
✅ Old OTP-login endpoints removed cleanly (404)
✅ All 26 end-to-end integration checks pass
```

Nothing is broken. Nothing is held together with tape.

---

## 7. The "what file does what" map (super simplified)

### Backend (the brain)

| File | What it does | "Vibe" |
|---|---|---|
| `routers/auth.py` | All the login/signup endpoints | "The doorman" |
| `auth/otp.py` | Makes + checks OTP codes | "The mail-room" |
| `auth/passwords.py` | Hashes passwords safely | "The vault" |
| `user_store.py` | Saves user data | "The filing cabinet" |
| `auth/beta_allowlist.py` | Invite-only gate | "The bouncer" |

### Frontend (what users see)

| File | Screen |
|---|---|
| `screens/Login.tsx` | Email + password sign in |
| `screens/Signup.tsx` | Create account (auto-skips OTP locally) |
| `screens/ForgotPassword.tsx` | Reset via email code |
| `lib/api.ts` | Talks to the backend |

### The magic env var

| File | What it sets |
|---|---|
| `backend/.env.local` (created by launcher) | `DEV_AUTO_VERIFY=true` for local dev |
| Production ECS task | No `DEV_AUTO_VERIFY` set → OTP required |

---

## 8. Common questions

### "What if my SendGrid free tier runs out?"
You won't hit it for months. 100 emails/day = 3,000 a month = ~3,000 new signups + password resets a month. Plenty for beta. If you do hit it, paid SendGrid is $20/month, or switch to AWS SES which is basically free.

### "Will my users see different behavior in production vs my Mac?"
Yes. Locally, signup is one step (no OTP). In production, signup is two steps (password → check email → enter code). After that **everything is identical** — login is password-only, forgot-password uses OTP.

### "Can I demo the real OTP flow to someone locally?"
Yes — open `backend/.env.local`, change `DEV_AUTO_VERIFY=true` to `false`, restart the launcher. The OTP will appear in the launcher terminal in a big visible banner.

### "Is the OTP system safe?"
Yes:
- OTPs expire in 10 minutes
- 3 wrong tries and the OTP locks
- Max 5 OTP requests per IP per 15 minutes (prevents spam)
- Signup OTPs and password-reset OTPs are stored in **separate namespaces** (can't reuse one for the other)
- All OTP codes are cryptographically random (not `Math.random()`)

### "What happens if SendGrid is down?"
Local dev: doesn't matter (no real emails). Production: signup and forgot-password break temporarily. Login still works because login doesn't use email. We could add a fallback provider (Resend, SES) later — it's an hour of work.

### "Do I need to do anything to use the no-OTP local mode?"
No. Just double-click `start-yug.command`. The launcher writes the right config for you.

---

## 9. The honest summary

| Question | Answer |
|---|---|
| Is OTP integrated? | Yes — SendGrid is wired in code |
| Is it sending real emails today? | No — no SendGrid account yet |
| Can I run the app locally without OTP? | Yes — just double-click `start-yug.command` |
| Will this break production? | No — production behaviour is unchanged |
| What do I need to do for production? | Sign up for SendGrid + set one env var |
| Are tests passing? | All 155 ✓ |
| Is the deployment infrastructure ready? | Yes (CP11 + CP12 already locked in Terraform) |

---

**You're good. Run the launcher, build features, worry about email when you're ready to ship.**
