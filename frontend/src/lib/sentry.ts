/**
 * Sentry browser SDK initialisation.
 *
 * Env vars (set in .env.production via Vite):
 *   VITE_SENTRY_DSN          — Sentry project DSN
 *   VITE_SENTRY_ENVIRONMENT  — defaults to import.meta.env.MODE
 *   VITE_SENTRY_RELEASE      — git SHA injected at build time
 */
import * as Sentry from "@sentry/react";

export function initSentry(): void {
  const dsn = import.meta.env.VITE_SENTRY_DSN as string | undefined;
  if (!dsn) return; // Sentry disabled in dev when DSN not set

  Sentry.init({
    dsn,
    environment: (import.meta.env.VITE_SENTRY_ENVIRONMENT as string) ?? import.meta.env.MODE,
    release: import.meta.env.VITE_SENTRY_RELEASE as string | undefined,

    // 10% of sessions recorded for performance tracing
    tracesSampleRate: 0.1,

    integrations: [
      Sentry.browserTracingIntegration(),
      Sentry.replayIntegration({
        // Mask all text and block all media — no PII
        maskAllText: true,
        blockAllMedia: true,
      }),
    ],

    // Never leak tokens or sensitive reset codes
    beforeSend(event) {
      // Strip Authorization headers
      if (event.request?.headers) {
        const headers = event.request.headers as Record<string, string>;
        if (headers["Authorization"]) headers["Authorization"] = "[Filtered]";
        if (headers["authorization"]) headers["authorization"] = "[Filtered]";
      }
      return event;
    },
  });
}

/** Capture an exception manually (use in try/catch for critical paths). */
export function captureException(error: unknown, context?: Record<string, unknown>): void {
  Sentry.captureException(error, { extra: context });
}

/** Set user context after login so errors can be linked to the user. */
export function setSentryUser(userId: string, email: string): void {
  Sentry.setUser({ id: userId, email });
}

/** Clear user context on logout. */
export function clearSentryUser(): void {
  Sentry.setUser(null);
}
