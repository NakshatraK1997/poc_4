"""Consolidated assessment summary, assembled deterministically from saved results (no LLM, no new numbers)."""
from datetime import datetime, timezone

from app.models.schemas import BottleneckReport, OpportunityReport, Process
from app.models.stage4 import AssessmentSection, AssessmentSummary, FutureState, SimulationResult
from app.services.future_state import TYPE_LABEL



LEVEL_NOTE = "(qualitative AI estimate)"


def _time_text(sr) -> str:
    q = sr.quantified
    if q is None:
        return "time saving in minutes not available"
    return f"time {q.saved_minutes:g} min saved ({'n/a' if q.saved_pct is None else f'{q.saved_pct:g}%'}) on the steps with stated durations"


def _savings_text(sc) -> str:
    v = sc.savings
    parts = [f"assumed reduction: time {v.time_reduction_pct:g}%, effort {v.effort_reduction_pct:g}%"]
    if v.time_saved_minutes_per_case is not None:
        parts.append(f"{v.time_saved_minutes_per_case:g} min saved per case")
    if v.effort_saved_minutes_per_case is not None:
        parts.append(f"{v.effort_saved_minutes_per_case:g} effort-min saved per case")
    if v.monthly_cost_saved is not None:
        parts.append(f"{v.monthly_cost_saved:g} saved per month")
    elif v.cost_saved_per_case is not None:
        parts.append(f"{v.cost_saved_per_case:g} saved per case")
    return ", ".join(parts)


def build_assessment(
    filename: str,
    process: Process,
    bottlenecks: BottleneckReport | None,
    opportunities: OpportunityReport | None,
    simulation: SimulationResult | None,
    future: FutureState | None,
) -> AssessmentSummary:
    opps = opportunities.opportunities if opportunities else []
    acc = [o for o in opps if o.status == "accepted"]
    findings = bottlenecks.findings if bottlenecks else []
    sections: list[AssessmentSection] = []

    def add(key: str, title: str, lines: list[str]):
        sections.append(AssessmentSection(key=key, title=title, lines=lines or ["None."]))

    add("overview", "Process overview", [
        f"Process: {process.title} (source document: {filename}).",
        *([process.summary] if process.summary else []),
        "All improvement figures in this assessment are estimates, not guarantees.",
    ])

    roles = sorted({s.role for s in process.steps if s.role})
    timed = [s for s in process.steps if s.duration]
    add("current_state", "Current-state summary", [
        f"{len(process.steps)} steps, {len(process.decisions)} decision point(s).",
        f"Roles involved: {', '.join(roles) if roles else 'not stated in the SOP'}.",
        f"Steps with a duration stated in the SOP: {len(timed)} of {len(process.steps)}.",
        *[f"Assumption: {a}" for a in process.assumptions],
    ])

    if bottlenecks is None:
        add("bottlenecks", "Bottlenecks identified (Stage 3)", ["Stage 3 has not been run."])
    else:
        add("bottlenecks", "Bottlenecks identified (Stage 3)", [
            *([bottlenecks.summary] if bottlenecks.summary else []),
            *[
                f"[{f.severity.upper()}] {f.title} (steps {', '.join(f.step_ids)}; "
                f"{'document-supported' if f.evidence_type == 'document_supported' else 'AI-inferred'}): {f.impact}"
                for f in findings
            ],
        ])

    pending = sum(1 for o in opps if o.status == "pending")
    rejected = sum(1 for o in opps if o.status == "rejected")
    add("recommendations", "Accepted recommendations", [
        f"{len(acc)} accepted, {rejected} rejected, {pending} pending (only accepted ones are applied).",
        *[f"{o.id} [{TYPE_LABEL[o.type]}] {o.title} (steps {', '.join(o.step_ids)}): {o.expected_benefit}" for o in acc],
    ])

    if future is None:
        add("future_state", "Proposed future-state process", ["The future-state workflow has not been generated yet."])
    else:
        changed = [c for c in future.changes if c.change != "unchanged"]
        add("future_state", "Proposed future-state process", [
            f"{len(future.process.steps)} steps in the future state (current: {len(process.steps)}); "
            f"{len(changed)} current step(s) affected, {len(future.changes) - len(changed)} unchanged.",
            *[
                f"{c.step_id} {c.step_name}: {c.change.replace('_', ' ')} (via {', '.join(c.opportunity_ids)})"
                for c in changed
            ],
            *[f"Warning: {w}" for w in future.warnings],
        ])

    if simulation is None:
        add("simulation_assumptions", "Simulation assumptions", ["The AI simulation has not been run yet."])
        add("improvements", "Estimated improvements and savings", ["Not available: simulation not run."])
    else:
        assume = [f"{r.opportunity_id}: {a}" for r in simulation.recommendations for a in r.assumptions]
        assume += [f"{sc.scenario.capitalize()}: {a}" for sc in simulation.scenarios for a in sc.assumptions]
        add("simulation_assumptions", "Simulation assumptions", [
            "AI-generated estimate; numbers are calculated in Python from SOP-stated durations and AI-assumed step reductions.",
            f"Durations stated in the SOP (minutes/hours): {simulation.steps_with_duration} of {simulation.steps_total} steps.",
            *assume,
            *[
                f"{st.step_id} {st.name}: assumed reduction {st.conservative_pct:g}/{st.expected_pct:g}/{st.optimistic_pct:g}% "
                f"(conservative/expected/optimistic; confidence {st.confidence}). {st.reasoning}"
                for st in simulation.steps if st.expected_pct is not None
            ],
        ])
        lines = [simulation.overview]
        for sc in simulation.scenarios:
            lines.append(
                f"{sc.scenario.capitalize()} (confidence {sc.confidence}): {sc.summary} Time {sc.time_impact}, effort {sc.effort_impact}, "
                f"efficiency {sc.efficiency_impact} {LEVEL_NOTE}; {_time_text(sc)}; {_savings_text(sc)}. {sc.reasoning}"
            )
        lines += [
            f"{r.opportunity_id}: time {r.time_impact}, effort {r.effort_impact}, automation {r.automation_impact} "
            f"(confidence {r.confidence}). {r.bottleneck_impact}"
            for r in simulation.recommendations
        ]
        add("improvements", "Estimated improvements and savings", lines)

    risks: list[str] = []
    for o in acc:
        risks += [f"{o.id}: {r}" for r in o.risks]
        if o.human_review_required:
            risks.append(f"{o.id} needs human review: {o.human_review_notes}")
    if future:
        approvals = [s for s in future.process.steps if s.mode == "approval_required"]
        risks += [f"Approval required at {s.id} {s.name}." for s in approvals]
    add("risks", "Risks and human-review requirements", risks)

    limits: list[str] = [f"Missing in SOP: {m}" for m in process.missing_information]
    inferred = sum(1 for f in findings if f.evidence_type == "ai_inferred")
    if inferred:
        limits.append(f"{inferred} bottleneck finding(s) are AI-inferred and not stated in the SOP; verify them.")
    if pending:
        limits.append(f"{pending} recommendation(s) are still pending review and are not included.")
    if simulation:
        limits += simulation.unavailable
    limits.append("Estimates are AI-generated from the SOP and accepted recommendations; validate them against real process data.")
    add("limitations", "Missing data and limitations", limits)

    return AssessmentSummary(title=f"Assessment: {process.title}", generated_at=datetime.now(timezone.utc), sections=sections)


def render_markdown(summary: AssessmentSummary) -> str:
    out = [f"# {summary.title}", f"_Generated {summary.generated_at:%Y-%m-%d %H:%M} UTC. All figures are estimates._", ""]
    for s in summary.sections:
        out += [f"## {s.title}", *[f"- {line}" for line in s.lines], ""]
    return "\n".join(out)


def render_docx(summary: AssessmentSummary) -> bytes:
    """Word version of the same report (python-docx, already a dependency)."""
    from io import BytesIO

    from docx import Document

    doc = Document()
    doc.add_heading(summary.title, level=0)
    note = doc.add_paragraph(f"Generated {summary.generated_at:%Y-%m-%d %H:%M} UTC. All figures are estimates.")
    note.runs[0].italic = True
    for s in summary.sections:
        doc.add_heading(s.title, level=1)
        for line in s.lines:
            doc.add_paragraph(line, style="List Bullet")
    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()
