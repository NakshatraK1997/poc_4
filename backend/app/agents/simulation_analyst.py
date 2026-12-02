"""Simulation Analyst agent: estimates the impact of ACCEPTED recommendations.

It returns qualitative impact, reasoning, assumptions and confidence. It may give a % time reduction only for steps whose
duration the SOP states (Python tells it which). Python validates the output and does all arithmetic
(app/simulation/simulator.py), so the model never produces totals or savings (it does assume overall % reductions per scenario).
"""
import json

from app.models.schemas import BottleneckReport, Opportunity, Process
from app.models.stage4 import SimulationEstimate
from app.services.llm import LLMClient
from app.services.structured import complete_validated
from app.simulation.simulator import check_estimate, duration_minutes

SYSTEM_PROMPT = """You are a process-improvement analyst. You receive a current-state process, bottleneck findings, the ACCEPTED
recommendations, the SOP text, and the list of steps whose duration is stated in the SOP. Estimate the impact of the accepted
recommendations on process time, effort, bottlenecks, automation and overall efficiency.

Return ONLY one JSON object:
{
  "overview": string (2-3 sentences, plain language),
  "recommendations": [{          // exactly one entry per accepted recommendation
    "opportunity_id": string,
    "time_impact": "none"|"low"|"medium"|"high",
    "effort_impact": "none"|"low"|"medium"|"high",
    "automation_impact": "none"|"low"|"medium"|"high",
    "bottleneck_impact": string (which bottlenecks it relieves and how),
    "finding_ids": [bottleneck ids it addresses; may be empty],
    "reasoning": string, "assumptions": [string], "confidence": "low"|"medium"|"high"
  }],
  "scenarios": [{                // exactly three: "conservative", "expected", "optimistic"
    "scenario": "conservative"|"expected"|"optimistic",
    "summary": string,
    "time_impact": "none"|"low"|"medium"|"high",
    "effort_impact": "none"|"low"|"medium"|"high",
    "efficiency_impact": "none"|"low"|"medium"|"high",
    "time_reduction_pct": number 0-100,    // assumed overall % cut in process time per case
    "effort_reduction_pct": number 0-100,  // assumed overall % cut in effort (person-time) per case
    "reasoning": string, "assumptions": [string], "confidence": "low"|"medium"|"high"
  }],
  "step_reductions": [{          // OPTIONAL; may be empty
    "step_id": string, "conservative_pct": number, "expected_pct": number, "optimistic_pct": number,
    "reasoning": string, "confidence": "low"|"medium"|"high"
  }]
}

Rules:
- Be evidence-based. Quote or point to the process, findings or SOP in reasoning. Say so when something is an assumption.
- Conservative <= expected <= optimistic in every dimension.
- Numbers: NEVER invent volumes, costs, headcounts, effort minutes or durations. The document usually has none of these.
- DO give "time_reduction_pct" and "effort_reduction_pct" for every scenario: realistic, conditional percentages justified in the reasoning
  and consistent with the impact levels (none ~0, low ~5-15, medium ~15-40, high ~40+). Conservative <= expected <= optimistic.
  They are assumptions: list them in "assumptions" and lower confidence when evidence is thin.
- "step_reductions" are assumed % reductions of a step's STATED duration. Include a step ONLY if it is in the provided list of steps with
  stated durations AND an accepted recommendation covers it. Otherwise give impact levels only. If the list is empty, return [].
- Percentages must be realistic and conditional, with conservative_pct <= expected_pct <= optimistic_pct, each 0-100.
- Steps that need judgement, approvals, compliance or customer contact keep human review; do not assume they disappear.
- Use "none" when a recommendation does not help a dimension, and lower confidence when the evidence is thin."""


def estimate_impact(
    process: Process,
    bottlenecks: BottleneckReport,
    acc: list[Opportunity],
    sop_text: str,
    llm: LLMClient,
    max_chars: int,
) -> SimulationEstimate:
    """Raises LLMUnavailableError or InvalidModelOutputError."""
    timed = duration_minutes(process)
    known_findings = {f.id for f in bottlenecks.findings}
    recs = [
        {
            "id": o.id, "type": o.type, "title": o.title, "description": o.description, "reasoning": o.reasoning,
            "expected_benefit": o.expected_benefit, "risks": o.risks, "step_ids": o.step_ids, "finding_ids": o.finding_ids,
            "human_review_required": o.human_review_required,
        }
        for o in acc
    ]
    text = sop_text[:max_chars]
    user = (
        f"Process (JSON):\n{json.dumps(process.model_dump(mode='json'), indent=1)}\n\n"
        f"Bottleneck findings (JSON):\n{json.dumps(bottlenecks.model_dump(mode='json'), indent=1)}\n\n"
        f"Accepted recommendations (JSON):\n{json.dumps(recs, indent=1)}\n\n"
        f"Steps with a stated duration in minutes (the only steps you may give step_reductions for):\n"
        f"{json.dumps(timed) if timed else 'none'}\n\n"
        f"SOP text{' (truncated)' if len(sop_text) > max_chars else ''}:\n{text}"
    )
    return complete_validated(
        llm, SYSTEM_PROMPT, user, SimulationEstimate, lambda est: check_estimate(process, acc, known_findings, est)
    )
