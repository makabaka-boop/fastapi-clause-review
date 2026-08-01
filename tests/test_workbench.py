from datetime import date, timedelta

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
    """1 个文档 + 3 个条款（第 3 条后续可废弃）。"""
    doc = client.post("/documents", json={
        "title": "采购框架合同", "source_department": "采购部", "version": "v3.0",
    }).json()
    clauses = client.post(f"/documents/{doc['id']}/clauses", json={
        "clauses": [
            {"sequence": 1, "content": "付款应在验收后合理期限内完成。", "clause_type": "payment"},
            {"sequence": 2, "content": "违约方承担相应责任。", "clause_type": "liability", "importance": "high"},
            {"sequence": 3, "content": "旧版保密条款。", "clause_type": "confidentiality"},
        ]
    }).json()
    return doc, clauses


def _add_comment(client, clause_id, risk_level, reviewer="审阅人A"):
    return client.post(f"/clauses/{clause_id}/comments", json={
        "reviewer": reviewer, "content": f"{risk_level} 风险意见", "risk_level": risk_level,
    }).json()


def test_plan_upsert_and_get(client, seeded):
    doc, _ = seeded
    resp = client.put(f"/documents/{doc['id']}/plan", json={
        "owner": "法务负责人", "target_date": "2026-09-01", "note": "三季度完成初审",
    })
    assert resp.status_code == 200
    assert resp.json()["owner"] == "法务负责人"
    assert resp.json()["target_date"] == "2026-09-01"

    got = client.get(f"/documents/{doc['id']}/plan")
    assert got.json()["note"] == "三季度完成初审"

    updated = client.put(f"/documents/{doc['id']}/plan", json={
        "owner": "法务负责人B", "target_date": "2026-10-01", "note": "延期",
    })
    assert updated.json()["id"] == resp.json()["id"]  # upsert 不新增记录
    assert updated.json()["owner"] == "法务负责人B"

    missing = client.get("/documents/999/plan")
    assert missing.status_code == 404


def test_plan_not_created_yet(client, seeded):
    doc, _ = seeded
    assert client.get(f"/documents/{doc['id']}/plan").status_code == 404


def test_assignment_upsert_and_validation(client, seeded):
    _, clauses = seeded
    cid = clauses[0]["id"]
    resp = client.put(f"/clauses/{cid}/assignment", json={
        "assignee": "张三", "priority": "high", "due_date": "2026-08-15", "note": "优先处理",
    })
    assert resp.status_code == 200
    assert resp.json()["priority"] == "high"

    bad = client.put(f"/clauses/{cid}/assignment", json={
        "assignee": "张三", "priority": "p0",
    })
    assert bad.status_code == 422

    # 废弃条款不可分配
    client.patch(f"/clauses/{clauses[2]['id']}/deprecate")
    dep = client.put(f"/clauses/{clauses[2]['id']}/assignment", json={"assignee": "李四"})
    assert dep.status_code == 422

    missing = client.put("/clauses/999/assignment", json={"assignee": "李四"})
    assert missing.status_code == 404


def test_conclusions(client, seeded):
    doc, _ = seeded
    c1 = client.post(f"/documents/{doc['id']}/conclusions", json={
        "stage": "初审", "author": "王五", "content": "付款条款风险集中，需业务确认。",
    })
    assert c1.status_code == 201
    client.post(f"/documents/{doc['id']}/conclusions", json={
        "stage": "复审", "author": "王五", "content": "付款条款已修订，责任条款待定。",
    })
    lst = client.get(f"/documents/{doc['id']}/conclusions").json()
    assert [c["stage"] for c in lst] == ["初审", "复审"]
    assert all("T" in c["created_at"] for c in lst)
    assert client.post("/documents/999/conclusions", json={
        "stage": "x", "author": "y", "content": "z",
    }).status_code == 404


def test_dashboard_aggregation(client, seeded):
    doc, clauses = seeded
    c1, c2, c3 = (c["id"] for c in clauses)
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    tomorrow = (date.today() + timedelta(days=1)).isoformat()

    client.put(f"/documents/{doc['id']}/plan", json={"owner": "法务负责人", "target_date": "2026-09-01"})
    client.put(f"/clauses/{c1}/assignment", json={
        "assignee": "张三", "priority": "urgent", "due_date": yesterday,
    })
    client.put(f"/clauses/{c2}/assignment", json={
        "assignee": "李四", "priority": "high", "due_date": tomorrow,
    })

    _add_comment(client, c1, "critical")                # open，逾期，高危
    _add_comment(client, c1, "low")                     # 同条款最新意见
    m3 = _add_comment(client, c2, "high", reviewer="审阅人B")
    client.patch(f"/comments/{m3['id']}/status", json={
        "handler": "李四", "action": "accept", "note": "确认",
    })
    client.post(f"/clauses/{c1}/tags", json={"tag": "missing_deadline"})
    client.post(f"/clauses/{c1}/tags", json={"tag": "ambiguous_scope"})
    client.post(f"/clauses/{c2}/tags", json={"tag": "ambiguous_scope"})

    # 废弃条款及其意见不进看板统计口径（总量/废弃数仍统计）
    _add_comment(client, c3, "high")
    client.post(f"/clauses/{c3}/tags", json={"tag": "missing_deadline"})
    client.patch(f"/clauses/{c3}/deprecate")

    board = client.get(f"/documents/{doc['id']}/dashboard")
    assert board.status_code == 200
    data = board.json()

    assert data["document_id"] == doc["id"]
    assert data["plan"]["owner"] == "法务负责人"
    assert data["total_clauses"] == 3
    assert data["deprecated_clauses"] == 1
    assert data["comments_by_risk_level"] == {"critical": 1, "low": 1, "high": 2}
    assert data["comments_by_status"] == {"open": 3, "accepted": 1}

    pending = {p["assignee"]: p["pending_clauses"] for p in data["pending_by_assignee"]}
    assert pending == {"张三": 1}  # 张三名下 2 条 open 意见属于同一条款，按条款只计 1；李四名下意见已 accepted

    top = [(t["tag"], t["count"]) for t in data["top_tags"]]
    assert top[0] == ("ambiguous_scope", 2)  # 废弃条款的 missing_deadline 不计
    assert ("missing_deadline", 1) in top

    overdue = data["overdue_clauses"]
    assert len(overdue) == 1  # 条款 c1 有多条逾期 open 意见，只出现一次
    item = overdue[0]
    assert item["clause_id"] == c1
    assert item["assignee"] == "张三"
    assert item["due_date"] == yesterday
    assert item["open_comments"] == 2
    assert item["highest_risk_level"] == "critical"  # 取该条款 open 意见的最高风险等级

    high_risk = data["high_risk_clauses"]
    assert [h["clause_id"] for h in high_risk] == [c1, c2]  # 废弃的 c3 排除
    hr1 = high_risk[0]
    assert hr1["assignee"] == "张三" and hr1["priority"] == "urgent"
    assert hr1["latest_comment"]["risk_level"] == "low"  # 最新意见为该条款最后一条
    hr2 = high_risk[1]
    assert hr2["latest_comment"]["status"] == "accepted"
    assert [t["action"] for t in hr2["handling_trail"]] == ["accept"]
    assert hr2["handling_trail"][0]["handler"] == "李四"

    assert client.get("/documents/999/dashboard").status_code == 404


def test_dashboard_empty_document(client, seeded):
    doc, _ = seeded
    data = client.get(f"/documents/{doc['id']}/dashboard").json()
    assert data["total_clauses"] == 3
    assert data["plan"] is None
    assert data["comments_by_risk_level"] == {}
    assert data["pending_by_assignee"] == []
    assert data["top_tags"] == []
    assert data["overdue_clauses"] == []
    assert data["high_risk_clauses"] == []
