/**
 * k6 load test — Signal API (primary read path)
 *
 * Tests: GET /signal/{market_id} — the most frequent API call from Clarity screen.
 * Simulates 200 concurrent beta users polling signal state.
 *
 * Usage:
 *   k6 run scripts/load-test/k6-signal.js \
 *     -e API_URL=https://api.yug.arthaura.in/api/v1 \
 *     -e ACCESS_TOKEN=<jwt>
 *
 * Thresholds (beta baseline):
 *   - http_req_duration p(95) < 200ms  (Redis cache hit should be fast)
 *   - http_req_duration p(99) < 500ms
 *   - http_req_failed   < 0.5%
 */
import http from "k6/http";
import { check, sleep } from "k6";
import { Rate, Counter } from "k6/metrics";

const errorRate = new Rate("signal_errors");
const cacheHits = new Counter("signal_cache_hits");

export const options = {
  stages: [
    { duration: "20s", target: 50 },   // ramp up
    { duration: "60s", target: 200 },  // beta peak: 200 concurrent users
    { duration: "120s", target: 200 }, // hold
    { duration: "20s", target: 0 },    // ramp down
  ],
  thresholds: {
    http_req_duration: ["p(95)<200", "p(99)<500"],
    http_req_failed: ["rate<0.005"],
    signal_errors: ["rate<0.005"],
  },
};

const API = __ENV.API_URL || "http://localhost:8000/api/v1";
const TOKEN = __ENV.ACCESS_TOKEN || "";
const MARKETS = ["NIFTY_INDEX", "BANKNIFTY_INDEX", "SENSEX_INDEX"];

export default function () {
  if (!TOKEN) {
    console.error("ACCESS_TOKEN env var required");
    return;
  }

  const market = MARKETS[Math.floor(Math.random() * MARKETS.length)];
  const headers = { Authorization: `Bearer ${TOKEN}` };

  // Primary signal fetch
  const r = http.get(`${API}/signal/${market}`, { headers });

  const ok = check(r, {
    "signal: status 200 or 503": (res) => res.status === 200 || res.status === 503,
    "signal: response under 500ms": (res) => res.timings.duration < 500,
  });
  if (!ok) errorRate.add(1);

  if (r.status === 200) {
    const data = r.json();
    check(r, {
      "signal: signal_state present": () => data.signal_state !== undefined,
      "signal: valid state value": () =>
        ["BULLISH", "BEARISH", "NEUTRAL", "STAND_ASIDE"].includes(data.signal_state),
    }) || errorRate.add(1);
    cacheHits.add(1);
  }

  // Occasional why-bullets fetch (10% of requests)
  if (Math.random() < 0.1) {
    const whyR = http.get(`${API}/signal/${market}/why`, { headers });
    check(whyR, {
      "why: status 200 or 503": (res) => res.status === 200 || res.status === 503,
    }) || errorRate.add(1);
  }

  sleep(Math.random() * 2 + 0.5); // 0.5–2.5s think time between polls
}
