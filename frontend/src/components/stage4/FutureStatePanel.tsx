import { useState } from 'react'
import { Loader2, Sparkles } from 'lucide-react'
import type { FutureState, Opportunity, StepMode } from '@/lib/api'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import ProcessMap, { MODE_BADGE, MODE_LABEL } from '@/components/process/ProcessMap'
import { Badge, CHANGE_BADGE, CHANGE_LABEL, oppLabel } from './shared'

export default function FutureStatePanel({
  future,
  opps,
  acceptedCount,
  running,
  onGenerate,
}: {
  future: FutureState | null
  opps: Opportunity[]
  acceptedCount: number
  running: boolean
  onGenerate: () => void
}) {
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const modes = future ? (Object.fromEntries(future.process.steps.map((s) => [s.id, s.mode])) as Record<string, StepMode>) : undefined
  const selected = future?.process.steps.find((s) => s.id === selectedId) ?? null
  const removed = future?.changes.filter((c) => c.change === 'removed') ?? []

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="max-w-2xl text-sm text-slate-600">
          Built from the current-state process and your <strong>accepted</strong> recommendations only. Unaffected steps are kept as they are. Steps are
          removed or combined only when an accepted redesign recommendation supports it, and decision and approval steps are never removed.
        </p>
        <Button onClick={onGenerate} disabled={running || acceptedCount === 0}>
          {running ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : <Sparkles className="mr-2 h-4 w-4" />}
          {running ? 'Generating...' : future ? 'Regenerate' : 'Generate future-state workflow'}
        </Button>
      </div>
      {acceptedCount === 0 && <Card className="text-sm text-slate-600">Accept at least one recommendation to generate a future-state workflow.</Card>}
      {running && <Card className="text-sm text-slate-600">Generating. If a redesign recommendation is accepted, the AI is asked for step changes, which can take up to a minute.</Card>}

      {future && (
        <>
          {future.warnings.map((w, i) => (
            <Card key={i} className="border-amber-200 bg-amber-50 text-sm text-amber-800">{w}</Card>
          ))}
          <p className="text-xs text-slate-500">Human = retained as is. Redesigned = simplified or restructured. Steps can also be combined or removed (see the table in Current vs future).</p>
          <div className="flex flex-wrap gap-2 text-xs">
            {(Object.keys(MODE_LABEL) as StepMode[]).map((m) => (
              <Badge key={m} className={MODE_BADGE[m]}>{MODE_LABEL[m]}</Badge>
            ))}
          </div>
          <div className="grid gap-4 lg:grid-cols-[1fr_300px]">
            <ProcessMap process={future.process} selectedId={selectedId} onSelect={setSelectedId} modes={modes} />
            <Card className="max-h-[560px] space-y-3 overflow-auto">
              <h3 className="text-sm font-medium text-slate-500">Step details</h3>
              {selected ? (
                <div className="space-y-2 text-sm">
                  <p className="font-semibold">{selected.name}</p>
                  <Badge className={MODE_BADGE[selected.mode]}>{MODE_LABEL[selected.mode]}</Badge>
                  {selected.role && <p className="text-xs text-slate-500">Role: {selected.role}</p>}
                  {selected.source_step_ids.length > 1 && (
                    <p className="text-xs text-slate-500">Combines current steps: {selected.source_step_ids.join(', ')}</p>
                  )}
                  {selected.opportunity_ids.length > 0 && (
                    <ul className="list-disc pl-5 text-xs">
                      {selected.opportunity_ids.map((id) => (
                        <li key={id}>{oppLabel(id, opps)}</li>
                      ))}
                    </ul>
                  )}
                  <p className="text-slate-700">{selected.reasoning ?? 'Unchanged: no accepted recommendation affects this step.'}</p>
                </div>
              ) : (
                <p className="text-sm text-slate-400">Click a step to see why it changed.</p>
              )}
            </Card>
          </div>
          {removed.length > 0 && (
            <Card className="space-y-2">
              <h3 className="text-sm font-medium text-slate-500">Removed from the process ({removed.length})</h3>
              {removed.map((c) => (
                <div key={c.step_id} className="text-sm">
                  <Badge className={CHANGE_BADGE.removed}>{CHANGE_LABEL.removed}</Badge> <strong>{c.step_id}: {c.step_name}</strong>
                  <p className="text-xs text-slate-600">{c.reasoning}</p>
                </div>
              ))}
            </Card>
          )}
        </>
      )}
    </div>
  )
}
