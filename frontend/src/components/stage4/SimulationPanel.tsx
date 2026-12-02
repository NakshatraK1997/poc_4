import { useState } from 'react'
import { CheckCircle2, Circle, Loader2, Sparkles } from 'lucide-react'
import type { Opportunity, SimulationInputs } from '@/lib/api'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { cn } from '@/lib/utils'
import { Badge } from './shared'

export type Progress = 'simulation' | 'future' | null

const STEPS: { key: Exclude<Progress, null>; label: string }[] = [
  { key: 'simulation', label: 'Analysing accepted recommendations and estimating impact' },
  { key: 'future', label: 'Building the future-state workflow' },
]

const FIELDS: { key: keyof SimulationInputs; label: string; hint: string }[] = [
  { key: 'monthly_volume', label: 'Cases per month', hint: 'e.g. 200' },
  { key: 'time_minutes_per_case', label: 'Total time per case (minutes)', hint: 'e.g. 60' },
  { key: 'effort_minutes_per_case', label: 'Total effort per case (person-minutes)', hint: 'e.g. 40' },
  { key: 'labour_cost_per_hour', label: 'Labour cost per hour', hint: 'e.g. 30' },
]

export default function SimulationPanel({
  accepted,
  saved,
  hasResult,
  progress,
  onGenerate,
}: {
  accepted: Opportunity[]
  saved: SimulationInputs | null
  hasResult: boolean
  progress: Progress
  onGenerate: (inputs: SimulationInputs) => void
}) {
  const [values, setValues] = useState<Record<string, string>>(() =>
    Object.fromEntries(FIELDS.map((f) => [f.key, saved?.[f.key] != null ? String(saved[f.key]) : ''])),
  )
  const parsed = Object.fromEntries(FIELDS.map((f) => [f.key, values[f.key].trim() === '' ? null : Number(values[f.key])])) as Record<string, number | null>
  const invalid = FIELDS.some((f) => parsed[f.key] !== null && !(parsed[f.key]! > 0))
  if (!accepted.length)
    return (
      <Card className="text-sm text-slate-600">
        No recommendations are accepted yet. Accept at least one recommendation above; rejected and pending ones are never used.
      </Card>
    )

  const running = progress !== null
  const at = STEPS.findIndex((s) => s.key === progress)

  return (
    <Card className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="space-y-2">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-sm font-semibold">{accepted.length} accepted recommendation(s)</h3>
            {accepted.map((o) => (
              <Badge key={o.id} className="bg-emerald-100 text-emerald-800">{o.id}</Badge>
            ))}
          </div>
          <p className="max-w-2xl text-sm text-slate-600">
            Click the button and the AI estimates how much faster and easier the process gets. Nothing else is needed.
          </p>
        </div>
        <Button onClick={() => onGenerate(parsed)} disabled={running || invalid}>
          {running ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : <Sparkles className="mr-2 h-4 w-4" />}
          {running ? 'Generating...' : hasResult ? 'Regenerate AI Simulation' : 'Generate AI Simulation'}
        </Button>
      </div>

      <details className="text-sm" open={Object.values(values).some((v) => v !== '')}>
        <summary className="cursor-pointer text-xs font-medium text-indigo-700">Add your own numbers for exact savings (optional)</summary>
      <div className="grid gap-3 pt-3 sm:grid-cols-2 lg:grid-cols-4">
        {FIELDS.map((f) => (
          <label key={f.key} className="space-y-1 text-xs font-medium text-slate-600">
            {f.label}
            <input
              type="number"
              min="0"
              step="any"
              inputMode="decimal"
              value={values[f.key]}
              placeholder={f.hint}
              disabled={running}
              onChange={(e) => setValues({ ...values, [f.key]: e.target.value })}
              className="w-full rounded-md border border-slate-300 px-2 py-1.5 text-sm font-normal text-slate-900"
            />
          </label>
        ))}
      </div>
      {invalid && <p className="text-xs text-red-600">Enter numbers greater than zero, or leave a field empty.</p>}
      </details>

      {running && (
        <ol className="space-y-2 text-sm" aria-live="polite">
          {STEPS.map((s, i) => (
            <li key={s.key} className={cn('flex items-center gap-2', i > at && 'text-slate-400')}>
              {i < at ? (
                <CheckCircle2 className="h-4 w-4 text-emerald-600" />
              ) : i === at ? (
                <Loader2 className="h-4 w-4 animate-spin text-indigo-600" />
              ) : (
                <Circle className="h-4 w-4" />
              )}
              {s.label}
            </li>
          ))}
          <li className="text-xs text-slate-500">This can take up to a minute or two.</li>
        </ol>
      )}
    </Card>
  )
}
