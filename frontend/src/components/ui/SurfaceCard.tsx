import type { HTMLAttributes, ReactNode } from 'react'
import { cn } from '@/lib/cn'

interface SurfaceCardProps extends HTMLAttributes<HTMLDivElement> {
  children: ReactNode
  muted?: boolean
}

export function SurfaceCard({
  children,
  className,
  muted = false,
  ...props
}: SurfaceCardProps) {
  return (
    <div
      className={cn(
        muted ? 'dashboard-muted-card' : 'dashboard-card',
        className,
      )}
      {...props}
    >
      {children}
    </div>
  )
}
