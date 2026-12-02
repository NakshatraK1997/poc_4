"""Deterministic future-state builder.

Takes the current-state process, the ACCEPTED recommendations and (optionally) a validated structural plan, and
produces the proposed future-state process. Nothing here calls an LLM.

Rules:
- Steps no accepted recommendation lists are copied unchanged (mode "human").
- ai_assisted / automation recommendations change the step's mode only; the graph is untouched.
- Only `redesign` recommendations may remove or combine steps, and only via an explicit, validated StructuralOp.
- Decision steps, start/end steps and approval-like steps are protected: they are never removed or combined.
- Rejected and pending recommendations are never applied.
"""
import re
from collections import OrderedDict

from app.models.schemas import Connection, Decision, Opportunity, Process
from app.models.stage4 import (
    FutureProcess,
    FutureState,
    FutureStep,
    StepChange,
    StepMode,
    StructuralOp,
    StructuralPlan,
)

TYPE_LABEL = {"ai_assisted": "AI-assisted", "automation": "Automation", "redesign": "Redesign"}
_MODE_BY_TYPE: dict[str, StepMode] = {"ai_assisted": "ai_assisted", "automation": "automated", "redesign": "redesigned"}
_PRIORITY = {"ai_assisted": 1, "automated": 2, "redesigned": 3}
_APPROVAL = re.compile(r"approv|sign[- ]?off|authori[sz]|countersign", re.IGNORECASE)


class FutureStateError(ValueError):
    """The requested change cannot be applied safely (also used to feed errors back to the planner for a retry)."""


def is_protected(step) -> bool:
    """Steps whose removal/merging could silently drop a decision or human approval."""
    return step.type != "process" or bool(_APPROVAL.search(f"{step.name} {step.description or ''}"))


class _Graph:
    def __init__(self, process: Process):
        self.steps: OrderedDict[str, FutureStep] = OrderedDict(
            (s.id, FutureStep(**s.model_dump(), source_step_ids=[s.id])) for s in process.steps
        )
        self.edges: list[Connection] = [c.model_copy() for c in process.connections]
        self.decisions: list[Decision] = [d.model_copy() for d in process.decisions]
        self.removed: dict[str, StructuralOp] = {}  # original step id -> op
        self.merged: dict[str, tuple[str, StructuralOp]] = {}  # original step id -> (merged id, op)

    def _in(self, sid): return [e for e in self.edges if e.target == sid]
    def _out(self, sid): return [e for e in self.edges if e.source == sid]

    def _dedupe(self):
        seen, out = set(), []
        for e in self.edges:
            key = (e.source, e.target, e.label)
            if e.source != e.target and key not in seen:
                seen.add(key)
                out.append(e)
        self.edges = out

    def remove(self, op: StructuralOp):
        sid = op.step_ids[0]
        step = self.steps.get(sid)
        if step is None:
            raise FutureStateError(f"cannot remove {sid}: no such step (it may already have been removed or combined)")
        if is_protected(step):
            raise FutureStateError(f"cannot remove {sid} ({step.name}): decision, start/end and approval steps are protected")
        ins, outs = self._in(sid), self._out(sid)
        self.edges = [e for e in self.edges if sid not in (e.source, e.target)]
        for i in ins:  # bridge predecessors to successors so the flow stays connected
            for o in outs:
                self.edges.append(Connection(source=i.source, target=o.target, label=i.label or o.label))
        self._dedupe()
        for original in step.source_step_ids:
            self.removed[original] = op
        del self.steps[sid]

    def combine(self, op: StructuralOp):
        ids = op.step_ids
        if len(set(ids)) != len(ids):
            raise FutureStateError("combine lists the same step twice")
        for sid in ids:
            step = self.steps.get(sid)
            if step is None:
                raise FutureStateError(f"cannot combine {sid}: no such step (it may already have been removed or combined)")
            if is_protected(step):
                raise FutureStateError(f"cannot combine {sid} ({step.name}): decision, start/end and approval steps are protected")
        for a, b in zip(ids, ids[1:]):  # must be a straight sequential chain a -> b -> ...
            if [e.target for e in self._out(a)] != [b] or [e.source for e in self._in(b)] != [a]:
                raise FutureStateError(f"cannot combine {a} and {b}: they are not directly and only connected in sequence")
        parts = [self.steps[i] for i in ids]
        first, last = parts[0], parts[-1]
        roles = list(dict.fromkeys(p.role for p in parts if p.role))
        merged = first.model_copy(
            update={
                "name": op.new_name.strip(),
                "description": "Combines: " + "; ".join(p.name for p in parts),
                "role": " / ".join(roles) if roles else None,
                "duration": None,  # not invented: the combined duration is unknown
                "inputs": list(dict.fromkeys(x for p in parts for x in p.inputs)),
                "outputs": list(dict.fromkeys(x for p in parts for x in p.outputs)),
                "source_step_ids": [s for p in parts for s in p.source_step_ids],
            }
        )
        internal = {(a, b) for a, b in zip(ids, ids[1:])}
        self.edges = [e for e in self.edges if (e.source, e.target) not in internal]
        for e in self.edges:
            if e.source == last.id:
                e.source = first.id
        self._dedupe()
        for p in parts[1:]:
            del self.steps[p.id]
        self.steps[first.id] = merged
        for original in merged.source_step_ids:
            self.merged[original] = (first.id, op)


def _reaches(edges: list[Connection], start: str, targets: set[str]) -> bool:
    seen, stack = {start}, [start]
    while stack:
        cur = stack.pop()
        if cur in targets:
            return True
        for e in edges:
            if e.source == cur and e.target not in seen:
                seen.add(e.target)
                stack.append(e.target)
    return False


def check_plan(process: Process, accepted: list[Opportunity], plan: StructuralPlan) -> None:
    """Raises FutureStateError (a ValueError) if the plan is not allowed. Used as the planner's validation hook."""
    build_future_state(process, accepted, plan)


def _validate_ops(accepted: list[Opportunity], plan: StructuralPlan):
    redesign = {o.id: o for o in accepted if o.type == "redesign"}
    for op in plan.operations:
        opp = redesign.get(op.opportunity_id)
        if opp is None:
            raise FutureStateError(
                f"operation cites {op.opportunity_id}, which is not an accepted redesign recommendation "
                f"(allowed: {sorted(redesign)})"
            )
        outside = [s for s in op.step_ids if s not in opp.step_ids]
        if outside:
            raise FutureStateError(f"{op.opportunity_id} does not list step(s) {outside}; it may only change {opp.step_ids}")


def _reasoning(opps: list[Opportunity], extra: list[str]) -> str:
    parts = [f"{o.id} ({TYPE_LABEL[o.type]}): {o.title}. {o.reasoning}" for o in opps]
    parts += extra
    notes = [f"Human review: {o.human_review_notes}" for o in opps if o.human_review_required]
    return " ".join(parts + notes)


def build_future_state(process: Process, accepted: list[Opportunity], plan: StructuralPlan | None = None) -> FutureState:
    accepted = [o for o in accepted if o.status == "accepted"]  # defence in depth: never apply pending/rejected
    if not accepted:
        raise FutureStateError("No accepted recommendations to apply.")
    plan = plan or StructuralPlan()
    _validate_ops(accepted, plan)

    g = _Graph(process)
    for op in plan.operations:
        g.remove(op) if op.op == "remove" else g.combine(op)

    warnings: list[str] = []
    ops_by_opp: dict[str, list[StructuralOp]] = {}
    for op in plan.operations:
        ops_by_opp.setdefault(op.opportunity_id, []).append(op)
    for o in accepted:
        if o.type == "redesign" and o.id not in ops_by_opp:
            warnings.append(
                f"{o.id} is a redesign recommendation but no structural change (remove/combine) was applied; "
                "its steps are marked Redesigned and need to be detailed by the process owner."
            )

    # ---- modes for surviving steps
    for step in g.steps.values():
        applying = [o for o in accepted if set(o.step_ids) & set(step.source_step_ids)]
        extra = [f"{op.reasoning}" for op in plan.operations if op.op == "combine" and op.step_ids[0] == step.id]
        if not applying:
            continue
        mode: StepMode = max((_MODE_BY_TYPE[o.type] for o in applying), key=lambda m: _PRIORITY[m])
        needs_review = step.type == "decision" or is_protected(step) or any(o.human_review_required for o in applying)
        if mode == "automated" and needs_review:
            mode = "approval_required"  # automate the work, but a person must still approve it
        step.mode = mode
        step.opportunity_ids = [o.id for o in applying]
        step.reasoning = _reasoning(applying, extra)

    # ---- per-step change records for the comparison view
    changes: list[StepChange] = []
    for s in process.steps:
        if s.id in g.removed:
            op = g.removed[s.id]
            o = next(x for x in accepted if x.id == op.opportunity_id)
            changes.append(StepChange(step_id=s.id, step_name=s.name, change="removed", opportunity_ids=[o.id],
                                      reasoning=_reasoning([o], [op.reasoning])))
        elif s.id in g.merged:
            mid, op = g.merged[s.id]
            o = next(x for x in accepted if x.id == op.opportunity_id)
            changes.append(StepChange(step_id=s.id, step_name=s.name, future_step_id=mid, change="combined",
                                      opportunity_ids=[o.id], reasoning=_reasoning([o], [op.reasoning])))
        else:
            fs = g.steps[s.id]
            change = "unchanged" if fs.mode == "human" else fs.mode
            changes.append(StepChange(step_id=s.id, step_name=s.name, future_step_id=s.id, change=change,
                                      opportunity_ids=fs.opportunity_ids, reasoning=fs.reasoning))

    kept = set(g.steps)
    process_out = FutureProcess(
        title=f"{process.title} (proposed future state)",
        summary=f"Proposed future state after applying {len(accepted)} accepted recommendation(s). Unaffected steps are unchanged.",
        steps=list(g.steps.values()),
        decisions=[d for d in g.decisions if d.step_id in kept],
        connections=g.edges,
        start_step_id=process.start_step_id,
        end_step_ids=process.end_step_ids,
        assumptions=process.assumptions,
        missing_information=process.missing_information,
    )
    if _reaches(process.connections, process.start_step_id, set(process.end_step_ids)) and not _reaches(
        g.edges, process.start_step_id, set(process.end_step_ids)
    ):
        raise FutureStateError("the change would disconnect the start of the process from its end")

    return FutureState(process=process_out, changes=changes, accepted_opportunity_ids=[o.id for o in accepted], warnings=warnings)
