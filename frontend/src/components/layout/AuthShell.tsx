import type { ReactNode } from 'react'
import { Reveal } from '@/components/ui/Motion'
import { YugMark } from '@/components/ui/YugMark'

interface AuthShellProps {
  title: string
  subtitle: string
  children: ReactNode
  footer?: ReactNode
}

export function AuthShell({ title, subtitle, children, footer }: AuthShellProps) {
  return (
    <div className="min-h-dvh bg-canvas px-4 py-8">
      <div className="mx-auto flex min-h-[calc(100dvh-4rem)] max-w-md items-center">
        <Reveal className="auth-card w-full p-8 sm:p-10">
          <YugMark className="mb-10" />

          <div className="mb-8 text-center">
            <h1 className="text-3xl font-semibold tracking-tight text-ink">
              {title}
            </h1>
            <p className="mt-3 text-sm leading-6 text-text-secondary">
              {subtitle}
            </p>
          </div>

          {children}

          {footer ? <div className="mt-8">{footer}</div> : null}
        </Reveal>
      </div>
    </div>
  )
}
