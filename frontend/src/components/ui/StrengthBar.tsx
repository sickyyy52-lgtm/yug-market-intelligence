import type { SignalState, StrengthBucket } from '@/lib/types'
import { STATE_COLORS } from '@/lib/types'

const BUCKET_LABELS: Record<StrengthBucket, string> = {
  VERY_STRONG: 'Very Strong',
  STRONG: 'Strong',
  MODERATE: 'Moderate',
  WEAK: 'Weak',
  UNCLEAR: 'Unclear',
}

interface Props {
  dots: number
  bucket: StrengthBucket
  state: SignalState
  streakDays?: number
}

export function StrengthBar({ dots, bucket, state, streakDays }: Props) {
  const color = STATE_COLORS[state].text

  return (
    <div className="flex items-center gap-2 font-sans text-sm" style={{ color }}>
      <span className="flex gap-1">
        {Array.from({ length: 5 }).map((_, i) => (
          <span
            key={i}
            className="strength-dot"
            style={{
              background: i < dots ? color : '#D9E8F3',
            }}
          />
        ))}
      </span>
      <span className="font-medium">{BUCKET_LABELS[bucket]}</span>
      {streakDays && streakDays > 1 && (
        <span className="text-text-secondary">· Day {streakDays}</span>
      )}
    </div>
  )
}
