"""Deterministic half of the AI simulation.

The AI (app/agents/simulation_analyst.py) supplies qualitative judgements and, only for steps whose duration is stated
in the SOP, an assumed % time reduction per scenario. Everything numeric happens here, in Python:
- Current time per step comes ONLY from durations written in the SOP as plain minutes/hours ("2 days", ranges and prose are not converted).
- future = current x (1 - assumed %), summed over steps; saved = current - future.
- The AI also assumes an overall % reduction in time and effort per scenario. If the user supplies optional inputs (volume, time/effort
  per case, labour cost per hour) Python multiplies them by those percentages. Missing inputs are never guessed.
"""
import re

from app.models.schemas import Opportunity, Process
from app.models.stage4 import (
    SCENARIOS,
    Quantified,
    Savings,
    ScenarioOut,
    SimulationEstimate,
    SimulationInputs,
    SimulationResult,
    StepTime,
)


class SimulationInputError(ValueError):
    """The simulation cannot run (e.g. nothing is accepted)."""


_DURATION = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*(min(?:ute)?s?|hours?|hrs?|h|m)\s*$", re.IGNORECASE)


def parse_duration_minutes(text: str | None) -> float | None:
    """'<number> <minutes|hours>' -> minutes. Anything else (ranges, days, 'varies') -> None.

    Days/weeks are deliberately not converted: a 'day' could mean 8 working hours or 24 elapsed hours.
    """
    if not text:
        return None
    m = _DURATION.match(text)
    if not m:
        return None
    return float(m.group(1)) * (60 if m.group(2).lower().startswith("h") else 1)


def accepted(opps: list[Opportunity]) -> list[Opportunity]:
    """Only accepted recommendations are ever applied; rejected and pending ones are ignored."""
    return [o for o in opps if o.status == "accepted"]


def duration_minutes(process: Process) -> dict[str, float]:
    """Step id -> minutes, for steps whose SOP duration parses unambiguously."""
    out = {}
    for s in process.steps:
        m = parse_duration_minutes(s.duration)
        if m is not None:
            out[s.id] = m
    return out


def check_estimate(process: Process, acc: list[Opportunity], known_findings: set[str], est: SimulationEstimate) -> None:
    """Raises ValueError (fed back to the model for one retry) if the AI output breaks the rules."""
    want = {o.id for o in acc}
    got = [r.opportunity_id for r in est.recommendations]
    if len(set(got)) != len(got) or set(got) != want:
        raise ValueError(f"recommendations must cover exactly the accepted ids {sorted(want)} once each (got {got})")
    for r in est.recommendations:
        bad = [f for f in r.finding_ids if f not in known_findings]
        if bad:
            raise ValueError(f"{r.opportunity_id} references unknown finding ids {bad}; valid ids: {sorted(known_findings)}")
    names = [s.scenario for s in est.scenarios]
    if sorted(names) != sorted(SCENARIOS):
        raise ValueError(f"scenarios must be exactly {list(SCENARIOS)}, one each (got {names})")
    by = {s.scenario: s for s in est.scenarios}
    for field in ("time_reduction_pct", "effort_reduction_pct"):
        c, e, o = (getattr(by[n], field) for n in SCENARIOS)
        if not (c <= e <= o):
            raise ValueError(f"{field} must satisfy conservative <= expected <= optimistic (got {c}, {e}, {o})")
    timed = duration_minutes(process)
    affected = {sid for o in acc for sid in o.step_ids}
    seen: set[str] = set()
    for sr in est.step_reductions:
        if sr.step_id in seen:
            raise ValueError(f"duplicate step_reductions entry for {sr.step_id}")
        seen.add(sr.step_id)
        if sr.step_id not in timed:
            raise ValueError(
                f"{sr.step_id} has no stated duration in minutes/hours, so no percentage may be given for it "
                f"(allowed steps: {sorted(timed)})"
            )
        if sr.step_id not in affected:
            raise ValueError(f"{sr.step_id} is not covered by any accepted recommendation (affected: {sorted(affected)})")


def _r(v: float | None, n: int = 2) -> float | None:
    return None if v is None else round(v, n)


def compute_savings(inputs: SimulationInputs, time_pct: float, effort_pct: float) -> Savings:
    """User inputs x AI-assumed percentages. Anything whose input is missing stays None. Cost = effort saved x hourly rate."""
    t, e = inputs.time_minutes_per_case, inputs.effort_minutes_per_case
    rate, vol = inputs.labour_cost_per_hour, inputs.monthly_volume
    t_saved = t * time_pct / 100 if t is not None else None
    e_saved = e * effort_pct / 100 if e is not None else None
    cost = e_saved / 60 * rate if e_saved is not None and rate is not None else None
    return Savings(
        time_reduction_pct=time_pct,
        effort_reduction_pct=effort_pct,
        future_time_minutes_per_case=_r(t - t_saved) if t_saved is not None else None,
        time_saved_minutes_per_case=_r(t_saved),
        future_effort_minutes_per_case=_r(e - e_saved) if e_saved is not None else None,
        effort_saved_minutes_per_case=_r(e_saved),
        cost_saved_per_case=_r(cost),
        monthly_time_saved_hours=_r(t_saved * vol / 60) if t_saved is not None and vol is not None else None,
        monthly_effort_saved_hours=_r(e_saved * vol / 60) if e_saved is not None and vol is not None else None,
        monthly_cost_saved=_r(cost * vol) if cost is not None and vol is not None else None,
    )


def build_result(
    process: Process, acc: list[Opportunity], est: SimulationEstimate, inputs: SimulationInputs | None = None
) -> SimulationResult:
    inputs = inputs or SimulationInputs()
    if not acc:
        raise SimulationInputError("No accepted recommendations. Accept at least one recommendation to simulate.")
    timed = duration_minutes(process)
    red = {r.step_id: r for r in est.step_reductions if r.step_id in timed}
    current = sum(timed.values()) if timed else None

    steps = [
        StepTime(
            step_id=s.id,
            name=s.name,
            stated_duration=s.duration,
            current_minutes=timed.get(s.id),
            conservative_pct=red[s.id].conservative_pct if s.id in red else None,
            expected_pct=red[s.id].expected_pct if s.id in red else None,
            optimistic_pct=red[s.id].optimistic_pct if s.id in red else None,
            reasoning=red[s.id].reasoning if s.id in red else None,
            confidence=red[s.id].confidence if s.id in red else None,
        )
        for s in process.steps
    ]

    scenarios: list[ScenarioOut] = []
    by_name = {s.scenario: s for s in est.scenarios}
    for name in SCENARIOS:
        quantified = None
        if current is not None and red:
            future = sum(m * (1 - getattr(red[sid], f"{name}_pct") / 100) if sid in red else m for sid, m in timed.items())
            saved = current - future
            quantified = Quantified(
                future_minutes=round(future, 2),
                saved_minutes=round(saved, 2),
                saved_pct=round(saved / current * 100, 1) if current else None,
            )
        sc = by_name[name]
        scenarios.append(
            ScenarioOut(
                **sc.model_dump(),
                quantified=quantified,
                savings=compute_savings(inputs, sc.time_reduction_pct, sc.effort_reduction_pct),
            )
        )

    unavailable = []
    labels = (
        ("monthly volume", inputs.monthly_volume),
        ("current time per case", inputs.time_minutes_per_case),
        ("current effort per case", inputs.effort_minutes_per_case),
        ("labour cost per hour", inputs.labour_cost_per_hour),
    )
    missing = [label for label, v in labels if v is None]
    if missing:
        unavailable.append(
            f"Not provided: {', '.join(missing)}. The SOP does not contain them, so the matching minutes, hours and cost figures are "
            "not shown. Enter them (optional) to see absolute savings; the AI's % estimates are shown either way."
        )
    if not timed:
        unavailable.append("Process time in minutes: the SOP states no step durations in minutes or hours, so time impact is qualitative only.")
    else:
        if len(timed) < len(process.steps):
            unavailable.append(
                f"Time figures cover only the {len(timed)} of {len(process.steps)} steps with a duration in minutes/hours; "
                "other steps (including durations like days or ranges) are not included."
            )
        if not red:
            unavailable.append("No numeric time estimate: the AI did not assume a reduction for any step with a stated duration.")

    return SimulationResult(
        overview=est.overview,
        accepted_opportunity_ids=[o.id for o in acc],
        steps_affected=list(dict.fromkeys(sid for o in acc for sid in o.step_ids if sid in {s.id for s in process.steps})),
        recommendations=est.recommendations,
        scenarios=scenarios,
        inputs=inputs,
        steps=steps,
        current_minutes=current,
        steps_with_duration=len(timed),
        steps_total=len(process.steps),
        unavailable=unavailable,
    )
