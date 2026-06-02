import type { CSSProperties, HTMLAttributes, ReactNode } from 'react'
import { cn } from '@/lib/cn'

interface MotionProps extends HTMLAttributes<HTMLDivElement> {
  children: ReactNode
  delay?: number
}

function withDelay(style: CSSProperties | undefined, delay?: number): CSSProperties | undefined {
  if (!delay) return style
  return { ...style, animationDelay: `${delay}ms` }
}

export function Reveal({ children, className, delay, style, ...props }: MotionProps) {
  return (
    <div
      className={cn('motion-reveal', className)}
      style={withDelay(style, delay)}
      {...props}
    >
      {children}
    </div>
  )
}

export function SoftRise({ children, className, delay, style, ...props }: MotionProps) {
  return (
    <div
      className={cn('motion-soft-rise', className)}
      style={withDelay(style, delay)}
      {...props}
    >
      {children}
    </div>
  )
}

export function PageTransition({
  children,
  className,
  delay,
  style,
  ...props
}: MotionProps) {
  return (
    <div
      className={cn('motion-page', className)}
      style={withDelay(style, delay)}
      {...props}
    >
      {children}
    </div>
  )
}
