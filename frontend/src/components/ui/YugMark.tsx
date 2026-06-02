import { cn } from '@/lib/cn'

interface YugMarkProps {
  compact?: boolean
  className?: string
}

export function YugMark({ compact = false, className }: YugMarkProps) {
  return (
    <div className={cn(compact ? 'flex items-center gap-3' : 'text-center', className)}>
      <div className="text-lg font-semibold tracking-[0.28em] text-ink">
        YUG
      </div>
      {!compact && (
        <p className="mt-2 text-sm text-text-secondary">
          Market Intelligence
        </p>
      )}
    </div>
  )
}
