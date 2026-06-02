import type { InputHTMLAttributes, ReactNode } from 'react'
import { cn } from '@/lib/cn'

interface TextFieldProps extends InputHTMLAttributes<HTMLInputElement> {
  label: string
  hint?: ReactNode
}

export function TextField({ label, hint, className, ...props }: TextFieldProps) {
  return (
    <label className="block">
      <span className="mb-2 block text-xs font-semibold uppercase tracking-[0.2em] text-text-secondary">
        {label}
      </span>
      <div className="field-shell">
        <input className={cn('field-input', className)} {...props} />
      </div>
      {hint ? (
        <span className="mt-2 block text-xs leading-5 text-text-secondary">
          {hint}
        </span>
      ) : null}
    </label>
  )
}
