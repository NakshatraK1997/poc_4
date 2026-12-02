import { useState } from 'react'
import { AlertTriangle, Check, Loader2, Pencil, ScanSearch, ShieldCheck, Undo2, X } from 'lucide-react'
import { api, type BottleneckFinding, type Level, type Opportunity, type OpportunityPatch, type ProcessData, type Stage3 } from '@/lib/api'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { cn } from '@/lib/utils'

const SEVERITY: Record<Level, string> = {
  high: 'bg-red-100 text-red-800',
  medium: 'bg-orange-100 text-orange-800',
  low: 'bg-yellow-100 text-yellow-800',
}
const TYPE_LABEL = { ai_assisted: 'AI-assisted', automation: 'Automation', redesign: 'Process redesign' }
const SECOND_BUTTON = 'bg-white !text-slate-700 border border-slate-300 hover:bg-slate-50'

function Badge({ className, children }: { className?: string; children: React.ReactNode }) {
  return <span className={cn('rounded-full px-2 py-0.5 text-xs font-medium', className)}>{children}</span>
}

function StepChips({ ids, process }: { ids: string[]; process: ProcessData }) {
  return (
    <div className="flex flex-wrap gap-1">
      {ids.map((id) => (
        <Badge key={id} className="bg-slate-100 text-slate-700">
          {id}: {process.steps.find((s) => s.id === id)?.name ?? 'unknown step'}
        </Badge>
      ))}
    </div>
  )
}

function Labeled({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div>
      <dt className="text-xs font-medium text-slate-500">{label}</dt>
      <dd className="text-sm">{children}</dd>
    </div>
  )
}

function FindingCard({
  f,
  process,
  active,
  onFocus,
}: {
  f: BottleneckFinding
  process: ProcessData
  active: boolean
  onFocus: () => void
}) {
  const supported = f.evidence_type === 'document_supported'
  return (
    <Card className={cn('cursor-pointer space-y-2', active && 'border-indigo-400 ring-1 ring-indigo-400')} onClick={onFocus}>
      <div className="flex flex-wrap items-center gap-2">
        <h4 className="text-sm font-semibold">{f.title}</h4>
        <Badge className={SEVERITY[f.severity]}>Severity: {f.severity}</Badge>
        <Badge className="bg-slate-100 text-slate-700">Confidence: {f.confidence}</Badge>
        <Badge className="bg-slate-100 text-slate-700">{f.category.replace('_', ' ')}</Badge>
        <Badge className={supported ? 'bg-emerald-100 text-emerald-800' : 'bg-violet-100 text-violet-800'}>
          {supported ? 'Document-supported' : 'AI-inferred'}
        </Badge>
      </div>
      <StepChips ids={f.step_ids} process={process} />
      <p className="text-sm">{f.description}</p>
      <dl className="grid gap-2 sm:grid-cols-2">
        <Labeled label="Reasoning">{f.reasoning}</Labeled>
        <Labeled label="Impact">{f.impact}</Labeled>
      </dl>
      {f.evidence && <blockquote className="border-l-2 border-emerald-300 pl-3 text-xs italic text-slate-600">&ldquo;{f.evidence}&rdquo;</blockquote>}
      {!supported && <p className="text-xs text-violet-700">Not stated in the document - inferred by the AI. Verify before acting.</p>}
    </Card>
  )
}

function OpportunityCard({
  o,
  process,
  active,
  busy,
  onFocus,
  onPatch,
}: {
  o: Opportunity
  process: ProcessData
  active: boolean
  busy: boolean
  onFocus: () => void
  onPatch: (patch: OpportunityPatch) => Promise<boolean>
}) {
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState({ title: '', description: '', expected_benefit: '', risks: '', human_review_notes: '' })

  function startEdit() {
    setDraft({
      title: o.title,
      description: o.description,
      expected_benefit: o.expected_benefit,
      risks: o.risks.join('\n'),
      human_review_notes: o.human_review_notes,
    })
    setEditing(true)
  }
  async function save() {
    const ok = await onPatch({
      title: draft.title.trim() || o.title,
      description: draft.description.trim() || o.description,
      expected_benefit: draft.expected_benefit.trim() || o.expected_benefit,
      human_review_notes: draft.human_review_notes.trim() || o.human_review_notes,
      risks: draft.risks.split('\n').map((r) => r.trim()).filter(Boolean),
    })
    if (ok) setEditing(false)
  }

  const border = o.status === 'accepted' ? 'border-emerald-400' : o.status === 'rejected' ? 'border-slate-300 opacity-60' : ''
  const input = 'w-full rounded-md border border-slate-300 px-2 py-1 text-sm'

  return (
    <Card className={cn('space-y-2', border, active && 'ring-1 ring-indigo-400')} onClick={onFocus}>
      <div className="flex flex-wrap items-center gap-2">
        <h4 className="text-sm font-semibold">{o.title}</h4>
        <Badge className="bg-indigo-100 text-indigo-800">{TYPE_LABEL[o.type]}</Badge>
        {o.status !== 'pending' && (
          <Badge className={o.status === 'accepted' ? 'bg-emerald-100 text-emerald-800' : 'bg-slate-200 text-slate-700'}>
            {o.status}
          </Badge>
        )}
        {o.edited && <Badge className="bg-amber-100 text-amber-800">edited</Badge>}
      </div>
      <StepChips ids={o.step_ids} process={process} />

      {editing ? (
        <div className="space-y-2" onClick={(e) => e.stopPropagation()}>
          {(
            [
              ['title', 'Title', false],
              ['description', 'Description', true],
              ['expected_benefit', 'Expected benefit', true],
              ['risks', 'Risks (one per line)', true],
              ['human_review_notes', 'Human review', true],
            ] as const
          ).map(([key, label, multi]) => (
            <label key={key} className="block text-xs font-medium text-slate-500">
              {label}
              {multi ? (
                <textarea className={input} rows={key === 'risks' ? 3 : 2} value={draft[key]} onChange={(e) => setDraft({ ...draft, [key]: e.target.value })} />
              ) : (
                <input className={input} value={draft[key]} onChange={(e) => setDraft({ ...draft, [key]: e.target.value })} />
              )}
            </label>
          ))}
          <div className="flex gap-2">
            <Button onClick={save} disabled={busy}>Save</Button>
            <Button className={SECOND_BUTTON} onClick={() => setEditing(false)} disabled={busy}>Cancel</Button>
          </div>
        </div>
      ) : (
        <>
          <p className="text-sm">{o.description}</p>
          <dl className="grid gap-2 sm:grid-cols-2">
            <Labeled label="Why">{o.reasoning}</Labeled>
            <Labeled label="Expected benefit (not guaranteed)">{o.expected_benefit}</Labeled>
            <Labeled label="Risks">
              {o.risks.length ? (
                <ul className="list-disc pl-5">{o.risks.map((r, i) => <li key={i}>{r}</li>)}</ul>
              ) : (
                <span className="text-slate-400">None listed</span>
              )}
            </Labeled>
            <Labeled label={o.human_review_required ? 'Human review required' : 'Human review'}>
              <span className="inline-flex items-start gap-1">
                <ShieldCheck className={cn('mt-0.5 h-4 w-4 shrink-0', o.human_review_required ? 'text-amber-600' : 'text-slate-400')} />
                {o.human_review_notes}
              </span>
            </Labeled>
          </dl>
          {o.finding_ids.length > 0 && <p className="text-xs text-slate-500">Addresses: {o.finding_ids.join(', ')}</p>}
          <div className="flex flex-wrap gap-2 pt-1" onClick={(e) => e.stopPropagation()}>
            {o.status !== 'accepted' && (
              <Button disabled={busy} onClick={() => onPatch({ status: 'accepted' })} className="bg-emerald-600 hover:bg-emerald-700">
                <Check className="mr-1 h-4 w-4" />Accept
              </Button>
            )}
            {o.status !== 'rejected' && (
              <Button disabled={busy} onClick={() => onPatch({ status: 'rejected' })} className="bg-rose-600 hover:bg-rose-700">
                <X className="mr-1 h-4 w-4" />Reject
              </Button>
            )}
            {o.status !== 'pending' && (
              <Button disabled={busy} onClick={() => onPatch({ status: 'pending' })} className={SECOND_BUTTON}>
                <Undo2 className="mr-1 h-4 w-4" />Reset
              </Button>
            )}
            <Button disabled={busy} onClick={startEdit} className={SECOND_BUTTON}>
              <Pencil className="mr-1 h-4 w-4" />Edit
            </Button>
          </div>
        </>
      )}
    </Card>
  )
}

export default function Stage3Section({
  analysisId,
  process,
  stage3,
  running,
  error,
  focusKey,
  onRun,
  onFocus,
  onStage3Change,
}: {
  analysisId: string
  process: ProcessData
  stage3: Stage3 | null
  running: boolean
  error: string
  focusKey: string | null
  onRun: () => void
  onFocus: (key: string | null, stepIds: string[]) => void
  onStage3Change: (s: Stage3) => void
}) {
  const [busyId, setBusyId] = useState<string | null>(null)
  const [reviewError, setReviewError] = useState('')
  const findings = stage3?.bottlenecks?.findings ?? []
  const opps = stage3?.opportunities?.opportunities ?? []

  async function patch(id: string, p: OpportunityPatch) {
    setBusyId(id)
    setReviewError('')
    try {
      onStage3Change(await api.reviewOpportunity(analysisId, id, p))
      return true
    } catch (e) {
      setReviewError((e as Error).message)
      return false
    } finally {
      setBusyId(null)
    }
  }

  return (
    <section className="space-y-4">
      <div className="flex items-center justify-between gap-4">
        <div>
          <h2 className="text-lg font-semibold">Bottlenecks &amp; opportunities</h2>
          <p className="text-xs text-slate-500">
            AI-generated suggestions. Review every item; benefits are estimates, not guarantees.
          </p>
        </div>
        <Button onClick={onRun} disabled={running}>
          {running ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : <ScanSearch className="mr-2 h-4 w-4" />}
          {running ? 'Analysing...' : stage3?.bottlenecks ? 'Re-run analysis' : 'Find bottlenecks & opportunities'}
        </Button>
      </div>

      {running && <Card className="text-sm text-slate-600">Running the Bottleneck Analyst and Opportunity Finder. This can take up to two minutes.</Card>}
      {stage3?.bottlenecks && !running && stage3.updated_at && (
        <p className="text-xs text-slate-400">Re-running replaces these findings and any accept/reject/edit decisions.</p>
      )}
      {error && <Card className="border-red-200 bg-red-50 text-sm text-red-700">Analysis failed: {error}</Card>}
      {reviewError && <Card className="border-red-200 bg-red-50 text-sm text-red-700">Could not save change: {reviewError}</Card>}

      {stage3?.bottlenecks && (
        <>
          {stage3.bottlenecks.summary && <p className="text-sm text-slate-600">{stage3.bottlenecks.summary}</p>}

          <div id="bottlenecks" className="scroll-mt-16 space-y-3">
            <h3 className="flex items-center gap-2 text-sm font-medium text-slate-500">
              <AlertTriangle className="h-4 w-4" />Bottlenecks ({findings.length})
            </h3>
            {findings.length === 0 && <p className="text-sm text-slate-400">No bottlenecks identified.</p>}
            {findings.map((f) => (
              <FindingCard
                key={f.id}
                f={f}
                process={process}
                active={focusKey === f.id}
                onFocus={() => (focusKey === f.id ? onFocus(null, []) : onFocus(f.id, f.step_ids))}
              />
            ))}
          </div>

          <div id="recommendations" className="scroll-mt-16 space-y-3">
            <h3 className="text-sm font-medium text-slate-500">Recommendations ({opps.length})</h3>
            {!stage3.opportunities && (
              <p className="text-sm text-amber-700">Recommendations could not be generated. Re-run the analysis to retry.</p>
            )}
            {stage3.opportunities && opps.length === 0 && <p className="text-sm text-slate-400">No recommendations.</p>}
            {opps.map((o) => (
              <OpportunityCard
                key={o.id}
                o={o}
                process={process}
                active={focusKey === o.id}
                busy={busyId === o.id}
                onFocus={() => (focusKey === o.id ? onFocus(null, []) : onFocus(o.id, o.step_ids))}
                onPatch={(p) => patch(o.id, p)}
              />
            ))}
          </div>
        </>
      )}
    </section>
  )
}
