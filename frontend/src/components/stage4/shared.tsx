import type { ChangeType, Confidence, Impact, Opportunity } from '@/lib/api'
import { cn } from '@/lib/utils'

export const UNAVAILABLE = 'Unavailable'

export function fmt(v: number | null | undefined, unit = ''): string {
  return v === null || v === undefined ? UNAVAILABLE : `${v.toLocaleString(undefined, { maximumFractionDigits: 1 })}${unit}`
}
export function Badge({ className, children }: { className?: string; children: React.ReactNode }) {
  return <span className={cn('rounded-full px-2 py-0.5 text-xs font-medium', className)}>{children}</span>
}

export function EstimateTag() {
  return <Badge className="bg-amber-100 text-amber-800">Estimate</Badge>
}

export const CHANGE_LABEL: Record<ChangeType, string> = {
  unchanged: 'Unchanged',
  ai_assisted: 'AI-assisted',
  automated: 'Automated',
  redesigned: 'Redesigned',
  approval_required: 'Approval required',
  combined: 'Combined',
  removed: 'Removed',
}
export const CHANGE_BADGE: Record<ChangeType, string> = {
  unchanged: 'bg-slate-100 text-slate-600',
  ai_assisted: 'bg-violet-100 text-violet-800',
  automated: 'bg-sky-100 text-sky-800',
  redesigned: 'bg-amber-100 text-amber-800',
  approval_required: 'bg-rose-100 text-rose-800',
  combined: 'bg-fuchsia-100 text-fuchsia-800',
  removed: 'bg-red-100 text-red-800',
}
export const CHANGE_RING: Record<ChangeType, string | undefined> = {
  unchanged: undefined,
  ai_assisted: 'ring-4 ring-violet-400',
  automated: 'ring-4 ring-sky-400',
  redesigned: 'ring-4 ring-amber-400',
  approval_required: 'ring-4 ring-rose-400',
  combined: 'ring-4 ring-fuchsia-400',
  removed: 'ring-4 ring-red-500',
}

export function oppLabel(id: string, opps: Opportunity[]): string {
  const o = opps.find((x) => x.id === id)
  return o ? `${id}: ${o.title}` : id
}

export function ErrorCard({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div className="flex items-center justify-between gap-4 rounded-lg border border-red-200 bg-red-50 p-4 text-sm text-red-700">
      <span>{message}</span>
      {onRetry && (
        <button onClick={onRetry} className="shrink-0 rounded-md bg-red-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-red-700">
          Retry
        </button>
      )}
    </div>
  )
}

export const IMPACT_LABEL: Record<Impact, string> = { none: 'None', low: 'Low', medium: 'Medium', high: 'High' }
const IMPACT_STYLE: Record<Impact, string> = {
  none: 'bg-slate-100 text-slate-600',
  low: 'bg-sky-100 text-sky-800',
  medium: 'bg-indigo-100 text-indigo-800',
  high: 'bg-emerald-100 text-emerald-800',
}

/** Qualitative impact chip, e.g. "Time: High". Always qualitative; numbers live elsewhere. */
export function ImpactChip({ label, level }: { label: string; level: Impact }) {
  return <Badge className={IMPACT_STYLE[level]}>{label}: {IMPACT_LABEL[level]}</Badge>
}

const CONF_STYLE: Record<Confidence, string> = {
  low: 'bg-amber-100 text-amber-800',
  medium: 'bg-slate-100 text-slate-700',
  high: 'bg-emerald-100 text-emerald-800',
}
export function ConfidenceBadge({ level }: { level: Confidence }) {
  return <Badge className={CONF_STYLE[level]}>Confidence: {level}</Badge>
}
