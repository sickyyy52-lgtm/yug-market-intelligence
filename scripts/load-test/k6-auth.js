/**
 * k6 load test — immediate signup flow
 *
 * Tests: signup ? refresh ? logout
 *
 * Usage:
 *   k6 run scripts/load-test/k6-auth.js \
 *     -e API_URL=https://api.yug.arthaura.in/api/v1 \
 *     -e TEST_EMAIL_PREFIX=loadtest \
 *     -e TEST_PASSWORD=LoadPass123
 */
import http from "k6/http";
import { check, sleep } from "k6";
import { Rate, Trend } from "k6/metrics";

const errorRate = new Rate("errors");
const signupDuration = new Trend("signup_duration_ms");

export const options = {
  stages: [
    { duration: "30s", target: 10 },
    { duration: "60s", target: 50 },
    { duration: "120s", target: 50 },
    { duration: "30s", target: 0 },
  ],
  thresholds: {
    http_req_duration: ["p(95)<500"],
    http_req_failed: ["rate<0.01"],
    errors: ["rate<0.01"],
  },
};

const API = __ENV.API_URL || "http://localhost:8000/api/v1";
const EMAIL_PREFIX = __ENV.TEST_EMAIL_PREFIX || "loadtest";
const PASSWORD = __ENV.TEST_PASSWORD || "LoadPass123";
const headers = { "Content-Type": "application/json" };

function buildEmail() {
  return `${EMAIL_PREFIX}+${__VU}-${__ITER}@arthaura.in`;
}

export default function () {
  const email = buildEmail();
  const signupPayload = {
    full_name: `Load Test ${__VU}`,
    email,
    phone_number: "+91 99999 99999",
    password: PASSWORD,
  };

  const start = Date.now();
  const signupReq = http.post(
    `${API}/auth/signup`,
    JSON.stringify(signupPayload),
    { headers },
  );
  signupDuration.add(Date.now() - start);

  const signedUp = check(signupReq, {
    "signup: status 200": (r) => r.status === 200,
    "signup: access_token present": (r) => JSON.parse(r.body).access_token !== undefined,
    "signup: refresh_token present": (r) => JSON.parse(r.body).refresh_token !== undefined,
  });
  if (!signedUp) {
    errorRate.add(1);
    return;
  }

  const tokens = JSON.parse(signupReq.body);
  sleep(0.2);

  const refreshReq = http.post(
    `${API}/auth/refresh`,
    JSON.stringify({ refresh_token: tokens.refresh_token }),
    { headers },
  );
  const refreshed = check(refreshReq, {
    "refresh: status 200": (r) => r.status === 200,
    "refresh: new access_token": (r) => JSON.parse(r.body).access_token !== undefined,
  });
  if (!refreshed) {
    errorRate.add(1);
    return;
  }

  const newTokens = JSON.parse(refreshReq.body);
  sleep(0.2);

  const logoutReq = http.post(
    `${API}/auth/logout`,
    JSON.stringify({ refresh_token: newTokens.refresh_token }),
    { headers: { ...headers, Authorization: `Bearer ${newTokens.access_token}` } },
  );
  check(logoutReq, {
    "logout: status 204": (r) => r.status === 204,
  }) || errorRate.add(1);

  sleep(1);
}
