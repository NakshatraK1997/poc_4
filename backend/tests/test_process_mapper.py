import json
import uuid
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.agents.process_mapper import ProcessMapperError, map_process
from app.main import app
from app.models.schemas import Process
from app.routers import analyses as analyses_router
from app.services.llm import LLMClient, LLMUnavailableError, ProviderError

VALID = {
    "title": "Expense approval",
    "steps": [
        {"id": "S1", "name": "Submit expense", "type": "start", "role": "Employee"},
        {"id": "S2", "name": "Over limit?", "type": "decision", "role": "Manager"},
        {"id": "S3", "name": "Pay", "type": "end", "duration": "2 days"},
    ],
    "decisions": [{"step_id": "S2", "question": "Over limit?", "outcomes": ["Yes", "No"]}],
    "connections": [
        {"source": "S1", "target": "S2"},
        {"source": "S2", "target": "S3", "label": "No"},
    ],
    "start_step_id": "S1",
    "end_step_ids": ["S3"],
    "assumptions": ["Limit amount not stated"],
    "missing_information": [],
}


class FakeProvider:
    def __init__(self, name, replies):
        self.name = name
        self.replies = list(replies)
        self.calls = 0

    def complete_json(self, system, user):
        self.calls += 1
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def _llm(*replies):
    return LLMClient([FakeProvider("fake", replies)])


# ---- schema ----
def test_process_valid():
    p = Process.model_validate(VALID)
    assert p.steps[1].type == "decision" and p.steps[0].duration is None


def test_process_rejects_unknown_reference():
    bad = {**VALID, "connections": [{"source": "S1", "target": "S9"}]}
    with pytest.raises(ValidationError):
        Process.model_validate(bad)


def test_process_rejects_duplicate_ids():
    bad = {**VALID, "steps": VALID["steps"] + [{"id": "S1", "name": "dup"}]}
    with pytest.raises(ValidationError):
        Process.model_validate(bad)


# ---- agent ----
def test_map_process_accepts_fenced_json():
    p = map_process("sop", _llm("```json\n" + json.dumps(VALID) + "\n```"))
    assert p.title == "Expense approval"


def test_map_process_retries_once_then_succeeds():
    prov = FakeProvider("fake", ["not json", json.dumps(VALID)])
    assert map_process("sop", LLMClient([prov])).start_step_id == "S1"
    assert prov.calls == 2


def test_map_process_fails_after_second_invalid():
    prov = FakeProvider("fake", ["nope", json.dumps({"title": "x"})])
    with pytest.raises(ProcessMapperError):
        map_process("sop", LLMClient([prov]))
    assert prov.calls == 2


def test_map_process_notes_truncation():
    p = map_process("x" * 50, _llm(json.dumps(VALID)), max_chars=10)
    assert any("only the beginning" in a for a in p.assumptions)


# ---- provider fallback ----
def test_fallback_used_when_primary_rate_limited():
    primary = FakeProvider("groq", [ProviderError("groq", "rate_limit", "limit")])
    fallback = FakeProvider("gemini", ["ok"])
    assert LLMClient([primary, fallback]).complete_json("s", "u") == "ok"


def test_all_providers_fail():
    primary = FakeProvider("groq", [ProviderError("groq", "timeout", "t")])
    with pytest.raises(LLMUnavailableError) as e:
        LLMClient([primary], [ProviderError("gemini", "not_configured", "no key")]).complete_json("s", "u")
    assert "groq" in str(e.value) and "gemini" in str(e.value)


# ---- API ----
class FakeQuery:
    def __init__(self, db, table):
        self.db, self.table_name = db, table
        self.op, self.filters, self.payload = "select", {}, None

    # builder methods
    def select(self, *_): return self
    def eq(self, k, v): self.filters[k] = v; return self
    def order(self, *_, **__): return self
    def limit(self, *_): return self
    @property
    def not_(self): return self
    def is_(self, *_): return self
    def insert(self, row): self.op, self.payload = "insert", row; return self
    def update(self, row): self.op, self.payload = "update", row; return self

    def execute(self):
        rows = self.db.setdefault(self.table_name, [])
        match = [r for r in rows if all(str(r.get(k)) == v for k, v in self.filters.items())]
        if self.op == "insert":
            row = {"id": str(uuid.uuid4()), "created_at": datetime.now(timezone.utc).isoformat(), **self.payload}
            rows.append(row)
            return type("R", (), {"data": [row]})
        if self.op == "update":
            for r in match:
                r.update(self.payload)
            return type("R", (), {"data": match})
        return type("R", (), {"data": list(reversed(match))})


class FakeClient:
    def __init__(self, db): self.db = db
    def table(self, name): return FakeQuery(self.db, name)


@pytest.fixture
def api(monkeypatch):
    doc_id = str(uuid.uuid4())
    db = {"documents": [{"id": doc_id, "extracted_text": "Employee submits expense...", "status": "extracted"}]}
    monkeypatch.setattr(analyses_router, "get_client", lambda: FakeClient(db))
    return TestClient(app), db, doc_id, monkeypatch


def test_analyze_saves_and_retrieves(api):
    client, db, doc_id, mp = api
    mp.setattr(analyses_router, "get_llm_client", lambda: _llm(json.dumps(VALID)))
    r = client.post(f"/api/documents/{doc_id}/analyze")
    assert r.status_code == 201 and r.json()["process"]["title"] == "Expense approval"
    assert db["documents"][0]["status"] == "analyzed"
    got = client.get(f"/api/documents/{doc_id}/analysis")
    assert got.status_code == 200 and got.json()["id"] == r.json()["id"]
    assert client.get(f"/api/analyses/{r.json()['id']}").status_code == 200


def test_analyze_unknown_document(api):
    client, *_ = api
    assert client.post(f"/api/documents/{uuid.uuid4()}/analyze").status_code == 404


def test_analyze_invalid_ai_output_is_502_and_not_saved(api):
    client, db, doc_id, mp = api
    mp.setattr(analyses_router, "get_llm_client", lambda: _llm("bad", "worse"))
    assert client.post(f"/api/documents/{doc_id}/analyze").status_code == 502
    assert db.get("analyses", []) == []


def test_analyze_providers_down_is_503(api):
    client, db, doc_id, mp = api
    down = LLMClient([FakeProvider("groq", [ProviderError("groq", "unavailable", "x")])])
    mp.setattr(analyses_router, "get_llm_client", lambda: down)
    assert client.post(f"/api/documents/{doc_id}/analyze").status_code == 503


def test_no_analysis_is_404(api):
    client, _, doc_id, _ = api
    assert client.get(f"/api/documents/{doc_id}/analysis").status_code == 404


# ---- tolerance for common LLM omissions ----
def test_process_tolerates_null_lists_and_missing_start_end():
    loose = {
        "title": "T",
        "steps": [
            {"id": "S1", "name": "a", "type": "start", "inputs": None, "outputs": None},
            {"id": "S2", "name": "b", "type": "end", "outputs": None},
        ],
        "decisions": None,
        "connections": [{"source": "S1", "target": "S2"}],
    }
    p = Process.model_validate(loose)
    assert p.start_step_id == "S1" and p.end_step_ids == ["S2"]
    assert p.steps[0].outputs == [] and p.decisions == []


def test_process_still_rejects_when_start_cannot_be_inferred():
    with pytest.raises(ValidationError):
        Process.model_validate({"title": "T", "steps": [{"id": "S1", "name": "a", "type": "process"}], "end_step_ids": ["S1"]})


def test_retry_prompt_does_not_resend_full_sop():
    seen = []

    class Spy(FakeProvider):
        def complete_json(self, system, user):
            seen.append(user)
            return super().complete_json(system, user)

    bad = json.dumps({"title": "x", "steps": []})
    spy = Spy("fake", [bad, json.dumps(VALID)])
    map_process("SOPTEXT " * 2000, LLMClient([spy]))
    assert len(seen[1]) < len(seen[0]) / 2 and "Previous answer" in seen[1]


def test_groq_retries_once_on_json_validate_failed(monkeypatch):
    """Groq answers malformed model output with HTTP 400 json_validate_failed; one retry should recover."""
    import sys
    import types

    from app.config import Settings
    from app.services.llm import GroqProvider

    calls = []

    class FakeStatusError(Exception):
        def __init__(self):
            super().__init__("Error code: 400 - json_validate_failed")
            self.status_code = 400

    class Fake(types.ModuleType):
        RateLimitError = type("RateLimitError", (Exception,), {})
        APITimeoutError = type("APITimeoutError", (Exception,), {})
        APIConnectionError = type("APIConnectionError", (Exception,), {})
        APIStatusError = FakeStatusError

        class Groq:
            def __init__(self, **kw):
                self.chat = types.SimpleNamespace(completions=types.SimpleNamespace(create=self.create))

            def create(self, **kw):
                calls.append(kw)
                if len(calls) == 1:
                    raise FakeStatusError()
                msg = types.SimpleNamespace(content='{"ok": true}')
                return types.SimpleNamespace(choices=[types.SimpleNamespace(message=msg)])

    monkeypatch.setitem(sys.modules, "groq", Fake("groq"))
    s = Settings(_env_file=None, groq_api_key="k", groq_model="openai/gpt-oss-120b")
    assert GroqProvider(s).complete_json("s", "u") == '{"ok": true}'
    assert len(calls) == 2
    assert calls[0]["reasoning_effort"] == "low"
