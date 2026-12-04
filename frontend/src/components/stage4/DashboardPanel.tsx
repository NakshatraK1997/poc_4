import type { ScenarioName, ScenarioOut, SimulationResult } from '@/lib/api'
import { Card } from '@/components/ui/card'
import { cn } from '@/lib/utils'
import ScenarioSummaryCard from './ScenarioSummaryCard'
import { getScenario, stepBreakdown } from './scenarioSummary'
import { Badge, ConfidenceBadge, EstimateTag, fmt, ImpactChip, UNAVAILABLE } from './shared'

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

function ScenarioCard({ sc, selected, onSelect }: { sc: ScenarioOut; selected: boolean; onSelect: () => void }) {
  const line = savingsLine(sc)
  const name = SCENARIO[sc.scenario]
  return (
    <Card
      onClick={onSelect}
      data-selected={selected}
      className={cn('cursor-pointer space-y-3 transition', selected ? 'border-indigo-500 ring-2 ring-indigo-200' : 'hover:border-indigo-300')}
    >
      <div className="flex items-center justify-between gap-2">
        <button type="button" aria-pressed={selected} onClick={onSelect} className="text-left">
          <span className="block text-sm font-semibold">
            {name.title}
            {selected && <Badge className="ml-2 bg-indigo-50 text-indigo-700">Selected</Badge>}
          </span>
          <span className="block text-xs text-slate-500">{name.hint}</span>
        </button>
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
      <details className="text-sm" onClick={(e) => e.stopPropagation()}>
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

/** Current (= 100%) vs the future for each scenario; the selected scenario is emphasised. Labels use real minutes only if the user entered them. */
function Chart({
  title,
  baseMinutes,
  scenarios,
  pick,
  selected,
  onSelect,
}: {
  title: string
  baseMinutes: number | null
  scenarios: ScenarioOut[]
  pick: (sc: ScenarioOut) => number
  selected: ScenarioName
  onSelect: (s: ScenarioName) => void
}) {
  const rows = [
    { key: null, label: 'Today', pct: 100, cls: 'bg-slate-400' },
    ...scenarios.map((sc) => ({
      key: sc.scenario,
      label: SCENARIO[sc.scenario].title,
      pct: 100 - pick(sc),
      cls: sc.scenario === selected ? 'bg-emerald-600' : 'bg-emerald-200',
    })),
  ]
  return (
    <div className="space-y-2">
      <h4 className="text-xs font-medium text-slate-500">{title}</h4>
      {rows.map((r) => {
        const active = r.key === selected
        const content = (
          <>
            <span className={cn('w-24 text-left text-xs', active ? 'font-semibold text-slate-900' : 'text-slate-500')}>{r.label}</span>
            <div className="h-3 flex-1 rounded bg-slate-100">
              <div className={cn('h-3 rounded', r.cls)} style={{ width: `${Math.max(r.pct, 0)}%` }} />
            </div>
            <span className={cn('w-20 text-right text-xs', active ? 'font-semibold text-slate-900' : 'text-slate-600')}>
              {baseMinutes !== null ? fmt((baseMinutes * r.pct) / 100, ' min') : `${fmt(r.pct, '%')}`}
            </span>
          </>
        )
        return r.key === null ? (
          <div key={r.label} className="flex items-center gap-2">
            {content}
          </div>
        ) : (
          <button
            key={r.label}
            type="button"
            aria-pressed={active}
            onClick={() => onSelect(r.key)}
            className="flex w-full items-center gap-2 rounded hover:bg-slate-50"
          >
            {content}
          </button>
        )
      })}
    </div>
  )
}

/** Everything specific to the selected scenario: why, assumptions, savings, and the per-step arithmetic. */
function ScenarioDetail({ sim, sc }: { sim: SimulationResult; sc: ScenarioOut }) {
  const rows = stepBreakdown(sim, sc.scenario)
  const line = savingsLine(sc)
  return (
    <Card className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-sm font-semibold">Details: {SCENARIO[sc.scenario].title} scenario</h3>
        <ConfidenceBadge level={sc.confidence} />
        <ImpactChip label="Time" level={sc.time_impact} />
        <ImpactChip label="Effort" level={sc.effort_impact} />
        <ImpactChip label="Efficiency" level={sc.efficiency_impact} />
      </div>
      <p className="text-sm text-slate-700">{sc.summary}</p>
      <p className="text-xs text-slate-600">{sc.reasoning}</p>
      {line && <p className="text-xs font-medium text-slate-700">{line}</p>}
      {sc.assumptions.length > 0 && (
        <ul className="list-disc space-y-1 pl-5 text-xs text-slate-600">
          {sc.assumptions.map((a, i) => (
            <li key={i}>{a}</li>
          ))}
        </ul>
      )}
      {rows.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="text-slate-500">
              <tr>
                <th className="py-1 pr-3 font-medium">Step</th>
                <th className="py-1 pr-3 font-medium">Current</th>
                <th className="py-1 pr-3 font-medium">Reduction</th>
                <th className="py-1 pr-3 font-medium">Saved</th>
                <th className="py-1 font-medium">Projected</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.stepId} className="border-t border-slate-100">
                  <td className="py-1 pr-3">{r.stepId}: {r.name}</td>
                  <td className="py-1 pr-3">{fmt(r.currentMinutes, ' min')}</td>
                  <td className="py-1 pr-3">{fmt(r.reductionPct, '%')}</td>
                  <td className="py-1 pr-3">{fmt(r.savedMinutes, ' min')}</td>
                  <td className="py-1">{fmt(r.projectedMinutes, ' min')}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  )
}

export default function DashboardPanel({
  sim,
  processName,
  selected,
  onSelect,
}: {
  sim: SimulationResult | null
  processName: string
  selected: ScenarioName
  onSelect: (s: ScenarioName) => void
}) {
  if (!sim) return null
  const current = getScenario(sim, selected)
  if (!current) return null

  return (
    <div className="space-y-4">
      <Card className="space-y-2">
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="text-sm font-semibold">Result</h3>
          <EstimateTag />
          <Badge className="bg-indigo-50 text-indigo-700">{SCENARIO[selected].title} scenario</Badge>
        </div>
        <p className="text-lg font-semibold text-slate-900">
          {SCENARIO[selected].title}: about <span className="text-emerald-700">{fmt(current.time_reduction_pct, '%')}</span> less time and{' '}
          <span className="text-emerald-700">{fmt(current.effort_reduction_pct, '%')}</span> less effort per case.
        </p>
        <p className="text-sm text-slate-700">{current.summary}</p>
        <p className="text-xs text-slate-500">{sim.overview}</p>
      </Card>

      <div role="group" aria-label="Scenarios" className="grid gap-3 lg:grid-cols-3">
        {sim.scenarios.map((sc) => (
          <ScenarioCard key={sc.scenario} sc={sc} selected={sc.scenario === selected} onSelect={() => onSelect(sc.scenario)} />
        ))}
      </div>

      <Card className="space-y-4">
        <h3 className="text-sm font-semibold">Today vs after the changes</h3>
        <Chart
          title="Time per case"
          baseMinutes={sim.inputs.time_minutes_per_case ?? null}
          scenarios={sim.scenarios}
          pick={(sc) => sc.time_reduction_pct}
          selected={selected}
          onSelect={onSelect}
        />
        <Chart
          title="Effort per case"
          baseMinutes={sim.inputs.effort_minutes_per_case ?? null}
          scenarios={sim.scenarios}
          pick={(sc) => sc.effort_reduction_pct}
          selected={selected}
          onSelect={onSelect}
        />
        <p className="text-xs text-slate-500">Shorter bar = better. Today is 100%. Add your own numbers above to see minutes instead of percentages.</p>
      </Card>

      <ScenarioSummaryCard sim={sim} processName={processName} selected={selected} onSelect={onSelect} />

      <ScenarioDetail sim={sim} sc={current} />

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
