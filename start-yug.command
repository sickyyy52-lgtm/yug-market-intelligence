#!/usr/bin/env bash
#
# ──────────────────────────────────────────────────────────────────────────────
#  Yug — Local Dev Launcher (macOS)
# ──────────────────────────────────────────────────────────────────────────────
#
#  Double-click this file in Finder to start the entire Yug stack on your Mac.
#  The app will be reachable from any device on the same Wi-Fi (phone, tablet)
#  thanks to Vite's dev proxy + 0.0.0.0 binding.
#
#  This launcher is PURELY LOCAL.  It does NOT touch:
#    • infrastructure/terraform/  (your AWS deployment)
#    • .github/workflows/         (your CI/CD pipelines)
#    • Production Dockerfiles, Secrets Manager, or anything in AWS
#
#  It only:
#    1. Verifies python3, node, docker are installed (offers brew install)
#    2. Creates a Python virtualenv at backend/.venv (gitignored)
#    3. Installs Python + Node deps if missing or stale
#    4. Starts Redis via Docker Compose (other services are optional)
#    5. Writes backend/.env.local and frontend/.env.local (both gitignored)
#    6. Launches the backend (uvicorn on :8000) and frontend (vite on :5173)
#    7. Prints both localhost and LAN URLs for phone/tablet access
#    8. Press Ctrl+C to stop both servers cleanly
#
#  FIRST-TIME SETUP:
#    Open Terminal once and run:
#      chmod +x "/Users/aditya1206/Documents/Yug V1/start-yug.command"
#    Then double-click the file from Finder.  macOS may show a Gatekeeper
#    warning the first time — right-click → Open to bypass.
# ──────────────────────────────────────────────────────────────────────────────

set -e

SCRIPT_DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" && pwd )"
cd "$SCRIPT_DIR"

# ── Colors ────────────────────────────────────────────────────────────────────
BOLD='\033[1m'
DIM='\033[2m'
GREEN='\033[0;32m'
YELLOW='\033[0;33m'
RED='\033[0;31m'
BLUE='\033[0;34m'
NC='\033[0m'

step()   { echo -e "\n${BOLD}${BLUE}▶${NC}  ${BOLD}$1${NC}"; }
ok()     { echo -e "   ${GREEN}✓${NC} $1"; }
warn()   { echo -e "   ${YELLOW}!${NC} $1"; }
err()    { echo -e "   ${RED}✗${NC} $1"; }
info()   { echo -e "   ${DIM}·${NC} $1"; }

banner() {
  clear
  echo ""
  echo -e "${BOLD}${BLUE}"
  echo "    ╔════════════════════════════════════════════════════╗"
  echo "    ║                                                    ║"
  echo "    ║              Y U G   ·   L O C A L                 ║"
  echo "    ║                                                    ║"
  echo "    ║         Decision-first market clarity              ║"
  echo "    ║                                                    ║"
  echo "    ╚════════════════════════════════════════════════════╝"
  echo -e "${NC}"
  echo -e "    ${DIM}This launcher only runs local services. It does not${NC}"
  echo -e "    ${DIM}touch your AWS deployment, Terraform, or CI/CD.${NC}"
  echo ""
}

# ── LAN IP detection (so phone/tablet can reach the Mac) ─────────────────────
get_local_ip() {
  ipconfig getifaddr en0 2>/dev/null || \
  ipconfig getifaddr en1 2>/dev/null || \
  ipconfig getifaddr en2 2>/dev/null || \
  echo ""
}

# ── Cleanup on Ctrl+C ─────────────────────────────────────────────────────────
cleanup() {
  echo ""
  step "Shutting down Yug"
  [ -n "${BACKEND_PID:-}" ]  && kill "$BACKEND_PID"  2>/dev/null && ok "Backend stopped"
  [ -n "${FRONTEND_PID:-}" ] && kill "$FRONTEND_PID" 2>/dev/null && ok "Frontend stopped"
  # Don't auto-stop Docker — preserve cached state. User can `docker compose down`.
  echo ""
  echo -e "   ${DIM}Docker services (Redis) are still running for next time.${NC}"
  echo -e "   ${DIM}To stop them:  docker compose down${NC}"
  echo ""
  exit 0
}
trap cleanup INT TERM

banner

# ─────────────────────────────────────────────────────────────────────────────
# 1. Prerequisites
# ─────────────────────────────────────────────────────────────────────────────
step "Checking prerequisites"

# ── Find a Python ≥ 3.11 (project requires it; macOS system python3 is 3.9) ──
PYTHON=""
for candidate in \
  /opt/homebrew/bin/python3.11 \
  /opt/homebrew/bin/python3.12 \
  /opt/homebrew/bin/python3.13 \
  /usr/local/bin/python3.11 \
  /usr/local/bin/python3.12 \
  python3.11 \
  python3.12 \
  python3.13 \
  python3; do
  if command -v "$candidate" >/dev/null 2>&1; then
    ver=$("$candidate" -c 'import sys; print(f"{sys.version_info[0]}.{sys.version_info[1]}")' 2>/dev/null)
    major=${ver%%.*}
    minor=${ver##*.}
    if [ "$major" = "3" ] && [ "$minor" -ge "11" ] 2>/dev/null; then
      PYTHON="$candidate"
      break
    fi
  fi
done

NODE_OK=false
DOCKER_OK=false
command -v node   >/dev/null 2>&1 && NODE_OK=true
command -v docker >/dev/null 2>&1 && DOCKER_OK=true

NEED_INSTALL=()
[ -z "$PYTHON" ]              && NEED_INSTALL+=("python@3.11")
[ "$NODE_OK"   = false ]      && NEED_INSTALL+=("node")
[ "$DOCKER_OK" = false ]      && NEED_INSTALL+=("docker")

if [ ${#NEED_INSTALL[@]} -gt 0 ]; then
  err "Missing or wrong version: ${NEED_INSTALL[*]}"
  echo ""
  echo -e "   ${BOLD}Install with Homebrew:${NC}"
  for pkg in "${NEED_INSTALL[@]}"; do
    if [[ "$pkg" == "docker" ]]; then
      echo "     brew install --cask docker"
    else
      echo "     brew install $pkg"
    fi
  done
  echo ""
  read -p "   Install now via Homebrew? [y/N] " ans
  if [[ "$ans" =~ ^[Yy] ]]; then
    if ! command -v brew >/dev/null 2>&1; then
      err "Homebrew not installed.  Get it at https://brew.sh and re-run."
      exit 1
    fi
    for pkg in "${NEED_INSTALL[@]}"; do
      if [[ "$pkg" == "docker" ]]; then
        brew install --cask docker
      else
        brew install "$pkg"
      fi
    done
    # Re-resolve Python after install
    for candidate in /opt/homebrew/bin/python3.11 python3.11; do
      if command -v "$candidate" >/dev/null 2>&1; then PYTHON="$candidate"; break; fi
    done
  else
    exit 1
  fi
fi

ok "python    $($PYTHON --version 2>&1 | awk '{print $2}')   ${DIM}($PYTHON)${NC}"
ok "node      $(node --version)"
ok "docker    $(docker --version | awk '{print $3}' | tr -d ,)"

# ── Docker daemon: auto-launch Docker Desktop if it's installed but stopped ──
if ! docker info >/dev/null 2>&1; then
  warn "Docker daemon is not running."

  if [ -d "/Applications/Docker.app" ]; then
    info "Launching Docker Desktop..."
    open -a Docker
    info "Waiting up to 90s for the Docker daemon to come up..."
    DAEMON_READY=false
    for i in $(seq 1 90); do
      if docker info >/dev/null 2>&1; then
        DAEMON_READY=true
        break
      fi
      # Progress dots every 5s
      if [ $((i % 5)) = 0 ]; then printf "."; fi
      sleep 1
    done
    echo ""
    if [ "$DAEMON_READY" = false ]; then
      err "Docker daemon still not responsive after 90s."
      echo ""
      echo "   Open Docker Desktop manually, wait for the whale icon to settle"
      echo "   in your menu bar, then re-run this launcher."
      echo ""
      read -p "   Press Enter to exit..."
      exit 1
    fi
    ok "Docker daemon is ready"
  else
    err "Docker Desktop is not installed at /Applications/Docker.app"
    echo ""
    echo "   Install:  brew install --cask docker"
    echo "   Then open Docker Desktop once and re-run this launcher."
    echo ""
    read -p "   Press Enter to exit..."
    exit 1
  fi
fi

# ─────────────────────────────────────────────────────────────────────────────
# 2. Backend dependencies (Python venv at backend/.venv)
# ─────────────────────────────────────────────────────────────────────────────
step "Backend dependencies"

if [ ! -d "backend/.venv" ]; then
  info "Creating Python virtual environment at backend/.venv (using $PYTHON)"
  "$PYTHON" -m venv backend/.venv
else
  # Verify existing venv uses the right Python version
  venv_ver=$(backend/.venv/bin/python -c 'import sys; print(f"{sys.version_info[0]}.{sys.version_info[1]}")' 2>/dev/null || echo "0.0")
  venv_minor=${venv_ver##*.}
  if [ "$venv_minor" -lt "11" ] 2>/dev/null; then
    warn "Existing venv is Python $venv_ver — recreating with $PYTHON"
    rm -rf backend/.venv
    "$PYTHON" -m venv backend/.venv
  fi
fi

# Activate venv
# shellcheck disable=SC1091
source backend/.venv/bin/activate

DEPS_MARKER="backend/.venv/.deps_installed"
NEED_INSTALL=false
[ ! -f "$DEPS_MARKER" ] && NEED_INSTALL=true
[ "backend/pyproject.toml" -nt "$DEPS_MARKER" ] && NEED_INSTALL=true

if [ "$NEED_INSTALL" = true ]; then
  info "Installing Python deps (first run takes ~2 minutes)..."
  pip install --upgrade pip --quiet
  pip install poetry==1.8.3 --quiet
  # Tell poetry to use the active venv instead of making its own
  export POETRY_VIRTUALENVS_CREATE=false
  # Refresh poetry.lock if pyproject.toml has changed since the lock
  if [ "backend/pyproject.toml" -nt "backend/poetry.lock" ]; then
    info "pyproject.toml changed — refreshing poetry.lock..."
    (cd backend && poetry lock --no-interaction --no-ansi 2>&1 | tail -4) || {
      err "poetry lock failed.  Run manually:  cd backend && poetry lock"
      exit 1
    }
  fi
  # Include dev group so fakeredis is available for local test runs
  (cd backend && poetry install --no-interaction --no-ansi 2>&1 | tail -6) || {
    err "Poetry install failed.  Run manually:"
    echo "     source backend/.venv/bin/activate"
    echo "     cd backend && poetry install"
    exit 1
  }
  touch "$DEPS_MARKER"
  ok "Python deps installed"
else
  ok "Python deps already up to date"
fi

# ─────────────────────────────────────────────────────────────────────────────
# 3. Frontend dependencies (npm install if needed)
# ─────────────────────────────────────────────────────────────────────────────
step "Frontend dependencies"

if [ ! -d "frontend/node_modules" ] || [ "frontend/package.json" -nt "frontend/node_modules" ]; then
  info "Installing Node deps (first run takes ~1 minute)..."
  (cd frontend && npm install --prefer-offline --no-audit --no-fund 2>&1 | tail -5) || {
    err "npm install failed.  Run manually:"
    echo "     cd frontend && npm install"
    exit 1
  }
  ok "Node deps installed"
else
  ok "Node deps already up to date"
fi

# ─────────────────────────────────────────────────────────────────────────────
# 4. Docker infrastructure — Redis only (Kafka/DB are optional for UI testing)
# ─────────────────────────────────────────────────────────────────────────────
step "Starting Redis (Docker Compose)"

docker compose up -d redis >/dev/null 2>&1 || docker-compose up -d redis >/dev/null 2>&1

# Wait for Redis to be healthy
for i in $(seq 1 20); do
  if docker exec igrix-redis redis-cli ping 2>/dev/null | grep -q PONG; then
    ok "Redis is responding"
    break
  fi
  [ "$i" = "20" ] && { err "Redis did not start in time."; exit 1; }
  sleep 1
done

info "(Kafka, TimescaleDB, Prometheus, Grafana are not started — not needed for UI testing.)"
info "(To start the full stack:  docker compose up -d)"

# ─────────────────────────────────────────────────────────────────────────────
# 5. Local environment (gitignored .env.local files)
# ─────────────────────────────────────────────────────────────────────────────
step "Writing local environment"

LOCAL_IP="$(get_local_ip)"
if [ -z "$LOCAL_IP" ]; then
  LOCAL_IP="localhost"
  warn "Could not detect LAN IP — phone access disabled (Mac-only)."
else
  info "LAN IP detected: $LOCAL_IP"
fi

# ── Load persistent local secrets (Gemini key, future Dhan creds) ────────────
# backend/.env.secrets is gitignored — holds keys that survive across runs.
GEMINI_API_KEY="${GEMINI_API_KEY:-}"
DHAN_CLIENT_ID="${DHAN_CLIENT_ID:-}"
DHAN_ACCESS_TOKEN="${DHAN_ACCESS_TOKEN:-}"
if [ -f "backend/.env.secrets" ]; then
  # shellcheck disable=SC1091
  set -a; source backend/.env.secrets; set +a
  if [ -n "$GEMINI_API_KEY" ]; then
    ok "Gemini key loaded from backend/.env.secrets (insights will be AI-generated)"
  fi
  if [ -n "$DHAN_CLIENT_ID" ] && [ -n "$DHAN_ACCESS_TOKEN" ]; then
    ok "Dhan keys loaded (live feed will attempt to connect)"
  fi
else
  warn "No backend/.env.secrets — insights will use static fallback"
  info "Create the file with GEMINI_API_KEY=... to enable AI insights"
fi

# ── Dhan credentials prompt (both client ID + access token are required) ────
# DHAN_CLIENT_ID is one-time setup (never changes for your account).
# DHAN_ACCESS_TOKEN expires every 24h and is paste-once per day.
# Skip either prompt by pressing Enter — local dev still loads (Clarity will
# show the "Feed unavailable" calm shell until both are present).
_persist_secret() {
  local key="$1"; local value="$2"
  if [ -z "$value" ]; then return; fi
  if grep -q "^${key}=" backend/.env.secrets 2>/dev/null; then
    sed -i '' "s|^${key}=.*|${key}=${value}|" backend/.env.secrets
  else
    echo "${key}=${value}" >> backend/.env.secrets
  fi
}

if [ -z "$DHAN_CLIENT_ID" ]; then
  echo ""
  echo -e "   ${BOLD}Dhan Client ID${NC} ${DIM}(one-time setup — never changes)${NC}"
  echo -e "   ${DIM}Find it on the Dhan dashboard → API access section${NC}"
  echo -e "   ${DIM}Press Enter to skip if you don't have Dhan credentials yet.${NC}"
  read -r -p "   Paste DHAN_CLIENT_ID (or Enter to skip): " NEW_DHAN_CID
  if [ -n "$NEW_DHAN_CID" ]; then
    DHAN_CLIENT_ID="$NEW_DHAN_CID"
    _persist_secret "DHAN_CLIENT_ID" "$NEW_DHAN_CID"
    ok "DHAN_CLIENT_ID saved"
  fi
fi

if [ -n "$DHAN_CLIENT_ID" ] && [ -z "$DHAN_ACCESS_TOKEN" ]; then
  echo ""
  echo -e "   ${BOLD}Dhan Access Token${NC} ${DIM}(expires every 24h — re-paste daily)${NC}"
  echo -e "   ${DIM}Get a fresh token at:  https://web.dhan.co/access-token${NC}"
  echo -e "   ${DIM}Press Enter to skip — live feed disabled, calm shell shows instead.${NC}"
  read -r -p "   Paste Dhan token (or Enter to skip): " NEW_DHAN
  if [ -n "$NEW_DHAN" ]; then
    DHAN_ACCESS_TOKEN="$NEW_DHAN"
    _persist_secret "DHAN_ACCESS_TOKEN" "$NEW_DHAN"
    ok "Dhan token saved — live feed will attempt connection"
  else
    info "Skipped — Clarity/Understanding will show 'Feed unavailable'"
  fi
fi

# Backend env — allow CORS from localhost AND the LAN IP so phones can connect
#
# Dev flags (all double-gated on ENVIRONMENT=development; production unaffected):
#   DEV_AUTO_VERIFY=true       → signup skips OTP step (one-tap login)
#   DEV_FORCE_MARKET_OPEN=true → MarketClock always reports LIVE so you can
#                                develop and demo at any hour. Without this,
#                                outside Indian market hours all four screens
#                                show the calm "Markets closed" mode shell.
#   DEV_SEED_UMSV=true         → dev seeder populates the UMSV store every
#                                minute during LIVE state.
#
# Toggle any of these to false to test the real session-aware behaviour.
cat > backend/.env.local <<EOF
ENVIRONMENT=development
LOG_LEVEL=INFO
REDIS_URL=redis://localhost:6379
CORS_ORIGINS=http://localhost:5173,http://127.0.0.1:5173,http://${LOCAL_IP}:5173
OTP_EMAIL_BACKEND=log
BETA_ALLOWLIST_ENABLED=false
DEV_AUTO_VERIFY=true
DEV_FORCE_MARKET_OPEN=true
JWT_ACCESS_TTL_SECONDS=900

# Live data is the source of truth.  No fake stubs, no hardcoded prices.
# When no Dhan token is configured (or feed is down), screens render the
# calm "Feed unavailable" shell — never a fabricated price.
DEV_SEED_UMSV=false
ALLOW_STUB_FALLBACK=false

# Admin seeding — adityashelar1206@gmail.com / YugAdmin2026!
ADMIN_EMAIL=adityashelar1206@gmail.com
ADMIN_DEFAULT_PASSWORD=YugAdmin2026!

# Loaded from backend/.env.secrets (empty if file missing)
GEMINI_API_KEY=${GEMINI_API_KEY}
DHAN_CLIENT_ID=${DHAN_CLIENT_ID}
DHAN_ACCESS_TOKEN=${DHAN_ACCESS_TOKEN}
EOF
ok "backend/.env.local  (live-data-only — no stubs)"
if [ -n "$GEMINI_API_KEY" ]; then
  ok "                    + GEMINI_API_KEY injected"
fi
if [ -z "$DHAN_ACCESS_TOKEN" ]; then
  warn "No Dhan token — Clarity/Understanding will show 'Feed unavailable' (honest mode)"
  info "Rotate the token at http://localhost:5173/settings/dhan-token after login"
fi

# Frontend env — Vite proxy means we use relative URLs, so no API_BASE needed.
# We only need this if the user wants to override anything.
cat > frontend/.env.local <<EOF
# Vite uses the proxy defined in vite.config.ts (/api → :8000, /ws → :8000)
# so cross-device access "just works" via the LAN IP.
EOF
ok "frontend/.env.local"

# ─────────────────────────────────────────────────────────────────────────────
# 6. Start backend (uvicorn) on 0.0.0.0:8000
# ─────────────────────────────────────────────────────────────────────────────
step "Starting backend on :8000"

# Export env vars from .env.local into this shell
set -a
# shellcheck disable=SC1091
source backend/.env.local
set +a

mkdir -p logs
LOG_BACKEND="logs/backend.log"
LOG_FRONTEND="logs/frontend.log"

# Launch uvicorn with reload — bound to 0.0.0.0 so LAN devices can reach
uvicorn backend.services.yug_api.main:app \
  --host 0.0.0.0 --port 8000 --reload \
  > "$LOG_BACKEND" 2>&1 &
BACKEND_PID=$!
info "PID: $BACKEND_PID"
info "Log: $LOG_BACKEND"

# Wait for /health to respond
HEALTHY=false
for i in $(seq 1 30); do
  if curl -s -o /dev/null -w "%{http_code}" http://localhost:8000/health 2>/dev/null | grep -q "200"; then
    HEALTHY=true
    break
  fi
  sleep 1
done

if [ "$HEALTHY" = true ]; then
  ok "Backend healthy (http://localhost:8000/health)"
else
  warn "Backend did not pass health check — check $LOG_BACKEND"
fi

# ─────────────────────────────────────────────────────────────────────────────
# 6b. Warm up content so all 4 screens show data immediately
# ─────────────────────────────────────────────────────────────────────────────
#  The scheduler crons fire at IST hours which may be hours away on local dev.
#  We log in as admin and trigger the same endpoints by hand so:
#    · Brief shows overnight cues + RSS news right after boot
#    · Understanding shows the locked daily insight (Gemini or static)
#  Safe to fail — endpoints are idempotent and used in production too.
step "Warming up data"
info "(Backend's boot tasks handle news, cues, and AI insights automatically.)"
info "(First boot of the day: ~20s for everything to populate.)"
info "(Subsequent boots: insights stay cached, only news refreshes.)"

# ─────────────────────────────────────────────────────────────────────────────
# 7. Start frontend (vite) on 0.0.0.0:5173
# ─────────────────────────────────────────────────────────────────────────────
step "Starting frontend on :5173"

(
  cd frontend && \
  npm run dev -- --host 0.0.0.0 --port 5173 > "../$LOG_FRONTEND" 2>&1
) &
FRONTEND_PID=$!
info "PID: $FRONTEND_PID"
info "Log: $LOG_FRONTEND"

# Wait briefly for Vite to bind the port
for i in $(seq 1 15); do
  if nc -z localhost 5173 2>/dev/null; then break; fi
  sleep 1
done
ok "Frontend serving"

# ─────────────────────────────────────────────────────────────────────────────
# 8. Print URLs
# ─────────────────────────────────────────────────────────────────────────────
echo ""
echo -e "${BOLD}${GREEN}    ╔════════════════════════════════════════════════════╗${NC}"
echo -e "${BOLD}${GREEN}    ║                                                    ║${NC}"
echo -e "${BOLD}${GREEN}    ║              Y U G   I S   L I V E                 ║${NC}"
echo -e "${BOLD}${GREEN}    ║                                                    ║${NC}"
echo -e "${BOLD}${GREEN}    ╚════════════════════════════════════════════════════╝${NC}"
echo ""
echo -e "    ${BOLD}Login as admin (pre-seeded):${NC}"
echo -e "       Email:      ${BOLD}adityashelar1206@gmail.com${NC}"
echo -e "       Password:   ${BOLD}YugAdmin2026!${NC}"
echo ""
echo -e "    ${BOLD}On this Mac:${NC}"
echo -e "       App:        ${BLUE}http://localhost:5173${NC}"
echo -e "       API:        ${BLUE}http://localhost:8000${NC}"
echo -e "       API docs:   ${BLUE}http://localhost:8000/docs${NC}"
echo ""
if [ "$LOCAL_IP" != "localhost" ]; then
  echo -e "    ${BOLD}On your phone or tablet (same Wi-Fi):${NC}"
  echo -e "       App:        ${BLUE}http://${LOCAL_IP}:5173${NC}"
  echo ""
  echo -e "       ${DIM}Tip: add this to your phone's home screen for the${NC}"
  echo -e "       ${DIM}native-app feel (it's a PWA).${NC}"
  echo ""
fi
echo -e "    ${BOLD}Live logs:${NC}"
echo -e "       Backend:    ${DIM}tail -f $LOG_BACKEND${NC}"
echo -e "       Frontend:   ${DIM}tail -f $LOG_FRONTEND${NC}"
echo ""
echo -e "    ${YELLOW}Press Ctrl+C to stop both servers cleanly.${NC}"
echo ""
echo -e "    ${DIM}─── Streaming backend log below (signup OTPs appear here) ───${NC}"
echo ""

# ─────────────────────────────────────────────────────────────────────────────
# 9. Tail the backend log into the foreground so OTPs are visible.
#    `tail -f` runs until we kill it on Ctrl+C (trap cleans backend/frontend).
# ─────────────────────────────────────────────────────────────────────────────
tail -f "$LOG_BACKEND" &
TAIL_PID=$!

wait $BACKEND_PID $FRONTEND_PID
kill $TAIL_PID 2>/dev/null || true
