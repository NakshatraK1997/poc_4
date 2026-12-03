import type { ButtonHTMLAttributes, Ref } from 'react'
import { cn } from '@/lib/utils'

export function Button({
  className,
  ref,
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { ref?: Ref<HTMLButtonElement> }) {
  return (
    <button
      ref={ref}
      className={cn(
        'inline-flex items-center justify-center rounded-md bg-indigo-600 px-4 py-2 text-sm font-medium text-white transition hover:bg-indigo-700 disabled:opacity-50',
        className,
      )}
      {...props}
    />
  )
}
