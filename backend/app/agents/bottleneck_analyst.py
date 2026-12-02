"""Bottleneck Analyst agent: finds inefficiencies in a saved current-state process."""
import json

from app.models.schemas import BottleneckReport, Process
from app.services.llm import LLMClient
from app.services.structured import complete_validated

SYSTEM_PROMPT = """You are a process-improvement analyst. You receive a current-state process (JSON) extracted from an SOP,
plus the original SOP text. Identify bottlenecks and inefficiencies.

Look for: manual tasks, repetitive tasks, delays/waiting, handoffs between roles, general inefficiencies, and likely rework loops.

Return ONLY one JSON object:
{
  "summary": string,
  "findings": [{
    "id": "B1",
    "step_ids": [existing step ids from the process],
    "category": "manual_task"|"repetitive_task"|"delay"|"handoff"|"inefficiency"|"rework"|"other",
    "title": string,
    "description": string,
    "reasoning": string,
    "impact": string,
    "severity": "low"|"medium"|"high",
    "confidence": "low"|"medium"|"high",
    "evidence_type": "document_supported"|"ai_inferred",
    "evidence": string|null
  }]
}

Rules:
- "reasoning" explains why this is a problem. "impact" is the qualitative effect (time, errors, cost, risk); never invent numbers.
- "document_supported": the SOP text or process data states or clearly shows the problem; quote it in "evidence" (required).
  "ai_inferred": your judgement from typical practice; the SOP does not say it. Be honest: when unsure use ai_inferred and lower confidence.
- Tag a finding only with the specific steps where the problem occurs (normally 1-4). If a problem spans the whole process, tag
  only its most representative steps and describe the rest in the text. Do not list every step.
- Something the SOP does NOT mention (a missing approval, no parallelism, no exception handling) cannot be quoted, so it is "ai_inferred".
- Every finding must reference real step ids from the process. Never invent steps, durations, volumes or costs.
- Only report issues you can justify. Zero findings is a valid answer. Order findings by severity, highest first."""


def _build_user(process: Process, sop_text: str, max_chars: int) -> str:
    return (
        f"Process (JSON):\n{json.dumps(process.model_dump(mode='json'), indent=1)}\n\n"
        f"Original SOP text:\n{sop_text[:max_chars]}"
    )


def analyze_bottlenecks(process: Process, sop_text: str, llm: LLMClient, max_chars: int = 12000) -> BottleneckReport:
    """Raises LLMUnavailableError or InvalidModelOutputError."""
    known = {s.id for s in process.steps}

    def check(report: BottleneckReport) -> None:
        for f in report.findings:
            unknown = [s for s in f.step_ids if s not in known]
            if unknown:
                raise ValueError(f"finding {f.id} references unknown step ids {unknown}; valid ids: {sorted(known)}")

    return complete_validated(llm, SYSTEM_PROMPT, _build_user(process, sop_text, max_chars), BottleneckReport, check)
