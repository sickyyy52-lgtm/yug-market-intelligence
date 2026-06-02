# Yug Load Tests (k6)

## Prerequisites

```bash
brew install k6   # macOS
# or: https://k6.io/docs/getting-started/installation/
```

## Test scripts

| Script | Purpose | Peak load |
|---|---|---|
| `k6-auth.js` | Full auth flow: OTP → verify → refresh → logout | 50 VUs |
| `k6-signal.js` | Signal API read path (most frequent call) | 200 VUs |
| `k6-websocket.js` | WebSocket connection + subscribe + receive | 100 VUs |

## Running against staging

```bash
# Auth flow (requires dev mode API with OTP_EMAIL_BACKEND=log)
k6 run k6-auth.js \
  -e API_URL=https://api-staging.yug.arthaura.in/api/v1 \
  -e TEST_EMAIL=loadtest@arthaura.in \
  -e TEST_OTP=<otp-from-server-logs>

# Signal read (requires a valid JWT)
k6 run k6-signal.js \
  -e API_URL=https://api-staging.yug.arthaura.in/api/v1 \
  -e ACCESS_TOKEN=<jwt>

# WebSocket
k6 run k6-websocket.js \
  -e WS_URL=wss://api-staging.yug.arthaura.in/ws/signal \
  -e ACCESS_TOKEN=<jwt>
```

## Beta launch targets

| Metric | Target |
|---|---|
| Signal API p95 latency | < 200ms |
| Signal API p99 latency | < 500ms |
| Auth flow p95 latency | < 500ms |
| WS connect p95 | < 2s |
| Error rate (all) | < 1% |
| Concurrent WS sessions | 100+ without degradation |
