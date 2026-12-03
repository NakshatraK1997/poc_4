import uuid

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.routers import documents as documents_router


class FakeStorage:
    def __init__(self, removed, fail=False):
        self.removed, self.fail = removed, fail

    def from_(self, bucket):
        return self

    def remove(self, paths):
        if self.fail:
            raise RuntimeError("storage down")
        self.removed.extend(paths)


class FakeQuery:
    def __init__(self, db):
        self.db, self.op, self.filters = db, "select", {}

    def select(self, *_): return self
    def eq(self, k, v): self.filters[k] = v; return self
    def delete(self): self.op = "delete"; return self

    def execute(self):
        match = [r for r in self.db["documents"] if all(str(r[k]) == v for k, v in self.filters.items())]
        if self.op == "delete":
            self.db["documents"] = [r for r in self.db["documents"] if r not in match]
        return type("R", (), {"data": match})


class FakeClient:
    def __init__(self, db, removed, fail_storage=False):
        self.db, self.storage = db, FakeStorage(removed, fail_storage)

    def table(self, name):
        assert name == "documents"
        return FakeQuery(self.db)


def _setup(monkeypatch, fail_storage=False):
    doc_id = str(uuid.uuid4())
    db = {"documents": [{"id": doc_id, "storage_path": f"{doc_id}/sop.txt"}]}
    removed: list[str] = []
    monkeypatch.setattr(documents_router, "get_client", lambda: FakeClient(db, removed, fail_storage))
    return TestClient(app), db, removed, doc_id


def test_delete_removes_row_and_stored_file(monkeypatch):
    client, db, removed, doc_id = _setup(monkeypatch)
    r = client.delete(f"/api/documents/{doc_id}")
    assert r.status_code == 204
    assert db["documents"] == []
    assert removed == [f"{doc_id}/sop.txt"]


def test_delete_unknown_document_is_404(monkeypatch):
    client, db, removed, _ = _setup(monkeypatch)
    assert client.delete(f"/api/documents/{uuid.uuid4()}").status_code == 404
    assert len(db["documents"]) == 1 and removed == []


def test_delete_succeeds_even_if_storage_removal_fails(monkeypatch, caplog):
    client, db, _, doc_id = _setup(monkeypatch, fail_storage=True)
    assert client.delete(f"/api/documents/{doc_id}").status_code == 204
    assert db["documents"] == []
    assert "could not remove stored file" in caplog.text
