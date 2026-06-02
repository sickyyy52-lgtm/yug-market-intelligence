/**
 * Calm mode shells — what users see on Clarity/Planner when the market is closed.
 *
 * Rule (your directive): UX stays simple.  These are intentionally small,
 * honest, minimal — not full alternative experiences.  Brief and Understanding
 * remain accessible all the time; only Clarity and Planner block.
 */
import type { MarketClockInfo, SessionStateName } from '@/lib/types'

interface ShellProps {
  screen: 'clarity' | 'planner'
  clock: MarketClockInfo
}

function Shell({ icon, title, body, footer }: {
  icon: string
  title: string
  body: string
  footer?: string
}) {
  return (
    <div className="max-w-content mx-auto px-6 py-16 animate-fade-in">
      <div className="rounded-2xl border border-border-subtle p-10 text-center">
        <div className="mb-6 text-3xl opacity-60" aria-hidden>{icon}</div>
        <h1 className="font-serif text-2xl text-ink mb-3 leading-snug">{title}</h1>
        <p className="font-serif text-base text-text-secondary leading-relaxed max-w-md mx-auto">
          {body}
        </p>
        {footer && (
          <p className="font-sans text-xs text-text-secondary mt-6 opacity-70">
            {footer}
          </p>
        )}
      </div>
    </div>
  )
}

export function ModeShell({ screen, clock }: ShellProps) {
  const open = clock.next_open_label ?? 'next session'
  const lastClose = clock.last_close_ist ? formatClockMoment(clock.last_close_ist) : null

  switch (clock.state) {
    case 'WEEKEND':
      return (
        <Shell
          icon="⏱"
          title="Markets are closed for the weekend"
          body={
            screen === 'clarity'
              ? `Yug is quiet on weekends — there's no live market to read. Live signal resumes ${open}.`
              : `The Trade Planner is offline when markets are closed. It returns ${open}.`
          }
          footer="In the meantime, the Daily Brief and Understanding screens are open."
        />
      )

    case 'HOLIDAY':
      return (
        <Shell
          icon="⏱"
          title={clock.holiday_name
            ? `Exchange holiday — ${clock.holiday_name}`
            : 'Exchange holiday'}
          body={`NSE and BSE are closed today. Yug resumes ${open}.`}
          footer="Honesty over activity — no fake signals on a holiday."
        />
      )

    case 'PRE_OPEN':
      return (
        <Shell
          icon="▶"
          title="Pre-open auction"
          body={
            screen === 'clarity'
              ? `Live read begins at 9:15 AM IST. We don't speculate during the auction window.`
              : `The Trade Planner activates after the live read forms — 9:30 AM IST.`
          }
        />
      )

    case 'CALIBRATING':
      return (
        <Shell
          icon="⏸"
          title="Calibrating"
          body={
            screen === 'clarity'
              ? `Live read forms by 9:30 AM IST. Yug is waking up — no direction called yet.`
              : `Planner activates once the live read is established (9:30 AM IST).`
          }
        />
      )

    case 'OFF_HOURS':
      return (
        <Shell
          icon="⏱"
          title="Markets closed"
          body={`Yug resumes ${open}.`}
          footer="No signal generation outside live hours."
        />
      )

    case 'POST_CLOSE':
      return (
        <Shell
          icon="⏱"
          title="Market closed"
          body={
            screen === 'clarity'
              ? `Today's live read is complete. Clarity resumes ${open}.`
              : `Today's planner is complete. It returns ${open}.`
          }
          footer={lastClose ? `Last close: ${lastClose}` : 'No signal generation outside live hours.'}
        />
      )

    case 'EVENING_DIGEST':
      return (
        <Shell
          icon="⏱"
          title={screen === 'clarity' ? 'Evening digest' : 'Recap'}
          body={
            screen === 'clarity'
              ? `Markets are closed. Yug's last context holds until live clarity resumes ${open}.`
              : `Today's session is closed. Planner returns ${open}.`
          }
          footer={lastClose ? `Last close: ${lastClose}` : 'Daily Brief and Understanding remain available.'}
        />
      )

    case 'EVENT_BLACKOUT':
      return (
        <Shell
          icon="⚠"
          title={clock.blackout
            ? `Paused for ${clock.blackout.event_name}`
            : 'Paused for scheduled event'}
          body={
            clock.blackout
              ? `Yug stays quiet during ${clock.blackout.category} announcement windows. The pause ends shortly after the event.`
              : 'Yug stays quiet during high-impact event windows. The pause typically lasts 30 minutes.'
          }
          footer={
            clock.blackout
              ? `Window: ${formatHHMM(clock.blackout.starts_at)} – ${formatHHMM(clock.blackout.ends_at)} IST`
              : undefined
          }
        />
      )

    case 'FEED_UNAVAILABLE':
      return (
        <Shell
          icon="⚠"
          title="Live feed unavailable"
          body="Yug can't see the market right now. The last frozen read is preserved."
        />
      )

    case 'HALTED':
      return (
        <Shell
          icon="🛑"
          title="Trading halted"
          body="The exchange has halted trading. Yug is paused until the bourse reopens."
        />
      )

    default:
      return (
        <Shell
          icon="·"
          title="Loading"
          body="Checking market state…"
        />
      )
  }
}

/** Subset of states for which Clarity + Planner show the mode shell. */
export const CLOSED_STATES: SessionStateName[] = [
  'WEEKEND', 'HOLIDAY', 'PRE_OPEN', 'OFF_HOURS', 'POST_CLOSE', 'EVENING_DIGEST',
  'EVENT_BLACKOUT', 'FEED_UNAVAILABLE', 'HALTED',
]

function formatHHMM(iso: string): string {
  try {
    const d = new Date(iso)
    return d.toLocaleTimeString('en-IN', {
      hour: '2-digit', minute: '2-digit', hour12: false,
      timeZone: 'Asia/Kolkata',
    })
  } catch {
    return iso
  }
}

function formatClockMoment(iso: string): string {
  try {
    const d = new Date(iso)
    return d.toLocaleString('en-IN', {
      day: 'numeric',
      month: 'short',
      hour: '2-digit',
      minute: '2-digit',
      hour12: true,
      timeZone: 'Asia/Kolkata',
    })
  } catch {
    return iso
  }
}
