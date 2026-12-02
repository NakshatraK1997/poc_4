"""Stage 4 models: simulation (optional inputs, AI estimates, results), future-state process, assessment summary."""
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from app.models.schemas import Process, ProcessStep

# ---------------- AI simulation ----------------
ScenarioName = Literal["conservative", "expected", "optimistic"]
SCENARIOS: tuple[ScenarioName, ...] = ("conservative", "expected", "optimistic")
Impact = Literal["none", "low", "medium", "high"]
Confidence = Literal["low", "medium", "high"]


class RecommendationEstimate(BaseModel):
    """AI's qualitative view of one accepted recommendation."""

    opportunity_id: str = Field(min_length=1)
    time_impact: Impact
    effort_impact: Impact
    automation_impact: Impact
    bottleneck_impact: str = Field(min_length=1)  # which bottlenecks it relieves and how
    finding_ids: list[str] = []
    reasoning: str = Field(min_length=1)
    assumptions: list[str] = []
    confidence: Confidence


class ScenarioEstimate(BaseModel):
    scenario: ScenarioName
    summary: str = Field(min_length=1)
    time_impact: Impact
    effort_impact: Impact
    efficiency_impact: Impact
    time_reduction_pct: float = Field(ge=0, le=100)  # AI-assumed overall % reduction in process time per case
    effort_reduction_pct: float = Field(ge=0, le=100)  # AI-assumed overall % reduction in effort per case
    reasoning: str = Field(min_length=1)
    assumptions: list[str] = []
    confidence: Confidence


class StepReduction(BaseModel):
    """AI-assumed % time reduction for a step whose duration is stated in the SOP. An assumption, not a measurement."""

    step_id: str = Field(min_length=1)
    conservative_pct: float = Field(ge=0, le=100)
    expected_pct: float = Field(ge=0, le=100)
    optimistic_pct: float = Field(ge=0, le=100)
    reasoning: str = Field(min_length=1)
    confidence: Confidence

    @model_validator(mode="after")
    def _ordered(self):
        if not (self.conservative_pct <= self.expected_pct <= self.optimistic_pct):
            raise ValueError(f"{self.step_id}: need conservative <= expected <= optimistic")
        return self


class SimulationEstimate(BaseModel):
    """Everything the AI is allowed to return for the simulation. Python adds all numbers derived from it."""

    overview: str = Field(min_length=1)
    recommendations: list[RecommendationEstimate]
    scenarios: list[ScenarioEstimate]
    step_reductions: list[StepReduction] = []


class Quantified(BaseModel):
    """Deterministic arithmetic on SOP-stated durations and AI-assumed step reductions."""

    future_minutes: float
    saved_minutes: float
    saved_pct: float | None = None


class SimulationInputs(BaseModel):
    """Optional user-supplied process facts. Missing values just mean the matching figures are not shown."""

    monthly_volume: float | None = Field(default=None, gt=0)
    time_minutes_per_case: float | None = Field(default=None, gt=0)
    effort_minutes_per_case: float | None = Field(default=None, gt=0)
    labour_cost_per_hour: float | None = Field(default=None, gt=0)


class Savings(BaseModel):
    """Deterministic arithmetic: user inputs x the AI's assumed % reductions. Fields stay None when an input is missing."""

    time_reduction_pct: float
    effort_reduction_pct: float
    future_time_minutes_per_case: float | None = None
    time_saved_minutes_per_case: float | None = None
    future_effort_minutes_per_case: float | None = None
    effort_saved_minutes_per_case: float | None = None
    cost_saved_per_case: float | None = None
    monthly_time_saved_hours: float | None = None
    monthly_effort_saved_hours: float | None = None
    monthly_cost_saved: float | None = None


class ScenarioOut(ScenarioEstimate):
    quantified: Quantified | None = None
    savings: Savings | None = None


class StepTime(BaseModel):
    step_id: str
    name: str
    stated_duration: str | None
    current_minutes: float | None  # parsed from the SOP, None when absent/unparseable
    conservative_pct: float | None = None
    expected_pct: float | None = None
    optimistic_pct: float | None = None
    reasoning: str | None = None
    confidence: Confidence | None = None


class SimulationResult(BaseModel):
    is_estimate: bool = True
    ai_generated: bool = True
    label: str = "AI-generated estimate based on the process, the SOP text and the accepted recommendations. Not a guarantee."
    overview: str
    accepted_opportunity_ids: list[str]
    steps_affected: list[str]
    recommendations: list[RecommendationEstimate]
    scenarios: list[ScenarioOut]
    inputs: SimulationInputs = SimulationInputs()
    steps: list[StepTime]
    current_minutes: float | None = None  # sum of SOP-stated durations that could be parsed
    steps_with_duration: int = 0
    steps_total: int = 0
    unavailable: list[str]  # metrics that cannot be given, and why
    opportunities_fingerprint: str = ""  # identifies the accepted recommendations this was calculated from
    created_at: datetime | None = None


# ---------------- Future-state process ----------------
StepMode = Literal["human", "ai_assisted", "automated", "redesigned", "approval_required"]
ChangeType = Literal["unchanged", "ai_assisted", "automated", "redesigned", "approval_required", "combined", "removed"]


class FutureStep(ProcessStep):
    mode: StepMode = "human"
    opportunity_ids: list[str] = []
    reasoning: str | None = None  # why this step changed (None for unchanged steps)
    source_step_ids: list[str] = []  # current-state steps this step came from


class FutureProcess(Process):
    steps: list[FutureStep] = Field(min_length=1)


class StepChange(BaseModel):
    """Disposition of one current-state step in the future state."""

    step_id: str
    step_name: str
    future_step_id: str | None = None  # None when removed
    change: ChangeType
    opportunity_ids: list[str] = []
    reasoning: str | None = None


class StructuralOp(BaseModel):
    op: Literal["remove", "combine"]
    step_ids: list[str] = Field(min_length=1)
    new_name: str | None = None  # for combine
    opportunity_id: str = Field(min_length=1)
    reasoning: str = Field(min_length=1)

    @model_validator(mode="after")
    def _shape(self):
        if self.op == "remove" and len(self.step_ids) != 1:
            raise ValueError("remove takes exactly one step id")
        if self.op == "combine":
            if len(self.step_ids) < 2:
                raise ValueError("combine needs at least two step ids")
            if not (self.new_name and self.new_name.strip()):
                raise ValueError("combine needs new_name")
        return self


class StructuralPlan(BaseModel):
    """What the AI is allowed to return: structural edits only, for accepted redesign recommendations."""

    operations: list[StructuralOp] = []


class FutureState(BaseModel):
    process: FutureProcess
    changes: list[StepChange]
    accepted_opportunity_ids: list[str]
    warnings: list[str] = []
    opportunities_fingerprint: str = ""
    created_at: datetime | None = None


# ---------------- Assessment summary ----------------
class AssessmentSection(BaseModel):
    key: str
    title: str
    lines: list[str]  # plain-text bullet lines; rendered as a list in the UI / markdown


class AssessmentSummary(BaseModel):
    title: str
    generated_at: datetime
    sections: list[AssessmentSection]


class Stage4Out(BaseModel):
    analysis_id: UUID
    simulation: SimulationResult | None = None
    future_state: FutureState | None = None
    summary: AssessmentSummary | None = None
    stale: bool = False  # recommendations were reviewed/edited after these results were produced
    updated_at: datetime | None = None
