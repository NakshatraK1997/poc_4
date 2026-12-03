import { useEffect, useMemo, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { Loader2, RefreshCw, Trash2, Workflow } from 'lucide-react'
import { api, type Analysis, type DocumentDetail, type Level, type Stage3 } from '@/lib/api'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { useConfirm } from '@/components/ui/confirm'
import ProcessMap from '@/components/process/ProcessMap'
import Stage3Section from '@/components/process/Stage3Section'
import Stage4Section, { type Stage4Tab } from '@/components/stage4/Stage4Section'
import { cn } from '@/lib/utils'

const RANK: Record<Level, number> = { low: 1, medium: 2, high: 3 }

type Status = 'loading' | 'idle' | 'running' | 'failed'

function Field({ label, value }: { label: string; value: string | null }) {
  return (
    <div>
      <dt className="text-xs font-medium text-slate-500">{label}</dt>
      <dd className="text-sm">{value ?? <span className="text-slate-400">Not specified</span>}</dd>
    </div>
  )
}

function List({ title, items, empty }: { title: string; items: string[]; empty: string }) {
  return (
    <Card>
      <h3 className="mb-2 text-sm font-medium text-slate-500">{title}</h3>
      {items.length ? (
        <ul className="list-disc space-y-1 pl-5 text-sm">
          {items.map((t, i) => (
            <li key={i}>{t}</li>
          ))}
        </ul>
      ) : (
        <p className="text-sm text-slate-400">{empty}</p>
      )}
    </Card>
  )
}

export default function DocumentView() {
  const { id } = useParams()
  const navigate = useNavigate()
  const confirm = useConfirm()
  const [doc, setDoc] = useState<DocumentDetail | null>(null)
  const [error, setError] = useState('')
  const [analysis, setAnalysis] = useState<Analysis | null>(null)
  const [status, setStatus] = useState<Status>('loading')
  const [analysisError, setAnalysisError] = useState('')
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [stage3, setStage3] = useState<Stage3 | null>(null)
  const [stage3Running, setStage3Running] = useState(false)
  const [stage3Error, setStage3Error] = useState('')
  const [stage4Tab, setStage4Tab] = useState<Stage4Tab>('simulation')
  const [focus, setFocus] = useState<{ key: string | null; stepIds: string[] }>({ key: null, stepIds: [] })

  useEffect(() => {
    if (!id) return
    api.getDocument(id).then(setDoc).catch((e: Error) => setError(e.message))
    // 404 just means "not analysed yet"; anything else is surfaced.
    api
      .getAnalysis(id)
      .then(setAnalysis)
      .catch((e: Error) => {
        if (!/no analysis/i.test(e.message)) setAnalysisError(e.message)
      })
      .finally(() => setStatus('idle'))
  }, [id])

  const analysisId = analysis?.id
  useEffect(() => {
    setStage3(null)
    setStage3Error('')
    setFocus({ key: null, stepIds: [] })
    if (!analysisId) return
    // 404 just means "not run yet"
    api.getStage3(analysisId).then(setStage3).catch((e: Error) => {
      if (!/not been run/i.test(e.message)) setStage3Error(e.message)
    })
  }, [analysisId])

  async function runStage3() {
    if (!analysisId) return
    setStage3Running(true)
    setStage3Error('')
    setFocus({ key: null, stepIds: [] })
    try {
      setStage3(await api.runStage3(analysisId))
    } catch (e) {
      setStage3Error((e as Error).message)
      // Findings may have been saved even if the second agent failed.
      api.getStage3(analysisId).then(setStage3).catch(() => {})
    } finally {
      setStage3Running(false)
    }
  }

  const flagged = useMemo(() => {
    const out: Record<string, Level> = {}
    for (const f of stage3?.bottlenecks?.findings ?? [])
      for (const id of f.step_ids) if (!out[id] || RANK[f.severity] > RANK[out[id]]) out[id] = f.severity
    return out
  }, [stage3])

  async function analyze() {
    if (!id) return
    setStatus('running')
    setAnalysisError('')
    try {
      setAnalysis(await api.analyzeDocument(id))
      setSelectedId(null)
      setStatus('idle')
    } catch (e) {
      setAnalysisError((e as Error).message)
      setStatus('failed')
    }
  }

  async function removeDocument() {
    if (!id || !doc) return
    const ok = await confirm({
      title: 'Delete document?',
      message: (
        <>
          <strong>{doc.filename}</strong> and all its analyses will be permanently deleted. This cannot be undone.
        </>
      ),
      confirmLabel: 'Delete',
      destructive: true,
    })
    if (!ok) return
    try {
      await api.deleteDocument(id)
      navigate('/')
    } catch (e) {
      setAnalysisError((e as Error).message)
    }
  }

  if (error) return <p className="text-sm text-red-600">{error}</p>
  if (!doc) return <p className="text-sm text-slate-500">Loading...</p>

  const process = analysis?.process
  const scrollTo = (elId: string) => document.getElementById(elId)?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  const goStage4 = (t: Stage4Tab) => {
    setStage4Tab(t)
    scrollTo('stage4')
  }
  const navItems: { label: string; go: () => void }[] = [
    ...(process ? [{ label: 'Current-state map', go: () => scrollTo('current-map') }] : []),
    ...(stage3?.bottlenecks ? [{ label: 'Bottlenecks', go: () => scrollTo('bottlenecks') }] : []),
    ...(stage3?.opportunities ? [{ label: 'Recommendations', go: () => scrollTo('recommendations') }] : []),
    ...(stage3?.opportunities
      ? [
          { label: 'Simulation', go: () => goStage4('simulation') },
          { label: 'Future-state workflow', go: () => goStage4('future') },
          { label: 'Current vs future', go: () => goStage4('comparison') },
          { label: 'Assessment', go: () => goStage4('assessment') },
        ]
      : []),
  ]
  const selected = process?.steps.find((s) => s.id === selectedId) ?? null
  const running = status === 'running'

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between gap-4">
        <h1 className="text-xl font-semibold">{doc.filename}</h1>
        <div className="flex items-center gap-2">
          <Button
            onClick={removeDocument}
            disabled={running}
            className="bg-white text-red-600 ring-1 ring-red-200 hover:bg-red-50"
          >
            <Trash2 className="mr-2 h-4 w-4" />
            Delete
          </Button>
          <Button onClick={analyze} disabled={running || status === 'loading'}>
            {running ? (
              <Loader2 className="mr-2 h-4 w-4 animate-spin" />
            ) : analysis ? (
              <RefreshCw className="mr-2 h-4 w-4" />
            ) : (
              <Workflow className="mr-2 h-4 w-4" />
            )}
            {running ? 'Analysing...' : analysis ? 'Re-analyse' : 'Analyse process'}
          </Button>
        </div>
      </div>

      {navItems.length > 1 && (
        <nav aria-label="Sections" className="sticky top-0 z-10 -mx-2 flex flex-wrap gap-1 bg-slate-50/95 px-2 py-2 backdrop-blur">
          {navItems.map((n) => (
            <button
              key={n.label}
              onClick={n.go}
              className={cn('rounded-md border border-slate-200 bg-white px-3 py-1 text-xs font-medium text-slate-600 hover:border-indigo-300 hover:text-indigo-700')}
            >
              {n.label}
            </button>
          ))}
        </nav>
      )}

      {running && (
        <Card className="text-sm text-slate-600">
          The AI is mapping the process. This can take up to a minute.
        </Card>
      )}
      {analysisError && (
        <Card className="flex items-center justify-between border-red-200 bg-red-50 text-sm text-red-700">
          <span>Analysis failed: {analysisError}</span>
          {status === 'failed' && (
            <Button onClick={analyze} className="ml-4 bg-red-600 hover:bg-red-700">
              Retry
            </Button>
          )}
        </Card>
      )}

      {process && (
        <section id="current-map" className="scroll-mt-16 space-y-4">
          <div>
            <h2 className="text-lg font-semibold">{process.title}</h2>
            {process.summary && <p className="text-sm text-slate-600">{process.summary}</p>}
            <p className="text-xs text-slate-400">
              Current-state process - {process.steps.length} steps - analysed{' '}
              {new Date(analysis.created_at).toLocaleString()}
            </p>
          </div>
          <div className="grid gap-4 lg:grid-cols-[1fr_280px]">
            <ProcessMap
              process={process}
              selectedId={selectedId}
              onSelect={setSelectedId}
              flagged={flagged}
              focusIds={focus.stepIds}
            />
            <Card className="max-h-[560px] overflow-auto">
              <h3 className="mb-3 text-sm font-medium text-slate-500">Step details</h3>
              {selected ? (
                <dl className="space-y-3">
                  <Field label="Name" value={selected.name} />
                  <Field label="Type" value={selected.type} />
                  <Field label="Role / owner" value={selected.role} />
                  <Field label="Description" value={selected.description} />
                  <Field label="Duration" value={selected.duration} />
                  <Field label="Inputs" value={selected.inputs.join(', ') || null} />
                  <Field label="Outputs" value={selected.outputs.join(', ') || null} />
                  {process.decisions
                    .filter((d) => d.step_id === selected.id)
                    .map((d) => (
                      <Field key={d.step_id} label="Decision" value={`${d.question} (${d.outcomes.join(' / ')})`} />
                    ))}
                </dl>
              ) : (
                <p className="text-sm text-slate-400">Click a step in the map to see its details.</p>
              )}
            </Card>
          </div>
          <div className="grid gap-4 md:grid-cols-2">
            <List title="Assumptions" items={process.assumptions} empty="None stated." />
            <List title="Missing information" items={process.missing_information} empty="None identified." />
          </div>
          {Object.keys(flagged).length > 0 && (
            <p className="text-xs text-slate-500">
              Ring colour on the map = highest bottleneck severity at that step (red high, orange medium, yellow low).
              Click a finding or recommendation to focus its steps.
            </p>
          )}
        </section>
      )}

      {analysis && (
        <Stage3Section
          analysisId={analysis.id}
          process={analysis.process}
          stage3={stage3}
          running={stage3Running}
          error={stage3Error}
          focusKey={focus.key}
          onRun={runStage3}
          onFocus={(key, stepIds) => setFocus({ key, stepIds })}
          onStage3Change={setStage3}
        />
      )}

      {analysis && (
        <Stage4Section analysisId={analysis.id} process={analysis.process} stage3={stage3} tab={stage4Tab} onTab={setStage4Tab} />
      )}

      <Card>
        <h2 className="mb-2 text-sm font-medium text-slate-500">Extracted text</h2>
        <pre className="max-h-[40vh] overflow-auto whitespace-pre-wrap text-sm">{doc.extracted_text}</pre>
      </Card>
    </div>
  )
}
