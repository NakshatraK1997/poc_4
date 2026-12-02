import json
import uuid

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.agents.bottleneck_analyst import analyze_bottlenecks
from app.agents.opportunity_finder import find_opportunities
from app.main import app
from app.models.schemas import BottleneckFinding, BottleneckReport, Process
from app.routers import stage3 as stage3_router
from app.services.llm import LLMClient, ProviderError
from app.services.structured import InvalidModelOutputError

from .test_process_mapper import VALID, FakeClient, FakeProvider

PROCESS = Process.model_validate(VALID)

FINDING = {
    "id": "B1",
    "step_ids": ["S2"],
    "category": "delay",
    "title": "Manager approval wait",
    "description": "Approval waits on one manager",
    "reasoning": "Single approver",
    "impact": "Slower reimbursement",
    "severity": "high",
    "confidence": "medium",
    "evidence_type": "document_supported",
    "evidence": "Manager approves expenses over the limit",
}
BOTTLENECKS = {"summary": "One main delay", "findings": [FINDING]}
OPP = {
    "id": "O1",
    "step_ids": ["S2"],
    "finding_ids": ["B1"],
    "type": "ai_assisted",
    "title": "Pre-check expenses",
    "description": "AI pre-screens claims",
    "reasoning": "Reduces manager load",
    "expected_benefit": "Could shorten approval time",
    "risks": ["Misclassification"],
    "human_review_required": True,
    "human_review_notes": "Manager confirms flagged claims",
    "status": "accepted",  # model must not be able to pre-set review state
}
OPPS = {"opportunities": [OPP]}


def _llm(*replies):
    return LLMClient([FakeProvider("fake", replies)])


# ---- schemas ----
def test_document_supported_requires_evidence():
    with pytest.raises(ValidationError):
        BottleneckFinding.model_validate({**FINDING, "evidence": None})
    BottleneckFinding.model_validate({**FINDING, "evidence_type": "ai_inferred", "evidence": None})


def test_duplicate_finding_ids_rejected():
    with pytest.raises(ValidationError):
        BottleneckReport.model_validate({"findings": [FINDING, FINDING]})


# ---- agents ----
def test_bottleneck_agent_ok():
    r = analyze_bottlenecks(PROCESS, "sop", _llm(json.dumps(BOTTLENECKS)))
    assert r.findings[0].evidence_type == "document_supported"


def test_bottleneck_agent_retries_on_unknown_step():
    bad = {"findings": [{**FINDING, "step_ids": ["S99"]}]}
    prov = FakeProvider("fake", [json.dumps(bad), json.dumps(BOTTLENECKS)])
    assert analyze_bottlenecks(PROCESS, "sop", LLMClient([prov])).findings[0].step_ids == ["S2"]
    assert prov.calls == 2


def test_bottleneck_agent_fails_after_two_invalid():
    prov = FakeProvider("fake", ["nope", "{}x"])
    with pytest.raises(InvalidModelOutputError):
        analyze_bottlenecks(PROCESS, "sop", LLMClient([prov]))


def test_bottleneck_agent_falls_back_to_second_provider():
    primary = FakeProvider("groq", [ProviderError("groq", "rate_limit", "limit")])
    fallback = FakeProvider("gemini", [json.dumps(BOTTLENECKS)])
    assert analyze_bottlenecks(PROCESS, "sop", LLMClient([primary, fallback])).findings


def test_opportunity_agent_resets_review_state_and_checks_refs():
    report = BottleneckReport.model_validate(BOTTLENECKS)
    got = find_opportunities(PROCESS, report, _llm(json.dumps(OPPS)))
    assert got.opportunities[0].status == "pending"
    bad = {"opportunities": [{**OPP, "finding_ids": ["B9"]}]}
    with pytest.raises(InvalidModelOutputError):
        find_opportunities(PROCESS, report, _llm(json.dumps(bad), json.dumps(bad)))


# ---- API ----
@pytest.fixture
def api(monkeypatch):
    doc_id, an_id = str(uuid.uuid4()), str(uuid.uuid4())
    db = {
        "documents": [{"id": doc_id, "extracted_text": "Manager approves expenses over the limit"}],
        "analyses": [{"id": an_id, "document_id": doc_id, "process": VALID, "bottlenecks": None, "opportunities": None}],
    }
    monkeypatch.setattr(stage3_router, "get_client", lambda: FakeClient(db))
    return TestClient(app), db, an_id, monkeypatch


def test_run_get_and_review_flow(api):
    client, db, an_id, mp = api
    mp.setattr(stage3_router, "get_llm_client", lambda **kw: _llm(json.dumps(BOTTLENECKS), json.dumps(OPPS)))
    assert client.get(f"/api/analyses/{an_id}/stage3").status_code == 404

    r = client.post(f"/api/analyses/{an_id}/stage3")
    assert r.status_code == 201
    body = r.json()
    assert body["bottlenecks"]["findings"][0]["id"] == "B1"
    assert body["opportunities"]["opportunities"][0]["status"] == "pending"

    assert client.get(f"/api/analyses/{an_id}/stage3").json()["bottlenecks"]["summary"] == "One main delay"

    p = client.patch(f"/api/analyses/{an_id}/opportunities/O1", json={"status": "accepted"})
    o = p.json()["opportunities"]["opportunities"][0]
    assert o["status"] == "accepted" and o["edited"] is False

    p = client.patch(f"/api/analyses/{an_id}/opportunities/O1", json={"title": "Edited title"})
    o = p.json()["opportunities"]["opportunities"][0]
    assert o["title"] == "Edited title" and o["edited"] is True and o["status"] == "accepted"
    assert db["analyses"][0]["opportunities"]["opportunities"][0]["title"] == "Edited title"


def test_patch_errors(api):
    client, db, an_id, mp = api
    mp.setattr(stage3_router, "get_llm_client", lambda **kw: _llm(json.dumps(BOTTLENECKS), json.dumps(OPPS)))
    assert client.patch(f"/api/analyses/{an_id}/opportunities/O1", json={"status": "accepted"}).status_code == 404
    client.post(f"/api/analyses/{an_id}/stage3")
    assert client.patch(f"/api/analyses/{an_id}/opportunities/NOPE", json={"status": "accepted"}).status_code == 404
    assert client.patch(f"/api/analyses/{an_id}/opportunities/O1", json={}).status_code == 422
    assert client.patch(f"/api/analyses/{an_id}/opportunities/O1", json={"status": "maybe"}).status_code == 422
    assert client.patch(f"/api/analyses/{an_id}/opportunities/O1", json={"title": ""}).status_code == 422


def test_unknown_analysis_is_404(api):
    client, *_ = api
    assert client.post(f"/api/analyses/{uuid.uuid4()}/stage3").status_code == 404


def test_second_agent_failure_keeps_findings(api):
    client, db, an_id, mp = api
    mp.setattr(stage3_router, "get_llm_client", lambda **kw: _llm(json.dumps(BOTTLENECKS), "bad", "worse"))
    assert client.post(f"/api/analyses/{an_id}/stage3").status_code == 502
    saved = db["analyses"][0]
    assert saved["bottlenecks"]["findings"] and saved["opportunities"] is None
    assert client.get(f"/api/analyses/{an_id}/stage3").json()["opportunities"] is None


def test_first_agent_failure_saves_nothing_and_providers_down_is_503(api):
    client, db, an_id, mp = api
    mp.setattr(stage3_router, "get_llm_client", lambda **kw: _llm("bad", "worse"))
    assert client.post(f"/api/analyses/{an_id}/stage3").status_code == 502
    assert db["analyses"][0]["bottlenecks"] is None
    down = LLMClient([FakeProvider("groq", [ProviderError("groq", "unavailable", "x")])])
    mp.setattr(stage3_router, "get_llm_client", lambda **kw: down)
    assert client.post(f"/api/analyses/{an_id}/stage3").status_code == 503


# ---- rate-limit wait/retry ----
def test_rate_limit_waits_then_retries(monkeypatch):
    sleeps = []
    monkeypatch.setattr("app.services.llm.time.sleep", sleeps.append)
    prov = FakeProvider("groq", [ProviderError("groq", "rate_limit", "limit", retry_after=16.1), "ok"])
    assert LLMClient([prov], rate_limit_retries=1).complete_json("s", "u") == "ok"
    assert sleeps == [pytest.approx(17.1)]


def test_rate_limit_not_retried_by_default_or_when_wait_too_long(monkeypatch):
    sleeps = []
    monkeypatch.setattr("app.services.llm.time.sleep", sleeps.append)
    short = ProviderError("groq", "rate_limit", "limit", retry_after=5)
    with pytest.raises(Exception):
        LLMClient([FakeProvider("groq", [short])]).complete_json("s", "u")
    long = ProviderError("groq", "rate_limit", "limit", retry_after=600)
    with pytest.raises(Exception):
        LLMClient([FakeProvider("groq", [long])], rate_limit_retries=1).complete_json("s", "u")
    assert sleeps == []
