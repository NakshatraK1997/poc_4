import json
import uuid

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.agents.future_state_planner import plan_structure
from app.main import app
from app.models.schemas import BottleneckReport, Opportunity, OpportunityReport, Process
from app.models.stage4 import StructuralPlan
from app.routers import stage4 as stage4_router
from app.services.assessment import build_assessment, render_markdown
from app.services.future_state import FutureStateError, build_future_state
from app.services.llm import LLMClient, ProviderError
from app.services.structured import InvalidModelOutputError
from app.agents.simulation_analyst import estimate_impact
from app.models.stage4 import SimulationEstimate
from app.models.stage4 import SimulationInputs
from app.simulation.simulator import SimulationInputError, build_result, check_estimate, duration_minutes, parse_duration_minutes

from .test_process_mapper import FakeClient, FakeProvider

PROCESS = {
    "title": "Data intake",
    "summary": "Intake and archive",
    "steps": [
        {"id": "S1", "name": "Receive request", "type": "start", "role": "Clerk"},
        {"id": "S2", "name": "Enter data", "type": "process", "role": "Clerk", "duration": "30 minutes"},
        {"id": "S3", "name": "Validate data", "type": "process", "role": "Analyst", "duration": "2 days"},
        {"id": "S4", "name": "Manager approval", "type": "decision", "role": "Manager"},
        {"id": "S5", "name": "Archive copy", "type": "process", "role": "Clerk"},
        {"id": "S6", "name": "Done", "type": "end"},
    ],
    "decisions": [{"step_id": "S4", "question": "Approved?", "outcomes": ["Yes", "No"]}],
    "connections": [
        {"source": "S1", "target": "S2"},
        {"source": "S2", "target": "S3"},
        {"source": "S3", "target": "S4"},
        {"source": "S4", "target": "S5", "label": "Yes"},
        {"source": "S4", "target": "S2", "label": "No"},
        {"source": "S5", "target": "S6"},
    ],
    "start_step_id": "S1",
    "end_step_ids": ["S6"],
}
FINDING = {
    "id": "B1", "step_ids": ["S3"], "category": "delay", "title": "Slow validation", "description": "d",
    "reasoning": "r", "impact": "Delays cases", "severity": "high", "confidence": "high",
    "evidence_type": "ai_inferred",
}


def opp(oid, typ, steps, status="accepted", review=False, **kw):
    return Opportunity.model_validate({
        "id": oid, "step_ids": steps, "finding_ids": ["B1"], "type": typ, "title": f"Rec {oid}",
        "description": "desc", "reasoning": f"because {oid}", "expected_benefit": "could help",
        "risks": ["Data quality"], "human_review_required": review, "human_review_notes": "A person checks",
        "status": status, **kw,
    })


P = Process.model_validate(PROCESS)


def rec_est(oid="O1", **kw):
    return {
        "opportunity_id": oid, "time_impact": "high", "effort_impact": "medium", "automation_impact": "high",
        "bottleneck_impact": "Relieves B1 by removing the manual wait", "finding_ids": ["B1"],
        "reasoning": "Automation removes the manual step", "assumptions": ["Documents are digital"],
        "confidence": "medium", **kw,
    }


PCT = {"conservative": (20, 10), "expected": (40, 25), "optimistic": (60, 40)}  # (time %, effort %)


def scen_est(name, level="medium", **kw):
    return {"scenario": name, "summary": f"{name} outcome", "time_impact": level, "effort_impact": level,
            "efficiency_impact": level, "time_reduction_pct": PCT[name][0], "effort_reduction_pct": PCT[name][1],
            "reasoning": "because", "assumptions": ["a"], "confidence": "low", **kw}


def est_json(recs=None, reductions=None, scenarios=None):
    return {
        "overview": "Automating intake shortens the process.",
        "recommendations": recs if recs is not None else [rec_est()],
        "scenarios": scenarios if scenarios is not None else [scen_est(n) for n in ("conservative", "expected", "optimistic")],
        "step_reductions": reductions if reductions is not None else [
            {"step_id": "S2", "conservative_pct": 30, "expected_pct": 50, "optimistic_pct": 70,
             "reasoning": "Entry is stated as 30 minutes", "confidence": "medium"}],
    }


EST = SimulationEstimate.model_validate(est_json())
ACC = [opp("O1", "automation", ["S2", "S3"])]
FINDINGS = {"B1"}


def scen(result, name):
    return next(s for s in result.scenarios if s.scenario == name)


# ---------------- simulation (deterministic half) ----------------
def test_parse_duration_only_unambiguous_units():
    assert parse_duration_minutes("30 minutes") == 30
    assert parse_duration_minutes("2 hours") == 120
    assert parse_duration_minutes("1.5h") == 90
    for text in ("2 days", "1-2 hours", "varies", "", None):
        assert parse_duration_minutes(text) is None
    assert duration_minutes(P) == {"S2": 30}


def test_numbers_are_computed_in_python_from_stated_durations():
    r = build_result(P, ACC, EST)
    assert r.ai_generated and r.is_estimate and "estimate" in r.label.lower()
    assert r.current_minutes == 30 and r.steps_with_duration == 1 and r.steps_total == 6
    c, e, o = (scen(r, n).quantified for n in ("conservative", "expected", "optimistic"))
    assert (c.future_minutes, c.saved_minutes, c.saved_pct) == (21, 9, 30)
    assert (e.future_minutes, e.saved_minutes, e.saved_pct) == (15, 15, 50)
    assert (o.future_minutes, o.saved_minutes, o.saved_pct) == (9, 21, 70)
    s2 = next(s for s in r.steps if s.step_id == "S2")
    assert s2.current_minutes == 30 and s2.expected_pct == 50 and s2.reasoning
    assert next(s for s in r.steps if s.step_id == "S3").stated_duration == "2 days"  # kept, not converted
    assert r.steps_affected == ["S2", "S3"]


def test_missing_inputs_listed_and_partial_coverage_flagged():
    r = build_result(P, ACC, EST)
    text = " ".join(r.unavailable)
    assert "monthly volume" in text and "labour cost per hour" in text and "effort per case" in text
    assert "only the 1 of 6 steps" in text
    sv = scen(r, "expected").savings  # AI percentages are always shown; absolute figures need inputs
    assert (sv.time_reduction_pct, sv.effort_reduction_pct) == (40, 25)
    assert sv.time_saved_minutes_per_case is None and sv.monthly_cost_saved is None


def test_optional_inputs_give_absolute_savings_in_python():
    inp = SimulationInputs(monthly_volume=200, time_minutes_per_case=60, effort_minutes_per_case=40, labour_cost_per_hour=30)
    r = build_result(P, ACC, EST, inp)
    sv = scen(r, "expected").savings  # 40% of 60 min, 25% of 40 effort-min
    assert (sv.time_saved_minutes_per_case, sv.future_time_minutes_per_case) == (24, 36)
    assert (sv.effort_saved_minutes_per_case, sv.future_effort_minutes_per_case) == (10, 30)
    assert sv.cost_saved_per_case == 5  # 10 min = 1/6 h x 30
    assert (sv.monthly_time_saved_hours, sv.monthly_effort_saved_hours, sv.monthly_cost_saved) == (80, 33.33, 1000)
    assert not any("Not provided" in u for u in r.unavailable) and r.inputs == inp


def test_partial_inputs_only_fill_what_they_support():
    sv = scen(build_result(P, ACC, EST, SimulationInputs(time_minutes_per_case=60, monthly_volume=10)), "expected").savings
    assert sv.time_saved_minutes_per_case == 24 and sv.monthly_time_saved_hours == 4
    assert sv.effort_saved_minutes_per_case is None and sv.cost_saved_per_case is None


def test_inputs_must_be_positive():
    with pytest.raises(ValueError):
        SimulationInputs(monthly_volume=-1)


def test_ai_percentages_must_be_ordered():
    bad = [scen_est("conservative", time_reduction_pct=50), scen_est("expected"), scen_est("optimistic")]
    with pytest.raises(ValueError, match="time_reduction_pct"):
        check_estimate(P, ACC, FINDINGS, SimulationEstimate.model_validate(est_json(scenarios=bad)))


def test_build_is_deterministic():
    a, b = build_result(P, ACC, EST), build_result(P, ACC, EST)
    assert a.model_dump(exclude={"created_at"}) == b.model_dump(exclude={"created_at"})


def test_no_stated_durations_gives_qualitative_only():
    p = Process.model_validate({**PROCESS, "steps": [{**s, "duration": None} for s in PROCESS["steps"]]})
    r = build_result(p, ACC, SimulationEstimate.model_validate(est_json(reductions=[])))
    assert r.current_minutes is None and all(s.quantified is None for s in r.scenarios)
    assert any("no step durations" in u for u in r.unavailable)
    assert r.scenarios[0].time_impact == "medium" and r.recommendations  # qualitative still present


def test_durations_but_no_ai_reduction_means_no_numbers():
    r = build_result(P, ACC, SimulationEstimate.model_validate(est_json(reductions=[])))
    assert r.current_minutes == 30 and all(s.quantified is None for s in r.scenarios)
    assert any("did not assume a reduction" in u for u in r.unavailable)


def test_no_accepted_recommendations_cannot_simulate():
    with pytest.raises(SimulationInputError, match="No accepted"):
        build_result(P, [], EST)


def test_scenarios_are_ordered_conservative_expected_optimistic():
    shuffled = [scen_est("optimistic"), scen_est("conservative"), scen_est("expected")]
    r = build_result(P, ACC, SimulationEstimate.model_validate(est_json(scenarios=shuffled)))
    assert [s.scenario for s in r.scenarios] == ["conservative", "expected", "optimistic"]


@pytest.mark.parametrize("kwargs,why", [
    ({"recs": []}, "recommendations must cover"),
    ({"recs": [rec_est(), rec_est("O9")]}, "recommendations must cover"),
    ({"recs": [rec_est(finding_ids=["B9"])]}, "unknown finding"),
    ({"scenarios": [scen_est("expected")]}, "scenarios must be exactly"),
    ({"reductions": [{"step_id": "S3", "conservative_pct": 1, "expected_pct": 2, "optimistic_pct": 3,
                      "reasoning": "x", "confidence": "low"}]}, "no stated duration"),
])
def test_check_estimate_rejects_rule_breaks(kwargs, why):
    with pytest.raises(ValueError, match=why):
        check_estimate(P, ACC, FINDINGS, SimulationEstimate.model_validate(est_json(**kwargs)))


def test_check_estimate_rejects_step_no_accepted_recommendation_covers():
    with pytest.raises(ValueError, match="not covered"):
        check_estimate(P, [opp("O1", "automation", ["S3"])], FINDINGS, EST)


def test_reduction_percentages_must_be_ordered_and_in_range():
    bad = {"step_id": "S2", "conservative_pct": 60, "expected_pct": 50, "optimistic_pct": 70, "reasoning": "x", "confidence": "low"}
    with pytest.raises(ValidationError):
        SimulationEstimate.model_validate(est_json(reductions=[bad]))
    with pytest.raises(ValidationError):
        SimulationEstimate.model_validate(est_json(reductions=[{**bad, "conservative_pct": 0, "optimistic_pct": 150}]))


# ---------------- simulation agent ----------------
BN = BottleneckReport.model_validate({"findings": [FINDING]})


def test_agent_returns_valid_estimate():
    got = estimate_impact(P, BN, ACC, "sop text", LLMClient([FakeProvider("f", [json.dumps(est_json())])]), 12000)
    assert got.recommendations[0].opportunity_id == "O1"


def test_agent_prompt_lists_only_timed_steps_and_truncates_text():
    seen = {}

    class Spy(FakeProvider):
        def complete_json(self, system, user):
            seen["user"] = user
            return super().complete_json(system, user)

    estimate_impact(P, BN, ACC, "X" * 500, LLMClient([Spy("f", [json.dumps(est_json())])]), 100)
    assert '{"S2": 30.0}' in seen["user"] and "X" * 100 in seen["user"] and "X" * 101 not in seen["user"]


def test_agent_retries_then_fails_on_rule_breaks():
    bad = json.dumps(est_json(recs=[]))
    prov = FakeProvider("f", [bad, json.dumps(est_json())])
    assert estimate_impact(P, BN, ACC, "t", LLMClient([prov]), 100).overview and prov.calls == 2
    with pytest.raises(InvalidModelOutputError):
        estimate_impact(P, BN, ACC, "t", LLMClient([FakeProvider("f", [bad, bad])]), 100)


# ---------------- future state ----------------
def test_modes_and_unaffected_steps_preserved():
    opps = [opp("O1", "ai_assisted", ["S3"]), opp("O2", "automation", ["S5"])]
    fs = build_future_state(P, opps)
    steps = {s.id: s for s in fs.process.steps}
    assert steps["S3"].mode == "ai_assisted" and steps["S5"].mode == "automated"
    for sid in ("S1", "S2", "S4", "S6"):
        assert steps[sid].mode == "human" and steps[sid].reasoning is None
        assert steps[sid].name == next(s.name for s in P.steps if s.id == sid)
    assert [c.model_dump() for c in fs.process.connections] == [c.model_dump() for c in P.connections]
    assert steps["S3"].opportunity_ids == ["O1"] and "because O1" in steps["S3"].reasoning
    assert {c.step_id: c.change for c in fs.changes}["S2"] == "unchanged"


def test_automation_with_human_review_or_decision_requires_approval():
    fs = build_future_state(P, [opp("O1", "automation", ["S3"], review=True), opp("O2", "automation", ["S4"])])
    modes = {s.id: s.mode for s in fs.process.steps}
    assert modes["S3"] == "approval_required"  # human review flagged
    assert modes["S4"] == "approval_required"  # decision step is never fully automated
    assert "A person checks" in next(s for s in fs.process.steps if s.id == "S3").reasoning


def test_mode_priority_redesigned_over_automated_over_ai():
    fs = build_future_state(P, [opp("O1", "ai_assisted", ["S3"]), opp("O2", "automation", ["S3"])])
    assert next(s for s in fs.process.steps if s.id == "S3").mode == "automated"
    fs = build_future_state(P, [opp("O1", "automation", ["S3"]), opp("O2", "redesign", ["S3"])])
    assert next(s for s in fs.process.steps if s.id == "S3").mode == "redesigned"
    assert any("O2" in w for w in fs.warnings)  # no structural op: flagged, not silently changed


def test_rejected_and_pending_not_applied():
    fs = build_future_state(P, [opp("O1", "automation", ["S3"]), opp("O2", "automation", ["S5"], status="rejected"),
                                 opp("O3", "redesign", ["S2"], status="pending")])
    assert fs.accepted_opportunity_ids == ["O1"]
    assert next(s for s in fs.process.steps if s.id == "S5").mode == "human"
    with pytest.raises(FutureStateError):
        build_future_state(P, [])


def test_remove_step_rewires_connections():
    plan = StructuralPlan.model_validate({"operations": [
        {"op": "remove", "step_ids": ["S5"], "opportunity_id": "O1", "reasoning": "Duplicate of S3 output"}]})
    fs = build_future_state(P, [opp("O1", "redesign", ["S5"])], plan)
    ids = [s.id for s in fs.process.steps]
    assert "S5" not in ids
    assert any(c.source == "S4" and c.target == "S6" and c.label == "Yes" for c in fs.process.connections)
    rem = next(c for c in fs.changes if c.step_id == "S5")
    assert rem.change == "removed" and rem.future_step_id is None and rem.opportunity_ids == ["O1"]
    assert "Duplicate of S3 output" in rem.reasoning
    assert fs.process.decisions[0].step_id == "S4"  # decision branch preserved


def test_combine_steps_keeps_valid_ids_and_edges():
    plan = StructuralPlan.model_validate({"operations": [
        {"op": "combine", "step_ids": ["S2", "S3"], "new_name": "Enter and validate", "opportunity_id": "O1",
         "reasoning": "Validate at entry"}]})
    fs = build_future_state(P, [opp("O1", "redesign", ["S2", "S3"])], plan)
    merged = next(s for s in fs.process.steps if s.id == "S2")
    assert merged.name == "Enter and validate" and merged.mode == "redesigned"
    assert merged.source_step_ids == ["S2", "S3"] and merged.duration is None  # duration is not invented
    assert merged.role == "Clerk / Analyst"
    assert "S3" not in [s.id for s in fs.process.steps]
    edges = {(c.source, c.target, c.label) for c in fs.process.connections}
    assert ("S2", "S4", None) in edges and ("S4", "S2", "No") in edges and ("S2", "S3", None) not in edges
    ch = {c.step_id: c for c in fs.changes}
    assert ch["S3"].change == "combined" and ch["S3"].future_step_id == "S2"


@pytest.mark.parametrize("op,step_ids,why", [
    ("remove", ["S4"], "protected"),       # decision
    ("remove", ["S1"], "protected"),       # start
    ("remove", ["S6"], "protected"),       # end
    ("combine", ["S3", "S5"], "not directly"),
    ("remove", ["S99"], "no such step"),
])
def test_unsafe_operations_rejected(op, step_ids, why):
    body = {"op": op, "step_ids": step_ids, "opportunity_id": "O1", "reasoning": "x", "new_name": "n"}
    plan = StructuralPlan.model_validate({"operations": [body]})
    with pytest.raises(FutureStateError):
        build_future_state(P, [opp("O1", "redesign", step_ids)], plan)


def test_approval_like_step_is_protected_by_name():
    p = Process.model_validate({**PROCESS, "steps": [
        {**s, "name": "Sign-off by lead"} if s["id"] == "S5" else s for s in PROCESS["steps"]]})
    plan = StructuralPlan.model_validate({"operations": [
        {"op": "remove", "step_ids": ["S5"], "opportunity_id": "O1", "reasoning": "x"}]})
    with pytest.raises(FutureStateError, match="protected"):
        build_future_state(p, [opp("O1", "redesign", ["S5"])], plan)


def test_operation_must_cite_accepted_redesign_covering_its_steps():
    plan = StructuralPlan.model_validate({"operations": [
        {"op": "remove", "step_ids": ["S5"], "opportunity_id": "O1", "reasoning": "x"}]})
    with pytest.raises(FutureStateError, match="not an accepted redesign"):
        build_future_state(P, [opp("O1", "redesign", ["S5"], status="pending"), opp("O2", "automation", ["S3"])], plan)
    with pytest.raises(FutureStateError, match="not an accepted redesign"):
        build_future_state(P, [opp("O1", "automation", ["S5"])], plan)
    with pytest.raises(FutureStateError, match="may only change"):
        build_future_state(P, [opp("O1", "redesign", ["S2"])], plan)


# ---------------- planner agent ----------------
GOOD_PLAN = {"operations": [{"op": "remove", "step_ids": ["S5"], "opportunity_id": "O1", "reasoning": "Redundant"}]}
BAD_PLAN = {"operations": [{"op": "remove", "step_ids": ["S4"], "opportunity_id": "O1", "reasoning": "x"}]}


def test_planner_skips_ai_without_redesign():
    prov = FakeProvider("fake", [])
    assert plan_structure(P, [opp("O1", "automation", ["S3"])], LLMClient([prov])).operations == []
    assert prov.calls == 0


def test_planner_retries_when_plan_is_unsafe():
    prov = FakeProvider("fake", [json.dumps(BAD_PLAN), json.dumps(GOOD_PLAN)])
    plan = plan_structure(P, [opp("O1", "redesign", ["S4", "S5"])], LLMClient([prov]))
    assert plan.operations[0].step_ids == ["S5"] and prov.calls == 2


def test_planner_fails_after_two_bad_answers():
    prov = FakeProvider("fake", [json.dumps(BAD_PLAN), json.dumps(BAD_PLAN)])
    with pytest.raises(InvalidModelOutputError):
        plan_structure(P, [opp("O1", "redesign", ["S4", "S5"])], LLMClient([prov]))


# ---------------- assessment ----------------
def test_assessment_marks_missing_data_and_renders_markdown():
    opps = OpportunityReport(opportunities=[opp("O1", "automation", ["S3"]), opp("O2", "ai_assisted", ["S2"], status="pending")])
    bn = BottleneckReport.model_validate({"summary": "Slow", "findings": [FINDING]})
    sim = build_result(P, [opps.opportunities[0]], SimulationEstimate.model_validate(est_json(reductions=[])))
    fut = build_future_state(P, [opps.opportunities[0]])
    s = build_assessment("sop.pdf", P, bn, opps, sim, fut)
    keys = [x.key for x in s.sections]
    assert keys == ["overview", "current_state", "bottlenecks", "recommendations", "future_state",
                    "simulation_assumptions", "improvements", "risks", "limitations"]
    text = render_markdown(s)
    assert "1 accepted, 0 rejected, 1 pending" in text and "not available" in text and "AI-inferred" in text
    empty = build_assessment("sop.pdf", P, None, None, None, None)
    assert "not been run" in render_markdown(empty)


# ---------------- API ----------------
def redesign_opp_json():
    return opp("O3", "redesign", ["S5"]).model_dump(mode="json")


class AlwaysProvider:
    """Returns the same JSON on every call (the simulation may be run several times in one test)."""

    name = "fake"

    def __init__(self, payload):
        self.payload = json.dumps(payload)

    def complete_json(self, system, user):
        return self.payload


@pytest.fixture
def api(monkeypatch):
    doc_id, an_id = str(uuid.uuid4()), str(uuid.uuid4())
    opps = [
        opp("O1", "automation", ["S2", "S3"]).model_dump(mode="json"),
        opp("O2", "ai_assisted", ["S2"], status="pending").model_dump(mode="json"),
    ]
    db = {
        "documents": [{"id": doc_id, "filename": "sop.pdf", "extracted_text": "t"}],
        "analyses": [{
            "id": an_id, "document_id": doc_id, "process": PROCESS,
            "bottlenecks": {"summary": "s", "findings": [FINDING]}, "opportunities": {"opportunities": opps},
            "simulation": None, "future_state": None, "summary": None,
        }],
    }
    monkeypatch.setattr(stage4_router, "get_client", lambda: FakeClient(db))
    monkeypatch.setattr(stage4_router, "get_llm_client", lambda **kw: LLMClient([AlwaysProvider(est_json())]))
    return TestClient(app), db, an_id, monkeypatch


def test_simulation_run_persist_and_retrieve(api):
    client, db, an_id, _ = api
    assert client.get(f"/api/analyses/{an_id}/stage4").status_code == 404
    r = client.post(f"/api/analyses/{an_id}/simulation")  # no request body: nothing to configure
    assert r.status_code == 201
    body = r.json()
    sim = body["simulation"]
    exp = next(s for s in sim["scenarios"] if s["scenario"] == "expected")
    assert exp["quantified"]["saved_minutes"] == 15 and exp["time_impact"] == "medium"
    assert sim["recommendations"][0]["opportunity_id"] == "O1" and sim["recommendations"][0]["confidence"] == "medium"
    assert sim["ai_generated"] is True and body["stale"] is False
    assert db["analyses"][0]["simulation"]["accepted_opportunity_ids"] == ["O1"]
    assert db["analyses"][0]["summary"]["sections"]
    got = client.get(f"/api/analyses/{an_id}/stage4").json()  # persisted, viewable again
    assert got["simulation"]["overview"] and got["future_state"] is None


def test_old_format_saved_simulation_is_ignored_not_a_500(api):
    client, db, an_id, _ = api
    db["analyses"][0]["simulation"] = {"overview": "old", "scenarios": [{"scenario": "expected"}]}
    r = client.get(f"/api/analyses/{an_id}/stage4")
    assert r.status_code == 200 and r.json()["simulation"] is None
    assert client.post(f"/api/analyses/{an_id}/simulation").status_code == 201  # regenerating replaces it


def test_simulation_accepts_optional_inputs_and_persists_them(api):
    client, db, an_id, _ = api
    url = f"/api/analyses/{an_id}/simulation"
    body = {"monthly_volume": 200, "time_minutes_per_case": 60, "effort_minutes_per_case": 40, "labour_cost_per_hour": 30}
    sim = client.post(url, json=body).json()["simulation"]
    exp = next(s for s in sim["scenarios"] if s["scenario"] == "expected")
    assert exp["savings"]["time_saved_minutes_per_case"] == 24 and exp["savings"]["monthly_cost_saved"] == 1000
    assert db["analyses"][0]["simulation"]["inputs"]["monthly_volume"] == 200
    assert client.post(url, json={"monthly_volume": -5}).status_code == 422  # invalid input is rejected, not guessed


def test_simulation_ai_failures_map_to_503_and_502_and_save_nothing(api):
    client, db, an_id, mp = api
    url = f"/api/analyses/{an_id}/simulation"
    down = LLMClient([FakeProvider("groq", [ProviderError("groq", "unavailable", "x")])])
    mp.setattr(stage4_router, "get_llm_client", lambda **kw: down)
    assert client.post(url).status_code == 503
    mp.setattr(stage4_router, "get_llm_client", lambda **kw: LLMClient([FakeProvider("f", ["bad", "worse"])]))
    assert client.post(url).status_code == 502
    assert db["analyses"][0]["simulation"] is None


def test_simulation_without_document_numbers_stays_qualitative(api):
    client, db, an_id, mp = api
    db["analyses"][0]["process"] = {**PROCESS, "steps": [{**s, "duration": None} for s in PROCESS["steps"]]}
    mp.setattr(stage4_router, "get_llm_client", lambda **kw: LLMClient([AlwaysProvider(est_json(reductions=[]))]))
    sim = client.post(f"/api/analyses/{an_id}/simulation").json()["simulation"]
    assert all(s["quantified"] is None for s in sim["scenarios"]) and sim["current_minutes"] is None
    assert any("no step durations" in u for u in sim["unavailable"])


def test_no_accepted_recommendations_is_422(api):
    client, db, an_id, _ = api
    db["analyses"][0]["opportunities"]["opportunities"][0]["status"] = "rejected"
    assert client.post(f"/api/analyses/{an_id}/simulation").status_code == 422
    assert client.post(f"/api/analyses/{an_id}/future-state").status_code == 422


def test_stage3_required_and_unknown_analysis(api):
    client, db, an_id, _ = api
    assert client.post(f"/api/analyses/{uuid.uuid4()}/simulation").status_code == 404
    db["analyses"][0]["opportunities"] = None
    assert client.post(f"/api/analyses/{an_id}/simulation").status_code == 409
    assert client.post(f"/api/analyses/{an_id}/future-state").status_code == 409


def test_future_state_without_redesign_needs_no_ai(api):
    client, db, an_id, mp = api

    def boom(**kw):
        raise AssertionError("AI must not be called without accepted redesign recommendations")

    mp.setattr(stage4_router, "get_llm_client", boom)
    r = client.post(f"/api/analyses/{an_id}/future-state")
    assert r.status_code == 201
    fs = r.json()["future_state"]
    assert {s["id"]: s["mode"] for s in fs["process"]["steps"]}["S3"] == "automated"
    assert db["analyses"][0]["future_state"]["accepted_opportunity_ids"] == ["O1"]


def test_future_state_with_redesign_uses_ai_plan(api):
    client, db, an_id, mp = api
    db["analyses"][0]["opportunities"]["opportunities"].append(redesign_opp_json())
    mp.setattr(stage4_router, "get_llm_client", lambda **kw: LLMClient([FakeProvider("f", [json.dumps(
        {"operations": [{"op": "remove", "step_ids": ["S5"], "opportunity_id": "O3", "reasoning": "Redundant"}]})])]))
    body = client.post(f"/api/analyses/{an_id}/future-state").json()
    assert "S5" not in [s["id"] for s in body["future_state"]["process"]["steps"]]
    assert next(c for c in body["future_state"]["changes"] if c["step_id"] == "S5")["change"] == "removed"


def test_future_state_degrades_gracefully_when_ai_fails(api):
    client, db, an_id, mp = api
    db["analyses"][0]["opportunities"]["opportunities"].append(redesign_opp_json())
    down = LLMClient([FakeProvider("groq", [ProviderError("groq", "unavailable", "x")])])
    mp.setattr(stage4_router, "get_llm_client", lambda **kw: down)
    r = client.post(f"/api/analyses/{an_id}/future-state")
    assert r.status_code == 201
    fs = r.json()["future_state"]
    assert any("AI unavailable" in w for w in fs["warnings"])
    assert {s["id"]: s["mode"] for s in fs["process"]["steps"]}["S5"] == "redesigned"  # kept, flagged
    mp.setattr(stage4_router, "get_llm_client", lambda **kw: LLMClient([FakeProvider("f", ["bad", "worse"])]))
    r = client.post(f"/api/analyses/{an_id}/future-state")
    assert r.status_code == 201 and any("invalid" in w for w in r.json()["future_state"]["warnings"])


def test_results_flagged_stale_after_recommendation_change(api):
    client, db, an_id, _ = api
    client.post(f"/api/analyses/{an_id}/simulation")
    assert client.get(f"/api/analyses/{an_id}/stage4").json()["stale"] is False
    db["analyses"][0]["opportunities"]["opportunities"][1]["status"] = "accepted"
    assert client.get(f"/api/analyses/{an_id}/stage4").json()["stale"] is True


def test_simulation_and_future_state_are_stored_together(api):
    client, db, an_id, _ = api
    client.post(f"/api/analyses/{an_id}/simulation")
    client.post(f"/api/analyses/{an_id}/future-state")
    body = client.get(f"/api/analyses/{an_id}/stage4").json()
    assert body["simulation"] and body["future_state"] and body["stale"] is False
    keys = {s["key"] for s in body["summary"]["sections"]}
    assert {"future_state", "improvements"} <= keys
    assert "not run" not in json.dumps(body["summary"]["sections"][-3])


def test_export_markdown_and_json(api):
    client, _, an_id, _ = api
    assert client.get(f"/api/analyses/{an_id}/stage4/export").status_code == 404
    client.post(f"/api/analyses/{an_id}/simulation")
    md = client.get(f"/api/analyses/{an_id}/stage4/export?format=md")
    assert md.status_code == 200 and "attachment" in md.headers["content-disposition"]
    assert md.text.startswith("# Assessment: Data intake") and "Estimated improvements" in md.text
    js = client.get(f"/api/analyses/{an_id}/stage4/export?format=json")
    assert js.json()["simulation"]["is_estimate"] is True
    assert client.get(f"/api/analyses/{an_id}/stage4/export?format=pdf").status_code == 422


def test_export_word(api):
    import io

    from docx import Document

    client, _, an_id, _ = api
    client.post(f"/api/analyses/{an_id}/simulation")
    r = client.get(f"/api/analyses/{an_id}/stage4/export?format=docx")
    assert r.status_code == 200 and r.headers["content-disposition"].endswith('assessment.docx"')
    text = " ".join(p.text for p in Document(io.BytesIO(r.content)).paragraphs)
    assert "Assessment: Data intake" in text and "Estimated improvements" in text


def test_database_failure_is_503_not_500(api):
    client, _, an_id, mp = api

    class Broken:
        def table(self, *_):
            raise ConnectionError("db down")

    mp.setattr(stage4_router, "get_client", lambda: Broken())
    assert client.get(f"/api/analyses/{an_id}/stage4").status_code == 503
    assert client.post(f"/api/analyses/{an_id}/simulation").status_code == 503
