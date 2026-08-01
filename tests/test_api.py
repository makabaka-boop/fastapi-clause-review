import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base, get_db
from app.main import app


@pytest.fixture()
def client(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path}/test.db", connect_args={"check_same_thread": False})
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)

    def override_get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture()
def seeded(client):
    doc = client.post("/documents", json={
        "title": "供应商合同模板", "source_department": "采购部", "version": "v1.0",
    }).json()
    clauses = client.post(f"/documents/{doc['id']}/clauses", json={
        "clauses": [
            {"sequence": 1, "content": "付款应在验收后合理期限内完成。", "clause_type": "payment"},
            {"sequence": 2, "content": "违约方承担相应责任。", "clause_type": "liability", "importance": "high"},
        ]
    }).json()
    return doc, clauses


def test_health(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok", "database": "connected"}


def test_create_document_and_iso_time(client):
    resp = client.post("/documents", json={
        "title": "劳动合同制度", "source_department": "人力资源部", "version": "v2.1",
    })
    assert resp.status_code == 201
    body = resp.json()
    assert body["status"] == "draft"
    assert "T" in body["created_at"]  # ISO 8601


def test_update_document_status(client, seeded):
    doc, _ = seeded
    resp = client.patch(f"/documents/{doc['id']}/status", json={"status": "in_review"})
    assert resp.status_code == 200
    assert resp.json()["status"] == "in_review"
    bad = client.patch(f"/documents/{doc['id']}/status", json={"status": "invalid"})
    assert bad.status_code == 422


def test_batch_clauses_and_duplicate_sequence(client, seeded):
    doc, clauses = seeded
    assert len(clauses) == 2
    dup = client.post(f"/documents/{doc['id']}/clauses", json={
        "clauses": [{"sequence": 1, "content": "重复序号", "clause_type": "other"}]
    })
    assert dup.status_code == 409
    missing_doc = client.post("/documents/999/clauses", json={
        "clauses": [{"sequence": 1, "content": "x", "clause_type": "other"}]
    })
    assert missing_doc.status_code == 404


def test_deprecate_clause_and_comment_blocked(client, seeded):
    _, clauses = seeded
    cid = clauses[0]["id"]
    resp = client.patch(f"/clauses/{cid}/deprecate")
    assert resp.status_code == 200
    assert resp.json()["is_deprecated"] is True
    again = client.patch(f"/clauses/{cid}/deprecate")
    assert again.status_code == 422
    comment = client.post(f"/clauses/{cid}/comments", json={
        "reviewer": "张三", "content": "废弃条款", "risk_level": "low",
    })
    assert comment.status_code == 422


def test_comment_lifecycle_and_history(client, seeded):
    _, clauses = seeded
    cid = clauses[1]["id"]
    comment = client.post(f"/clauses/{cid}/comments", json={
        "reviewer": "李四", "content": "责任范围不清晰，建议明确赔偿上限。",
        "risk_level": "high",
    })
    assert comment.status_code == 201
    comment_id = comment.json()["id"]
    assert comment.json()["status"] == "open"

    bad = client.post(f"/clauses/{cid}/comments", json={
        "reviewer": "李四", "content": "非法等级", "risk_level": "fatal",
    })
    assert bad.status_code == 422

    accepted = client.patch(f"/comments/{comment_id}/status", json={
        "handler": "王五", "action": "accept", "note": "确认风险",
    })
    assert accepted.status_code == 200
    assert accepted.json()["status"] == "accepted"

    invalid = client.patch(f"/comments/{comment_id}/status", json={
        "handler": "王五", "action": "reject", "note": "accepted 不能直接 reject",
    })
    assert invalid.status_code == 422

    resolved = client.patch(f"/comments/{comment_id}/status", json={
        "handler": "王五", "action": "resolve", "note": "已修订条款",
    })
    assert resolved.json()["status"] == "resolved"

    history = client.get(f"/comments/{comment_id}/history")
    assert [r["action"] for r in history.json()] == ["accept", "resolve"]
    assert all("T" in r["created_at"] for r in history.json())


def test_reopen_transition(client, seeded):
    _, clauses = seeded
    comment = client.post(f"/clauses/{clauses[0]['id']}/comments", json={
        "reviewer": "赵六", "content": "付款期限模糊", "risk_level": "medium",
    }).json()
    client.patch(f"/comments/{comment['id']}/status", json={
        "handler": "赵六", "action": "reject", "note": "暂不处理",
    })
    reopened = client.patch(f"/comments/{comment['id']}/status", json={
        "handler": "赵六", "action": "reopen", "note": "复议",
    })
    assert reopened.json()["status"] == "open"


def test_clauses_with_latest_comment_and_tags(client, seeded):
    doc, clauses = seeded
    cid = clauses[0]["id"]
    client.post(f"/clauses/{cid}/comments", json={
        "reviewer": "A", "content": "第一条意见", "risk_level": "low",
    })
    latest = client.post(f"/clauses/{cid}/comments", json={
        "reviewer": "B", "content": "最新意见", "risk_level": "critical",
    }).json()
    client.post(f"/clauses/{cid}/tags", json={"tag": "ambiguous_scope"})
    client.post(f"/clauses/{cid}/tags", json={"tag": "missing_deadline"})

    resp = client.get(f"/documents/{doc['id']}/clauses")
    assert resp.status_code == 200
    items = resp.json()
    first = next(c for c in items if c["id"] == cid)
    assert first["latest_comment"]["id"] == latest["id"]
    assert set(first["tags"]) == {"ambiguous_scope", "missing_deadline"}
    second = next(c for c in items if c["id"] == clauses[1]["id"])
    assert second["latest_comment"] is None

    dup_tag = client.post(f"/clauses/{cid}/tags", json={"tag": "ambiguous_scope"})
    assert dup_tag.status_code == 409


def test_open_comments_by_risk_level(client, seeded):
    _, clauses = seeded
    c1 = client.post(f"/clauses/{clauses[0]['id']}/comments", json={
        "reviewer": "A", "content": "高危问题", "risk_level": "high",
    }).json()
    client.post(f"/clauses/{clauses[1]['id']}/comments", json={
        "reviewer": "B", "content": "低危问题", "risk_level": "low",
    })
    client.patch(f"/comments/{c1['id']}/status", json={
        "handler": "C", "action": "resolve", "note": "已处理",
    })
    resp = client.get("/comments/open", params={"risk_level": "high"})
    assert resp.status_code == 200
    assert resp.json() == []
    resp = client.get("/comments/open", params={"risk_level": "low"})
    assert len(resp.json()) == 1
    bad = client.get("/comments/open", params={"risk_level": "urgent"})
    assert bad.status_code == 422


def test_tag_distribution(client, seeded):
    _, clauses = seeded
    c1, c2 = clauses[0]["id"], clauses[1]["id"]
    for cid in (c1, c2):
        client.post(f"/clauses/{cid}/tags", json={"tag": "unclear_liability"})
    client.post(f"/clauses/{c1}/comments", json={
        "reviewer": "A", "content": "x", "risk_level": "high",
    })
    client.post(f"/clauses/{c1}/comments", json={
        "reviewer": "B", "content": "y", "risk_level": "low",
    })
    client.post(f"/clauses/{c2}/comments", json={
        "reviewer": "C", "content": "z", "risk_level": "high",
    })
    resp = client.get("/tags/distribution")
    assert resp.status_code == 200
    dist = {d["tag"]: d for d in resp.json()}
    assert dist["unclear_liability"]["total"] == 3
    assert dist["unclear_liability"]["by_risk_level"] == {"high": 2, "low": 1}
