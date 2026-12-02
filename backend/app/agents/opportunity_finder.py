"""Opportunity Finder agent: recommends AI / automation / redesign opportunities."""
import json

from app.models.schemas import BottleneckReport, OpportunityReport, Process
from app.services.llm import LLMClient
from app.services.structured import complete_validated

SYSTEM_PROMPT = """You are a process-improvement and automation consultant. You receive a current-state process (JSON) and a list of
bottleneck findings. Recommend improvements.

Return ONLY one JSON object:
{
  "opportunities": [{
    "id": "O1",
    "step_ids": [existing step ids],
    "finding_ids": [ids of the findings this addresses; may be empty],
    "type": "ai_assisted"|"automation"|"redesign",
    "title": string,
    "description": string,
    "reasoning": string,
    "expected_benefit": string,
    "risks": [string],
    "human_review_required": boolean,
    "human_review_notes": string
  }]
}

Rules:
- "ai_assisted" = AI supports a person who decides; "automation" = rule-based/system automation;
  "redesign" = change the process itself (remove, merge, reorder or parallelise steps).
- "expected_benefit" is qualitative and conditional ("could reduce..."). NO guaranteed savings or invented numbers.
- "risks": be realistic (accuracy, data quality, change management, compliance).
- "human_review_notes": what a person must review/approve, or why none is needed.
- Ground every recommendation in the process data and findings. Never invent facts, tools the company owns, volumes, costs or percentages.
- Steps involving judgement, approvals, compliance, money or customers keep human review (human_review_required true).
- Prefer a few well-justified recommendations over many generic ones. An empty list is valid.
- Every recommendation must list at least one real step id."""


def find_opportunities(process: Process, bottlenecks: BottleneckReport, llm: LLMClient) -> OpportunityReport:
    """Raises LLMUnavailableError or InvalidModelOutputError. Recommendations always start as 'pending'."""
    known_steps = {s.id for s in process.steps}
    known_findings = {f.id for f in bottlenecks.findings}

    def check(report: OpportunityReport) -> None:
        for o in report.opportunities:
            if [s for s in o.step_ids if s not in known_steps]:
                raise ValueError(f"opportunity {o.id} references unknown step ids; valid ids: {sorted(known_steps)}")
            if [f for f in o.finding_ids if f not in known_findings]:
                raise ValueError(f"opportunity {o.id} references unknown finding ids; valid ids: {sorted(known_findings)}")

    user = (
        f"Process (JSON):\n{json.dumps(process.model_dump(mode='json'), indent=1)}\n\n"
        f"Bottleneck findings (JSON):\n{json.dumps(bottlenecks.model_dump(mode='json'), indent=1)}"
    )
    report = complete_validated(llm, SYSTEM_PROMPT, user, OpportunityReport, check)
    for o in report.opportunities:  # review state belongs to the user, never the model
        o.status, o.edited = "pending", False
    return report
