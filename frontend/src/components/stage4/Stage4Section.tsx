import { useCallback, useEffect, useMemo, useState } from 'react'
import { AlertTriangle } from 'lucide-react'
import { api, type ProcessData, type ScenarioName, type SimulationInputs, type Stage3, type Stage4 } from '@/lib/api'
import { Card } from '@/components/ui/card'
import { cn } from '@/lib/utils'
import AssessmentPanel from './AssessmentPanel'
import ComparisonPanel from './ComparisonPanel'
import DashboardPanel from './DashboardPanel'
import FutureStatePanel from './FutureStatePanel'
import SimulationPanel, { type Progress } from './SimulationPanel'
import { DEFAULT_SCENARIO } from './scenarioSummary'
import { ErrorCard } from './shared'

export type Stage4Tab = 'simulation' | 'future' | 'comparison' | 'assessment'
export const STAGE4_TABS: { key: Stage4Tab; label: string }[] = [
  { key: 'simulation', label: 'AI simulation' },
  { key: 'future', label: 'Future-state workflow' },
  { key: 'comparison', label: 'Current vs future' },
  { key: 'assessment', label: 'Assessment summary' },
]

export default function Stage4Section({
  analysisId,
  process,
  stage3,
  tab,
  onTab,
}: {
  analysisId: string
  process: ProcessData
  stage3: Stage3 | null
  tab: Stage4Tab
  onTab: (t: Stage4Tab) => void
}) {
  const [data, setData] = useState<Stage4 | null>(null)
  const [progress, setProgress] = useState<Progress>(null)
  const [futureRunning, setFutureRunning] = useState(false)
  // The one selected scenario shared by every simulation view; lives here so it survives tab switches and re-renders.
  const [scenario, setScenario] = useState<ScenarioName>(DEFAULT_SCENARIO)
  const [error, setError] = useState<{ message: string; retry?: () => void } | null>(null)

  const opps = useMemo(() => stage3?.opportunities?.opportunities ?? [], [stage3])
  const accepted = useMemo(() => opps.filter((o) => o.status === 'accepted'), [opps])
  const reviewKey = stage3?.updated_at ?? ''

  // Reload saved results whenever Stage 3 changes (accept/reject/edit/re-run), so staleness is accurate.
  const load = useCallback(() => {
    setError(null)
    api
      .getStage4(analysisId)
      .then(setData)
      .catch((e: Error) => {
        setData(null)
        if (!/not been run/i.test(e.message)) setError({ message: `Could not load saved results: ${e.message}`, retry: load })
      })
  }, [analysisId])

  useEffect(() => {
    if (stage3?.opportunities) load()
    else setData(null)
  }, [load, reviewKey, stage3?.opportunities])

  /** The single "Generate AI Simulation" action: AI impact estimate, then the future-state workflow. */
  async function generateAll(inputs?: SimulationInputs) {
    setError(null)
    setProgress('simulation')
    try {
      setData(await api.runSimulation(analysisId, inputs))
    } catch (e) {
      setError({ message: `AI simulation failed: ${(e as Error).message}`, retry: () => generateAll(inputs) })
      setProgress(null)
      return
    }
    setProgress('future')
    try {
      setData(await api.runFutureState(analysisId))
    } catch (e) {
      setError({ message: `The simulation was saved, but the future-state workflow failed: ${(e as Error).message}`, retry: () => generateAll(inputs) })
    } finally {
      setProgress(null)
    }
  }

  async function generateFuture() {
    setFutureRunning(true)
    setError(null)
    try {
      setData(await api.runFutureState(analysisId))
    } catch (e) {
      setError({ message: `Future-state generation failed: ${(e as Error).message}`, retry: generateFuture })
    } finally {
      setFutureRunning(false)
    }
  }

  return (
    <section id="stage4" className="scroll-mt-16 space-y-4">
      <div>
        <h2 className="text-lg font-semibold">Simulation &amp; future state</h2>
        <p className="text-xs text-slate-500">Uses accepted recommendations only. All results are AI-generated estimates.</p>
      </div>

      {!stage3?.opportunities ? (
        <Card className="text-sm text-slate-600">Run the bottleneck and opportunity analysis above and accept recommendations to unlock this stage.</Card>
      ) : (
        <>
          <div role="tablist" className="flex flex-wrap gap-1 border-b border-slate-200">
            {STAGE4_TABS.map((t) => (
              <button
                key={t.key}
                role="tab"
                aria-selected={tab === t.key}
                onClick={() => onTab(t.key)}
                className={cn(
                  '-mb-px border-b-2 px-3 py-2 text-sm font-medium',
                  tab === t.key ? 'border-indigo-600 text-indigo-700' : 'border-transparent text-slate-500 hover:text-slate-800',
                )}
              >
                {t.label}
              </button>
            ))}
          </div>

          {data?.stale && (
            <Card className="flex items-start gap-2 border-amber-300 bg-amber-50 text-sm text-amber-800">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
              <span>
                Recommendations were accepted, rejected or edited after these results were produced. Re-run the simulation and regenerate the
                future state so they match.
              </span>
            </Card>
          )}
          {error && <ErrorCard message={error.message} onRetry={error.retry} />}

          {tab === 'simulation' && (
            <div className="space-y-4">
              <SimulationPanel accepted={accepted} saved={data?.simulation?.inputs ?? null} hasResult={!!data?.simulation} progress={progress} onGenerate={generateAll} />
              <DashboardPanel sim={data?.simulation ?? null} processName={process.title} selected={scenario} onSelect={setScenario} />
            </div>
          )}
          {tab === 'future' && (
            <FutureStatePanel
              future={data?.future_state ?? null}
              opps={opps}
              acceptedCount={accepted.length}
              running={futureRunning}
              onGenerate={generateFuture}
            />
          )}
          {tab === 'comparison' && <ComparisonPanel process={process} future={data?.future_state ?? null} sim={data?.simulation ?? null} opps={opps} scenario={scenario} />}
          {tab === 'assessment' && <AssessmentPanel analysisId={analysisId} summary={data?.summary ?? null} />}
        </>
      )}
    </section>
  )
}
