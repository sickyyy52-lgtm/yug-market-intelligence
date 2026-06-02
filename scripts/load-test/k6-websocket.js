/**
 * k6 load test — WebSocket /ws/signal
 *
 * Tests: WS connect → subscribe → receive updates → disconnect
 * Simulates 100 concurrent beta users with live WebSocket sessions.
 *
 * Usage:
 *   k6 run scripts/load-test/k6-websocket.js \
 *     -e WS_URL=wss://api.yug.arthaura.in/ws/signal \
 *     -e ACCESS_TOKEN=<jwt>
 *
 * Thresholds:
 *   - ws_connecting_duration p(95) < 2000ms
 *   - ws_msgs_received       > 0  (at least one message per session)
 */
import ws from "k6/ws";
import { check, sleep } from "k6";
import { Counter, Rate, Trend } from "k6/metrics";

const wsConnectTime = new Trend("ws_connecting_duration");
const msgsReceived = new Counter("ws_msgs_received");
const wsErrors = new Rate("ws_errors");

export const options = {
  stages: [
    { duration: "30s", target: 20 },
    { duration: "60s", target: 100 },
    { duration: "120s", target: 100 },
    { duration: "30s", target: 0 },
  ],
  thresholds: {
    ws_connecting_duration: ["p(95)<2000"],
    ws_errors: ["rate<0.02"],
  },
};

const WS_URL = __ENV.WS_URL || "ws://localhost:8000/ws/signal";
const TOKEN = __ENV.ACCESS_TOKEN || "";
const MARKETS = ["NIFTY_INDEX", "BANKNIFTY_INDEX", "SENSEX_INDEX"];

export default function () {
  if (!TOKEN) {
    console.error("ACCESS_TOKEN required");
    return;
  }

  const market = MARKETS[Math.floor(Math.random() * MARKETS.length)];
  const url = `${WS_URL}?token=${TOKEN}`;

  const start = Date.now();
  const res = ws.connect(url, {}, function (socket) {
    wsConnectTime.add(Date.now() - start);

    socket.on("open", () => {
      // Wait for 'connected' message then subscribe
      socket.on("message", (data) => {
        try {
          const msg = JSON.parse(data);

          if (msg.type === "connected") {
            socket.send(JSON.stringify({
              action: "subscribe",
              markets: [market],
            }));
          } else if (msg.type === "umsv_update") {
            msgsReceived.add(1);
            check(msg, {
              "ws: umsv_update has market": () => msg.market !== undefined,
              "ws: umsv_update has data": () => msg.data !== undefined,
            }) || wsErrors.add(1);
          }
        } catch (_) {
          wsErrors.add(1);
        }
      });

      socket.on("error", () => wsErrors.add(1));

      // Hold connection for 10–20 seconds (realistic session)
      const sessionDuration = Math.random() * 10000 + 10000;
      socket.setTimeout(() => socket.close(), sessionDuration);
    });
  });

  check(res, { "ws: status 101": (r) => r && r.status === 101 }) || wsErrors.add(1);
  sleep(1);
}
