import type { ScenarioName, SimulationResult } from '@/lib/api'
import { Card } from '@/components/ui/card'
import { cn } from '@/lib/utils'
import { Badge, UNAVAILABLE } from './shared'
import { summariseScenario, type SummaryBasis } from './scenarioSummary'

const SCENARIOS: { key: ScenarioName; title: string }[] = [
  { key: 'conservative', title: 'Conservative' },
  { key: 'expected', title: 'Expected' },
  { key: 'optimistic', title: 'Optimistic' },
]

const BASIS_NOTE: Record<SummaryBasis, string> = {
  user_inputs: 'Based on the time per case you entered.',
  sop_durations: 'Based on the step durations stated in the SOP.',
  percent_only: 'No minutes available: enter your own numbers above to see minutes. Only the AI percentage is shown.',
}

function minutes(v: number | null, unit: string): string {
  return v === null ? UNAVAILABLE : `${v.toLocaleString(undefined, { maximumFractionDigits: 2 })} ${unit}`
}

function Stat({ label, value, strong }: { label: string; value: string; strong?: boolean }) {
  return (
    <div className="rounded-md bg-slate-50 p-3">
      <p className="text-xs text-slate-500">{label}</p>
      <p className={cn('mt-1 text-lg font-semibold', strong ? 'text-emerald-700' : 'text-slate-900')}>{value}</p>
    </div>
  )
}

/** Plain-language summary of one scenario's time saving. Reads the same simulation result as the chart and the assessment report. */
export default function ScenarioSummaryCard({
  sim,
  processName,
  selected,
  onSelect,
}: {
  sim: SimulationResult
  processName: string
  selected: ScenarioName
  onSelect: (s: ScenarioName) => void
}) {
  const summary = summariseScenario(sim, selected)
  if (!summary) return null
  const title = SCENARIOS.find((s) => s.key === selected)!.title

  return (
    <Card className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h3 className="text-sm font-semibold">Results summary</h3>
        <div role="radiogroup" aria-label="Scenario" className="inline-flex rounded-md border border-slate-200 bg-slate-50 p-0.5">
          {SCENARIOS.map((s) => (
            <button
              key={s.key}
              type="button"
              role="radio"
              aria-checked={selected === s.key}
              onClick={() => onSelect(s.key)}
              className={cn(
                'rounded px-3 py-1 text-xs font-medium',
                selected === s.key ? 'bg-white text-indigo-700 shadow-sm' : 'text-slate-500 hover:text-slate-800',
              )}
            >
              {s.title}
            </button>
          ))}
        </div>
      </div>

      <div className="space-y-1" aria-live="polite">
        <p className="flex flex-wrap items-center gap-2 text-sm text-slate-700">
          Selected scenario: <strong>{title}</strong>
          <Badge className="bg-indigo-50 text-indigo-700">{title}</Badge>
        </p>
        <p className="text-sm text-slate-700">
          Process: <strong>{processName}</strong>
        </p>
      </div>

      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <Stat label="Current time" value={minutes(summary.currentMinutes, 'min')} />
        <Stat label="Projected time" value={minutes(summary.projectedMinutes, 'min')} />
        <Stat label="Time saved" value={minutes(summary.savedMinutes, 'minutes')} strong />
        <Stat
          label="Reduction"
          value={summary.reductionPct === null ? UNAVAILABLE : `${summary.reductionPct.toLocaleString(undefined, { maximumFractionDigits: 1 })}%`}
          strong
        />
      </div>

      <div className="space-y-1 text-xs text-slate-500">
        <p>
          {BASIS_NOTE[summary.basis]}
          {summary.basis === 'sop_durations' &&
            summary.stepsWithDuration !== null &&
            summary.stepsTotal !== null &&
            summary.stepsWithDuration < summary.stepsTotal &&
            ` Covers ${summary.stepsWithDuration} of ${summary.stepsTotal} steps (only steps with a duration in minutes or hours).`}
        </p>
        <p>Illustrative figures from the simulation, not measured results.</p>
      </div>
    </Card>
  )
}
