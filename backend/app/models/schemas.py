from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator


class DocumentSummary(BaseModel):
    id: UUID
    filename: str
    mime_type: str
    size_bytes: int
    status: str
    created_at: datetime


class DocumentDetail(DocumentSummary):
    extracted_text: str


# ---- Stage 2: process mapping ----
StepType = Literal["start", "process", "decision", "end"]


def _nulls_to_empty_lists(data, keys):
    """LLMs often send null for an empty list; treat that as []."""
    if isinstance(data, dict):
        return {k: ([] if v is None and k in keys else v) for k, v in data.items()}
    return data


class ProcessStep(BaseModel):
    @model_validator(mode="before")
    @classmethod
    def _lists(cls, data):
        return _nulls_to_empty_lists(data, {"inputs", "outputs"})

    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    type: StepType = "process"
    description: str | None = None
    role: str | None = None
    inputs: list[str] = []
    outputs: list[str] = []
    duration: str | None = None


class Decision(BaseModel):
    @model_validator(mode="before")
    @classmethod
    def _lists(cls, data):
        return _nulls_to_empty_lists(data, {"outcomes"})

    step_id: str
    question: str
    outcomes: list[str] = []


class Connection(BaseModel):
    source: str
    target: str
    label: str | None = None


class Process(BaseModel):
    @model_validator(mode="before")
    @classmethod
    def _defaults(cls, data):
        """Tolerate common LLM omissions: null lists, and missing start/end ids that the step types already imply."""
        data = _nulls_to_empty_lists(data, {"decisions", "connections", "assumptions", "missing_information"})
        if not isinstance(data, dict) or not isinstance(data.get("steps"), list):
            return data
        steps = [s for s in data["steps"] if isinstance(s, dict)]
        data = dict(data)
        if not data.get("start_step_id"):
            start = next((s.get("id") for s in steps if s.get("type") == "start"), None)
            if start:
                data["start_step_id"] = start
        if not data.get("end_step_ids"):
            ends = [s.get("id") for s in steps if s.get("type") == "end" and s.get("id")]
            if ends:
                data["end_step_ids"] = ends
        return data

    title: str = Field(min_length=1)
    summary: str | None = None
    steps: list[ProcessStep] = Field(min_length=1)
    decisions: list[Decision] = []
    connections: list[Connection] = []
    start_step_id: str
    end_step_ids: list[str] = Field(min_length=1)
    assumptions: list[str] = []
    missing_information: list[str] = []

    @model_validator(mode="after")
    def _check_references(self):
        ids = [s.id for s in self.steps]
        if len(set(ids)) != len(ids):
            raise ValueError("step ids must be unique")
        known = set(ids)
        refs = [self.start_step_id, *self.end_step_ids]
        refs += [d.step_id for d in self.decisions]
        refs += [c.source for c in self.connections] + [c.target for c in self.connections]
        unknown = sorted({r for r in refs if r not in known})
        if unknown:
            raise ValueError(f"references unknown step ids: {unknown}")
        return self


class AnalysisOut(BaseModel):
    id: UUID
    document_id: UUID
    process: Process
    created_at: datetime


# ---- Stage 3: bottlenecks & opportunities ----
FindingCategory = Literal["manual_task", "repetitive_task", "delay", "handoff", "inefficiency", "rework", "other"]
Level = Literal["low", "medium", "high"]
EvidenceType = Literal["document_supported", "ai_inferred"]
OpportunityType = Literal["ai_assisted", "automation", "redesign"]
ReviewStatus = Literal["pending", "accepted", "rejected"]


class BottleneckFinding(BaseModel):
    id: str = Field(min_length=1)
    step_ids: list[str] = Field(min_length=1)
    category: FindingCategory
    title: str = Field(min_length=1)
    description: str = Field(min_length=1)
    reasoning: str = Field(min_length=1)
    impact: str = Field(min_length=1)
    severity: Level
    confidence: Level
    evidence_type: EvidenceType
    evidence: str | None = None  # short SOP quote; required when document_supported

    @model_validator(mode="after")
    def _evidence_required(self):
        if self.evidence_type == "document_supported" and not (self.evidence and self.evidence.strip()):
            raise ValueError(f"finding {self.id}: document_supported findings must quote evidence from the SOP")
        return self


class BottleneckReport(BaseModel):
    summary: str | None = None
    findings: list[BottleneckFinding] = []

    @model_validator(mode="after")
    def _unique_ids(self):
        ids = [f.id for f in self.findings]
        if len(set(ids)) != len(ids):
            raise ValueError("finding ids must be unique")
        return self


class Opportunity(BaseModel):
    id: str = Field(min_length=1)
    step_ids: list[str] = Field(min_length=1)
    finding_ids: list[str] = []
    type: OpportunityType
    title: str = Field(min_length=1)
    description: str = Field(min_length=1)
    reasoning: str = Field(min_length=1)
    expected_benefit: str = Field(min_length=1)  # qualitative; no guaranteed numbers
    risks: list[str] = []
    human_review_required: bool = True
    human_review_notes: str = Field(min_length=1)
    # User review state (never produced by the AI)
    status: ReviewStatus = "pending"
    edited: bool = False


class OpportunityReport(BaseModel):
    opportunities: list[Opportunity] = []

    @model_validator(mode="after")
    def _unique_ids(self):
        ids = [o.id for o in self.opportunities]
        if len(set(ids)) != len(ids):
            raise ValueError("opportunity ids must be unique")
        return self


class Stage3Out(BaseModel):
    analysis_id: UUID
    bottlenecks: BottleneckReport | None = None
    opportunities: OpportunityReport | None = None
    updated_at: datetime | None = None


class OpportunityPatch(BaseModel):
    """User edits to a recommendation. Only provided fields change."""

    status: ReviewStatus | None = None
    title: str | None = Field(default=None, min_length=1)
    description: str | None = Field(default=None, min_length=1)
    expected_benefit: str | None = Field(default=None, min_length=1)
    risks: list[str] | None = None
    human_review_notes: str | None = Field(default=None, min_length=1)
