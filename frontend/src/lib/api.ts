const API = import.meta.env.VITE_API_URL ?? 'http://localhost:8000'

export interface DocumentSummary {
  id: string
  filename: string
  mime_type: string
  size_bytes: number
  status: string
  created_at: string
}
export interface DocumentDetail extends DocumentSummary {
  extracted_text: string
}

export type StepType = 'start' | 'process' | 'decision' | 'end'
export interface ProcessStep {
  id: string
  name: string
  type: StepType
  description: string | null
  role: string | null
  inputs: string[]
  outputs: string[]
  duration: string | null
}
export interface ProcessConnection {
  source: string
  target: string
  label: string | null
}
export interface ProcessData {
  title: string
  summary: string | null
  steps: ProcessStep[]
  decisions: { step_id: string; question: string; outcomes: string[] }[]
  connections: ProcessConnection[]
  start_step_id: string
  end_step_ids: string[]
  assumptions: string[]
  missing_information: string[]
}
export interface Analysis {
  id: string
  document_id: string
  process: ProcessData
  created_at: string
}

export type Level = 'low' | 'medium' | 'high'
export type ReviewStatus = 'pending' | 'accepted' | 'rejected'
export interface BottleneckFinding {
  id: string
  step_ids: string[]
  category: string
  title: string
  description: string
  reasoning: string
  impact: string
  severity: Level
  confidence: Level
  evidence_type: 'document_supported' | 'ai_inferred'
  evidence: string | null
}
export interface Opportunity {
  id: string
  step_ids: string[]
  finding_ids: string[]
  type: 'ai_assisted' | 'automation' | 'redesign'
  title: string
  description: string
  reasoning: string
  expected_benefit: string
  risks: string[]
  human_review_required: boolean
  human_review_notes: string
  status: ReviewStatus
  edited: boolean
}
export interface Stage3 {
  analysis_id: string
  bottlenecks: { summary: string | null; findings: BottleneckFinding[] } | null
  opportunities: { opportunities: Opportunity[] } | null
  updated_at: string | null
}
export type OpportunityPatch = Partial<
  Pick<Opportunity, 'status' | 'title' | 'description' | 'expected_benefit' | 'risks' | 'human_review_notes'>
>

// ---- Stage 4: simulation, future state, assessment ----
export type ScenarioName = 'conservative' | 'expected' | 'optimistic'
export type Impact = 'none' | 'low' | 'medium' | 'high'
export type Confidence = 'low' | 'medium' | 'high'
export interface RecommendationEstimate {
  opportunity_id: string
  time_impact: Impact
  effort_impact: Impact
  automation_impact: Impact
  bottleneck_impact: string
  finding_ids: string[]
  reasoning: string
  assumptions: string[]
  confidence: Confidence
}
/** Optional user-supplied process facts. */
export interface SimulationInputs {
  monthly_volume?: number | null
  time_minutes_per_case?: number | null
  effort_minutes_per_case?: number | null
  labour_cost_per_hour?: number | null
}
export interface Savings {
  time_reduction_pct: number
  effort_reduction_pct: number
  future_time_minutes_per_case: number | null
  time_saved_minutes_per_case: number | null
  future_effort_minutes_per_case: number | null
  effort_saved_minutes_per_case: number | null
  cost_saved_per_case: number | null
  monthly_time_saved_hours: number | null
  monthly_effort_saved_hours: number | null
  monthly_cost_saved: number | null
}
export interface ScenarioOut {
  scenario: ScenarioName
  summary: string
  time_impact: Impact
  effort_impact: Impact
  efficiency_impact: Impact
  /** AI-assumed overall % reductions per case */
  time_reduction_pct: number
  effort_reduction_pct: number
  reasoning: string
  assumptions: string[]
  confidence: Confidence
  /** Python arithmetic on SOP-stated durations and AI-assumed reductions; null when not available */
  quantified: { future_minutes: number; saved_minutes: number; saved_pct: number | null } | null
  /** Python arithmetic: optional user inputs x the AI percentages; fields are null when an input is missing */
  savings: Savings | null
}
export interface StepTime {
  step_id: string
  name: string
  stated_duration: string | null
  current_minutes: number | null
  conservative_pct: number | null
  expected_pct: number | null
  optimistic_pct: number | null
  reasoning: string | null
  confidence: Confidence | null
}
export interface SimulationResult {
  is_estimate: boolean
  ai_generated: boolean
  label: string
  overview: string
  accepted_opportunity_ids: string[]
  steps_affected: string[]
  recommendations: RecommendationEstimate[]
  scenarios: ScenarioOut[]
  inputs: SimulationInputs
  steps: StepTime[]
  current_minutes: number | null
  steps_with_duration: number
  steps_total: number
  unavailable: string[]
}
export type StepMode = 'human' | 'ai_assisted' | 'automated' | 'redesigned' | 'approval_required'
export type ChangeType = 'unchanged' | 'ai_assisted' | 'automated' | 'redesigned' | 'approval_required' | 'combined' | 'removed'
export interface FutureStep extends ProcessStep {
  mode: StepMode
  opportunity_ids: string[]
  reasoning: string | null
  source_step_ids: string[]
}
export interface FutureProcess extends Omit<ProcessData, 'steps'> {
  steps: FutureStep[]
}
export interface StepChange {
  step_id: string
  step_name: string
  future_step_id: string | null
  change: ChangeType
  opportunity_ids: string[]
  reasoning: string | null
}
export interface FutureState {
  process: FutureProcess
  changes: StepChange[]
  accepted_opportunity_ids: string[]
  warnings: string[]
}
export interface AssessmentSummary {
  title: string
  generated_at: string
  sections: { key: string; title: string; lines: string[] }[]
}
export interface Stage4 {
  analysis_id: string
  simulation: SimulationResult | null
  future_state: FutureState | null
  summary: AssessmentSummary | null
  stale: boolean
  updated_at: string | null
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API}${path}`, init)
  if (!res.ok) {
    const body = await res.json().catch(() => ({}))
    // FastAPI validation errors (422) send detail as a list of {loc, msg}
    const detail = Array.isArray(body.detail)
      ? body.detail.map((d: { loc?: unknown[]; msg?: string }) => `${(d.loc ?? []).slice(1).join('.')}: ${d.msg}`).join('; ')
      : body.detail
    throw new Error(detail ?? `Request failed (${res.status})`)
  }
  if (res.status === 204) return undefined as T
  return res.json() as Promise<T>
}

export const api = {
  listDocuments: () => request<DocumentSummary[]>('/api/documents'),
  getDocument: (id: string) => request<DocumentDetail>(`/api/documents/${id}`),
  deleteDocument: (id: string) => request<void>(`/api/documents/${id}`, { method: 'DELETE' }),
  analyzeDocument: (id: string) => request<Analysis>(`/api/documents/${id}/analyze`, { method: 'POST' }),
  getAnalysis: (docId: string) => request<Analysis>(`/api/documents/${docId}/analysis`),
  runStage3: (analysisId: string) => request<Stage3>(`/api/analyses/${analysisId}/stage3`, { method: 'POST' }),
  getStage3: (analysisId: string) => request<Stage3>(`/api/analyses/${analysisId}/stage3`),
  reviewOpportunity: (analysisId: string, oppId: string, patch: OpportunityPatch) =>
    request<Stage3>(`/api/analyses/${analysisId}/opportunities/${encodeURIComponent(oppId)}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(patch),
    }),
  getStage4: (analysisId: string) => request<Stage4>(`/api/analyses/${analysisId}/stage4`),
  runSimulation: (analysisId: string, inputs?: SimulationInputs) =>
    request<Stage4>(`/api/analyses/${analysisId}/simulation`, {
      method: 'POST',
      ...(inputs ? { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(inputs) } : {}),
    }),
  runFutureState: (analysisId: string) =>
    request<Stage4>(`/api/analyses/${analysisId}/future-state`, { method: 'POST' }),
  exportUrl: (analysisId: string, format: 'md' | 'json' | 'docx') => `${API}/api/analyses/${analysisId}/stage4/export?format=${format}`,
  uploadDocument: (file: File) => {
    const form = new FormData()
    form.append('file', file)
    return request<DocumentDetail>('/api/documents', { method: 'POST', body: form })
  },
}
