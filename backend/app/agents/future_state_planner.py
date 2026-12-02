"""Future-State Planner agent: proposes structural edits (remove / combine steps) for ACCEPTED redesign recommendations.

The AI only returns a small plan. Python validates every operation and builds the actual future-state process
(app/services/future_state.py), so the model can never invent steps, drop approvals or touch unaccepted items.
"""
import json

from app.models.schemas import Opportunity, Process
from app.models.stage4 import StructuralPlan
from app.services.future_state import check_plan
from app.services.llm import LLMClient
from app.services.structured import complete_validated

SYSTEM_PROMPT = """You help turn accepted process-redesign recommendations into concrete step changes.

You receive the current-state process (JSON) and accepted redesign recommendations (JSON).
Return ONLY one JSON object:
{
  "operations": [{
    "op": "remove" | "combine",
    "step_ids": [existing step ids],
    "new_name": string (required for combine, omit for remove),
    "opportunity_id": id of the accepted redesign recommendation that justifies this,
    "reasoning": string (why this change is safe and what it achieves)
  }]
}

Rules:
- Only propose a change the recommendation text clearly supports. An empty list is valid and often correct.
- Every step id must be listed in the cited recommendation's step_ids.
- "remove": drop one plain process step that is redundant. Never remove decision, start, end or approval steps.
- "combine": merge 2+ steps that run strictly one after another (A then B, nothing else in between or branching off).
  List them in flow order. Never combine decision, start, end or approval steps.
- Do not invent steps, tools, numbers or durations. Do not add new steps."""


def plan_structure(process: Process, accepted: list[Opportunity], llm: LLMClient) -> StructuralPlan:
    """Raises LLMUnavailableError or InvalidModelOutputError. Returns an empty plan if there is no accepted redesign."""
    redesign = [o for o in accepted if o.type == "redesign"]
    if not redesign:
        return StructuralPlan()

    steps = [
        {"id": s.id, "name": s.name, "type": s.type, "role": s.role, "description": s.description}
        for s in process.steps
    ]
    flow = [{"from": c.source, "to": c.target, "label": c.label} for c in process.connections]
    recs = [
        {"id": o.id, "title": o.title, "description": o.description, "reasoning": o.reasoning, "step_ids": o.step_ids}
        for o in redesign
    ]
    user = (
        f"Steps:\n{json.dumps(steps, indent=1)}\n\nConnections:\n{json.dumps(flow, indent=1)}\n\n"
        f"Accepted redesign recommendations:\n{json.dumps(recs, indent=1)}"
    )
    return complete_validated(llm, SYSTEM_PROMPT, user, StructuralPlan, lambda plan: check_plan(process, accepted, plan))
