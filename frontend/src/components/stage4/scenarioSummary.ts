import type { ScenarioName, SimulationResult } from '@/lib/api'

export type SummaryBasis = 'user_inputs' | 'sop_durations' | 'percent_only'

export interface ScenarioSummary {
  scenario: ScenarioName
  basis: SummaryBasis
  /** Minutes per case; null when no minutes are available for this basis. */
  currentMinutes: number | null
  savedMinutes: number | null
  projectedMinutes: number | null
  /** Percentage reduction in time; null when it cannot be derived. */
  reductionPct: number | null
  /** Steps with a stated duration vs all steps; only set for the SOP-durations basis. */
  stepsWithDuration: number | null
  stepsTotal: number | null
}

/**
 * Reads the figures for one scenario from the simulation result. It performs no estimation of its own:
 * it picks from numbers the backend already computed, in this order of preference
 *   1. the user's own time per case x the scenario's AI percentage (`savings`, the same figures the chart labels use),
 *   2. durations stated in the SOP (`quantified`, the same figures the assessment report uses),
 *   3. the AI percentage alone (no minutes).
 * Projected time is always current minus time saved.
 */
export function summariseScenario(sim: SimulationResult, scenario: ScenarioName): ScenarioSummary | null {
  const sc = sim.scenarios.find((s) => s.scenario === scenario)
  if (!sc) return null

  const base = { scenario, stepsWithDuration: null, stepsTotal: null }
  const userCurrent = sim.inputs.time_minutes_per_case ?? null
  const userSaved = sc.savings?.time_saved_minutes_per_case ?? null
  if (userCurrent !== null && userSaved !== null) {
    return {
      ...base,
      basis: 'user_inputs',
      currentMinutes: userCurrent,
      savedMinutes: userSaved,
      projectedMinutes: userCurrent - userSaved,
      reductionPct: sc.time_reduction_pct,
    }
  }

  if (sc.quantified && sim.current_minutes !== null) {
    return {
      ...base,
      basis: 'sop_durations',
      currentMinutes: sim.current_minutes,
      savedMinutes: sc.quantified.saved_minutes,
      projectedMinutes: sim.current_minutes - sc.quantified.saved_minutes,
      reductionPct: sc.quantified.saved_pct,
      stepsWithDuration: sim.steps_with_duration,
      stepsTotal: sim.steps_total,
    }
  }

  return {
    ...base,
    basis: 'percent_only',
    currentMinutes: null,
    savedMinutes: null,
    projectedMinutes: null,
    reductionPct: sc.time_reduction_pct,
  }
}

export const SCENARIO_NAMES: ScenarioName[] = ['conservative', 'expected', 'optimistic']
export const DEFAULT_SCENARIO: ScenarioName = 'expected'

export function getScenario(sim: SimulationResult, scenario: ScenarioName) {
  return sim.scenarios.find((s) => s.scenario === scenario) ?? null
}

export interface StepRow {
  stepId: string
  name: string
  currentMinutes: number
  reductionPct: number
  savedMinutes: number
  projectedMinutes: number
}

/**
 * Per-step view of the selected scenario: only steps with a duration in minutes. A timed step the AI assumed no
 * reduction for counts as 0%. Mirrors how the backend builds `quantified`, so the rows add up to its totals.
 */
export function stepBreakdown(sim: SimulationResult, scenario: ScenarioName): StepRow[] {
  return sim.steps
    .filter((s) => s.current_minutes !== null)
    .map((s) => {
      const pct = (scenario === 'conservative' ? s.conservative_pct : scenario === 'optimistic' ? s.optimistic_pct : s.expected_pct) ?? 0
      const current = s.current_minutes as number
      const saved = (current * pct) / 100
      return { stepId: s.step_id, name: s.name, currentMinutes: current, reductionPct: pct, savedMinutes: saved, projectedMinutes: current - saved }
    })
}
