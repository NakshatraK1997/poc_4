import type { ScenarioOut, SimulationResult } from '@/lib/api'
import { Card } from '@/components/ui/card'
import { cn } from '@/lib/utils'
import { ConfidenceBadge, EstimateTag, fmt, ImpactChip, UNAVAILABLE } from './shared'

const SCENARIO: Record<ScenarioOut['scenario'], { title: string; hint: string }> = {
  conservative: { title: 'Conservative', hint: 'If things go slowly' },
  expected: { title: 'Expected', hint: 'Most likely' },
  optimistic: { title: 'Optimistic', hint: 'If things go well' },
}

function money(v: number | null | undefined) {
  return v === null || v === undefined ? UNAVAILABLE : v.toLocaleString(undefined, { maximumFractionDigits: 2 })
}

/** One plain line of absolute savings, only from numbers the user entered. */
function savingsLine(sc: ScenarioOut): string | null {
  const v = sc.savings
  if (!v) return null
  const parts: string[] = []
  if (v.time_saved_minutes_per_case !== null) parts.push(`${fmt(v.time_saved_minutes_per_case, ' min')} saved per case`)
  if (v.monthly_time_saved_hours !== null) parts.push(`${fmt(v.monthly_time_saved_hours, ' h')} saved per month`)
  if (v.monthly_cost_saved !== null) parts.push(`${money(v.monthly_cost_saved)} saved per month`)
  return parts.length ? parts.join(' · ') : null
}

function ScenarioCard({ sc }: { sc: ScenarioOut }) {
  const line = savingsLine(sc)
  const name = SCENARIO[sc.scenario]
  return (
    <Card className={cn('space-y-3', sc.scenario === 'expected' && 'border-indigo-300')}>
      <div className="flex items-center justify-between">
        <div>
          <h4 className="text-sm font-semibold">{name.title}</h4>
          <p className="text-xs text-slate-500">{name.hint}</p>
        </div>
        <ConfidenceBadge level={sc.confidence} />
      </div>
      <div className="grid grid-cols-2 gap-2">
        <div>
          <p className="text-2xl font-semibold text-emerald-700">{fmt(sc.time_reduction_pct, '%')}</p>
          <p className="text-xs text-slate-500">less time</p>
        </div>
        <div>
          <p className="text-2xl font-semibold text-emerald-700">{fmt(sc.effort_reduction_pct, '%')}</p>
          <p className="text-xs text-slate-500">less effort</p>
        </div>
      </div>
      {line && <p className="text-xs font-medium text-slate-700">{line}</p>}
      <details className="text-sm">
        <summary className="cursor-pointer text-xs font-medium text-indigo-700">Why this estimate?</summary>
        <p className="mt-2 text-slate-700">{sc.reasoning}</p>
        {sc.assumptions.length > 0 && (
          <ul className="mt-2 list-disc space-y-1 pl-5 text-xs text-slate-600">
            {sc.assumptions.map((a, i) => (
              <li key={i}>{a}</li>
            ))}
          </ul>
        )}
      </details>
    </Card>
  )
}

/** Current (= 100%) vs the future for each scenario. Bar length is relative; labels use real minutes only if the user entered them. */
function Chart({ title, baseMinutes, scenarios, pick }: { title: string; baseMinutes: number | null; scenarios: ScenarioOut[]; pick: (sc: ScenarioOut) => number }) {
  const rows = [
    { label: 'Today', pct: 100, cls: 'bg-slate-400' },
    ...scenarios.map((sc) => ({ label: SCENARIO[sc.scenario].title, pct: 100 - pick(sc), cls: 'bg-emerald-500' })),
  ]
  return (
    <div className="space-y-2">
      <h4 className="text-xs font-medium text-slate-500">{title}</h4>
      {rows.map((r) => (
        <div key={r.label} className="flex items-center gap-2">
          <span className="w-24 text-xs text-slate-500">{r.label}</span>
          <div className="h-3 flex-1 rounded bg-slate-100">
            <div className={cn('h-3 rounded', r.cls)} style={{ width: `${Math.max(r.pct, 0)}%` }} />
          </div>
          <span className="w-20 text-right text-xs text-slate-600">
            {baseMinutes !== null ? fmt((baseMinutes * r.pct) / 100, ' min') : `${fmt(r.pct, '%')}`}
          </span>
        </div>
      ))}
    </div>
  )
}

export default function DashboardPanel({ sim }: { sim: SimulationResult | null }) {
  if (!sim) return null
  const expected = sim.scenarios.find((s) => s.scenario === 'expected')!

  return (
    <div className="space-y-4">
      <Card className="space-y-2">
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="text-sm font-semibold">Result</h3>
          <EstimateTag />
        </div>
        <p className="text-lg font-semibold text-slate-900">
          Expected: about <span className="text-emerald-700">{fmt(expected.time_reduction_pct, '%')}</span> less time and{' '}
          <span className="text-emerald-700">{fmt(expected.effort_reduction_pct, '%')}</span> less effort per case.
        </p>
        <p className="text-sm text-slate-700">{sim.overview}</p>
      </Card>

      <div className="grid gap-3 lg:grid-cols-3">
        {sim.scenarios.map((sc) => (
          <ScenarioCard key={sc.scenario} sc={sc} />
        ))}
      </div>

      <Card className="space-y-4">
        <h3 className="text-sm font-semibold">Today vs after the changes</h3>
        <Chart title="Time per case" baseMinutes={sim.inputs.time_minutes_per_case ?? null} scenarios={sim.scenarios} pick={(sc) => sc.time_reduction_pct} />
        <Chart title="Effort per case" baseMinutes={sim.inputs.effort_minutes_per_case ?? null} scenarios={sim.scenarios} pick={(sc) => sc.effort_reduction_pct} />
        <p className="text-xs text-slate-500">Shorter bar = better. Today is 100%. Add your own numbers above to see minutes instead of percentages.</p>
      </Card>

      <details className="rounded-lg border border-slate-200 bg-white p-4 text-sm">
        <summary className="cursor-pointer text-sm font-medium text-slate-700">More detail: impact of each recommendation</summary>
        <div className="mt-3 space-y-3">
          {sim.recommendations.map((r) => (
            <div key={r.opportunity_id} className="space-y-1 border-t border-slate-100 pt-3 first:border-0 first:pt-0">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-semibold">{r.opportunity_id}</span>
                <ImpactChip label="Time" level={r.time_impact} />
                <ImpactChip label="Effort" level={r.effort_impact} />
                <ImpactChip label="Automation" level={r.automation_impact} />
              </div>
              <p className="text-slate-700">{r.bottleneck_impact}</p>
              <p className="text-xs text-slate-500">{r.reasoning}</p>
            </div>
          ))}
          {sim.unavailable.length > 0 && (
            <ul className="list-disc space-y-1 border-t border-slate-100 pl-5 pt-3 text-xs text-slate-500">
              {sim.unavailable.map((u, i) => (
                <li key={i}>{u}</li>
              ))}
            </ul>
          )}
        </div>
      </details>
    </div>
  )
}
