import { useMemo } from 'react'
import type { FutureState, Opportunity, ProcessData, SimulationResult, StepMode } from '@/lib/api'
import { Card } from '@/components/ui/card'
import ProcessMap from '@/components/process/ProcessMap'
import { Badge, CHANGE_BADGE, CHANGE_LABEL, CHANGE_RING, ConfidenceBadge, EstimateTag, fmt, ImpactChip, oppLabel } from './shared'

export default function ComparisonPanel({
  process,
  future,
  sim,
  opps,
}: {
  process: ProcessData
  future: FutureState | null
  sim: SimulationResult | null
  opps: Opportunity[]
}) {
  const rings = useMemo(
    () => Object.fromEntries((future?.changes ?? []).filter((c) => CHANGE_RING[c.change]).map((c) => [c.step_id, CHANGE_RING[c.change]!])),
    [future],
  )
  const modes = useMemo(
    () => (future ? (Object.fromEntries(future.process.steps.map((s) => [s.id, s.mode])) as Record<string, StepMode>) : undefined),
    [future],
  )

  if (!future) {
    return <Card className="text-sm text-slate-600">Generate the future-state workflow to compare it with the current state.</Card>
  }

  const counts = future.changes.reduce<Record<string, number>>((m, c) => ({ ...m, [c.change]: (m[c.change] ?? 0) + 1 }), {})
  const expected = sim?.scenarios.find((s) => s.scenario === 'expected')

  return (
    <div className="space-y-4">
      <div className="grid gap-4 xl:grid-cols-2">
        <div className="space-y-2">
          <h3 className="text-sm font-medium text-slate-500">Current state ({process.steps.length} steps)</h3>
          <ProcessMap process={process} selectedId={null} onSelect={() => {}} rings={rings} heightClass="h-[460px]" />
        </div>
        <div className="space-y-2">
          <h3 className="text-sm font-medium text-slate-500">Proposed future state ({future.process.steps.length} steps)</h3>
          <ProcessMap process={future.process} selectedId={null} onSelect={() => {}} modes={modes} heightClass="h-[460px]" />
        </div>
      </div>
      <p className="text-xs text-slate-500">Rings on the current-state map show what changes: colour matches the change type in the table below.</p>

      <Card className="space-y-3">
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="text-sm font-medium text-slate-500">Estimated process change (expected scenario)</h3>
          <EstimateTag />
        </div>
        {expected && sim ? (
          <>
            <div className="flex flex-wrap items-center gap-2">
              <ImpactChip label="Time" level={expected.time_impact} />
              <ImpactChip label="Effort" level={expected.effort_impact} />
              <ImpactChip label="Efficiency" level={expected.efficiency_impact} />
              <ConfidenceBadge level={expected.confidence} />
            </div>
            <p className="text-sm text-slate-700">{expected.summary}</p>
            {expected.quantified && sim.current_minutes !== null ? (
              <p className="text-sm">
                Process time on steps with stated durations: {fmt(sim.current_minutes, ' min')} &rarr; {fmt(expected.quantified.future_minutes, ' min')}{' '}
                <span className="text-xs text-emerald-700">({fmt(expected.quantified.saved_pct, '%')} improvement)</span>
              </p>
            ) : (
              <p className="text-sm text-slate-500">Minutes saved: unavailable (the SOP states no usable step durations).</p>
            )}
            <p className="text-sm">
              Assumed reduction: time <strong>{fmt(expected.time_reduction_pct, '%')}</strong>, effort <strong>{fmt(expected.effort_reduction_pct, '%')}</strong>
              {expected.savings?.time_saved_minutes_per_case != null && expected.savings.future_time_minutes_per_case != null && (
                <span className="text-xs text-slate-600">
                  {' '}| time per case: {fmt(sim.inputs.time_minutes_per_case, ' min')} &rarr; {fmt(expected.savings.future_time_minutes_per_case, ' min')}
                </span>
              )}
              {expected.savings?.monthly_cost_saved != null && (
                <span className="text-xs text-emerald-700"> | {fmt(expected.savings.monthly_cost_saved)} saved per month</span>
              )}
            </p>
            {sim.unavailable[0] && <p className="text-xs text-slate-500">{sim.unavailable[0]}</p>}
          </>
        ) : (
          <p className="text-sm text-slate-500">Generate the AI simulation to see estimated time, effort and efficiency changes.</p>
        )}
      </Card>

      <Card className="overflow-x-auto">
        <div className="mb-2 flex flex-wrap items-center gap-2">
          <h3 className="text-sm font-medium text-slate-500">Step changes</h3>
          {Object.entries(counts).map(([k, n]) => (
            <Badge key={k} className={CHANGE_BADGE[k as keyof typeof CHANGE_BADGE]}>
              {CHANGE_LABEL[k as keyof typeof CHANGE_LABEL]}: {n}
            </Badge>
          ))}
        </div>
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-xs text-slate-500">
              <th className="pb-2 pr-3 font-medium">Current step</th>
              <th className="pb-2 pr-3 font-medium">Change</th>
              <th className="pb-2 pr-3 font-medium">Future step</th>
              <th className="pb-2 pr-3 font-medium">Accepted recommendation(s)</th>
              <th className="pb-2 font-medium">Reasoning</th>
            </tr>
          </thead>
          <tbody>
            {future.changes.map((c) => (
              <tr key={c.step_id} className="border-t border-slate-100 align-top">
                <td className="py-1.5 pr-3">
                  <span className="text-xs text-slate-400">{c.step_id}</span> {c.step_name}
                </td>
                <td className="py-1.5 pr-3">
                  <Badge className={CHANGE_BADGE[c.change]}>{CHANGE_LABEL[c.change]}</Badge>
                </td>
                <td className="py-1.5 pr-3 text-xs">
                  {c.future_step_id ? `${c.future_step_id}: ${future.process.steps.find((s) => s.id === c.future_step_id)?.name ?? ''}` : 'Removed'}
                </td>
                <td className="py-1.5 pr-3 text-xs">{c.opportunity_ids.map((id) => oppLabel(id, opps)).join('; ') || '-'}</td>
                <td className="py-1.5 text-xs text-slate-600">{c.reasoning ?? 'No accepted recommendation affects this step.'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </div>
  )
}
