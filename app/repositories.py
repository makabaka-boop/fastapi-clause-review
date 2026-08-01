from __future__ import annotations

from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import models


class DocumentRepository:
    def __init__(self, db: Session):
        self.db = db

    def create(self, title: str, source_department: str, version: str) -> models.Document:
        doc = models.Document(title=title, source_department=source_department, version=version)
        self.db.add(doc)
        self.db.flush()
        return doc

    def get(self, document_id: int) -> models.Document | None:
        return self.db.get(models.Document, document_id)


class ClauseRepository:
    def __init__(self, db: Session):
        self.db = db

    def get(self, clause_id: int) -> models.Clause | None:
        return self.db.get(models.Clause, clause_id)

    def create_many(self, document_id: int, items: list[dict]) -> list[models.Clause]:
        clauses = [models.Clause(document_id=document_id, **item) for item in items]
        self.db.add_all(clauses)
        self.db.flush()
        return clauses

    def sequence_exists(self, document_id: int, sequence: int) -> bool:
        stmt = select(models.Clause.id).where(
            models.Clause.document_id == document_id, models.Clause.sequence == sequence
        )
        return self.db.execute(stmt).first() is not None

    def list_by_document(self, document_id: int) -> list[models.Clause]:
        stmt = (
            select(models.Clause)
            .where(models.Clause.document_id == document_id)
            .order_by(models.Clause.sequence)
        )
        return list(self.db.execute(stmt).scalars())


class CommentRepository:
    def __init__(self, db: Session):
        self.db = db

    def get(self, comment_id: int) -> models.ReviewComment | None:
        return self.db.get(models.ReviewComment, comment_id)

    def create(self, clause_id: int, reviewer: str, content: str, risk_level: str) -> models.ReviewComment:
        comment = models.ReviewComment(
            clause_id=clause_id, reviewer=reviewer, content=content, risk_level=risk_level
        )
        self.db.add(comment)
        self.db.flush()
        return comment

    def latest_for_clause(self, clause_id: int) -> models.ReviewComment | None:
        stmt = (
            select(models.ReviewComment)
            .where(models.ReviewComment.clause_id == clause_id)
            .order_by(models.ReviewComment.id.desc())
            .limit(1)
        )
        return self.db.execute(stmt).scalar_one_or_none()

    def list_open_by_risk_level(self, risk_level: str) -> list[models.ReviewComment]:
        stmt = (
            select(models.ReviewComment)
            .where(models.ReviewComment.risk_level == risk_level, models.ReviewComment.status == "open")
            .order_by(models.ReviewComment.id)
        )
        return list(self.db.execute(stmt).scalars())


class RiskTagRepository:
    def __init__(self, db: Session):
        self.db = db

    def create(self, clause_id: int, tag: str) -> models.RiskTag:
        risk_tag = models.RiskTag(clause_id=clause_id, tag=tag)
        self.db.add(risk_tag)
        self.db.flush()
        return risk_tag

    def exists(self, clause_id: int, tag: str) -> bool:
        stmt = select(models.RiskTag.id).where(
            models.RiskTag.clause_id == clause_id, models.RiskTag.tag == tag
        )
        return self.db.execute(stmt).first() is not None

    def tags_for_clause(self, clause_id: int) -> list[str]:
        stmt = select(models.RiskTag.tag).where(models.RiskTag.clause_id == clause_id)
        return list(self.db.execute(stmt).scalars())

    def distribution(self) -> list[tuple[str, str, int]]:
        """返回 (tag, risk_level, count)，统计各标签下意见的风险等级分布。"""
        stmt = (
            select(models.RiskTag.tag, models.ReviewComment.risk_level, func.count())
            .join(models.ReviewComment, models.ReviewComment.clause_id == models.RiskTag.clause_id)
            .group_by(models.RiskTag.tag, models.ReviewComment.risk_level)
        )
        return list(self.db.execute(stmt).all())


class HandlingRecordRepository:
    def __init__(self, db: Session):
        self.db = db

    def create(self, comment_id: int, handler: str, action: str, note: str) -> models.HandlingRecord:
        record = models.HandlingRecord(comment_id=comment_id, handler=handler, action=action, note=note)
        self.db.add(record)
        self.db.flush()
        return record

    def list_for_comment(self, comment_id: int) -> list[models.HandlingRecord]:
        stmt = (
            select(models.HandlingRecord)
            .where(models.HandlingRecord.comment_id == comment_id)
            .order_by(models.HandlingRecord.id)
        )
        return list(self.db.execute(stmt).scalars())


class WorkbenchRepository:
    def __init__(self, db: Session):
        self.db = db

    # ----- 审阅计划 -----

    def get_plan(self, document_id: int) -> models.ReviewPlan | None:
        stmt = select(models.ReviewPlan).where(models.ReviewPlan.document_id == document_id)
        return self.db.execute(stmt).scalar_one_or_none()

    def upsert_plan(self, document_id: int, owner: str, target_date, note: str) -> models.ReviewPlan:
        plan = self.get_plan(document_id)
        if plan is None:
            plan = models.ReviewPlan(document_id=document_id, owner=owner, target_date=target_date, note=note)
            self.db.add(plan)
        else:
            plan.owner = owner
            plan.target_date = target_date
            plan.note = note
        self.db.flush()
        return plan

    # ----- 条款分配 -----

    def get_assignment(self, clause_id: int) -> models.ClauseAssignment | None:
        stmt = select(models.ClauseAssignment).where(models.ClauseAssignment.clause_id == clause_id)
        return self.db.execute(stmt).scalar_one_or_none()

    def upsert_assignment(self, clause_id: int, assignee: str, priority: str, due_date, note: str) -> models.ClauseAssignment:
        assignment = self.get_assignment(clause_id)
        if assignment is None:
            assignment = models.ClauseAssignment(
                clause_id=clause_id, assignee=assignee, priority=priority, due_date=due_date, note=note
            )
            self.db.add(assignment)
        else:
            assignment.assignee = assignee
            assignment.priority = priority
            assignment.due_date = due_date
            assignment.note = note
        self.db.flush()
        return assignment

    def assignments_for_document(self, document_id: int) -> list[models.ClauseAssignment]:
        stmt = (
            select(models.ClauseAssignment)
            .join(models.Clause, models.Clause.id == models.ClauseAssignment.clause_id)
            .where(models.Clause.document_id == document_id)
        )
        return list(self.db.execute(stmt).scalars())

    # ----- 阶段结论 -----

    def create_conclusion(self, document_id: int, stage: str, author: str, content: str) -> models.StageConclusion:
        conclusion = models.StageConclusion(document_id=document_id, stage=stage, author=author, content=content)
        self.db.add(conclusion)
        self.db.flush()
        return conclusion

    def list_conclusions(self, document_id: int) -> list[models.StageConclusion]:
        stmt = (
            select(models.StageConclusion)
            .where(models.StageConclusion.document_id == document_id)
            .order_by(models.StageConclusion.id)
        )
        return list(self.db.execute(stmt).scalars())

    # ----- 看板聚合 -----

    def clause_counts(self, document_id: int) -> tuple[int, int]:
        stmt = select(
            func.count(models.Clause.id),
            func.coalesce(func.sum(models.Clause.is_deprecated), 0),
        ).where(models.Clause.document_id == document_id)
        total, deprecated = self.db.execute(stmt).one()
        return total, int(deprecated)

    def comment_distribution(self, document_id: int, column) -> list[tuple[str, int]]:
        stmt = (
            select(column, func.count())
            .join(models.Clause, models.Clause.id == models.ReviewComment.clause_id)
            .where(models.Clause.document_id == document_id)
            .group_by(column)
        )
        return list(self.db.execute(stmt).all())

    def pending_by_assignee(self, document_id: int) -> list[tuple[str, int]]:
        """各负责人名下存在 open 意见的未废弃条款数量（按条款去重）。"""
        stmt = (
            select(
                models.ClauseAssignment.assignee,
                func.count(func.distinct(models.ReviewComment.clause_id)),
            )
            .join(models.Clause, models.Clause.id == models.ClauseAssignment.clause_id)
            .join(
                models.ReviewComment,
                (models.ReviewComment.clause_id == models.Clause.id)
                & (models.ReviewComment.status == "open"),
            )
            .where(models.Clause.document_id == document_id, models.Clause.is_deprecated.is_(False))
            .group_by(models.ClauseAssignment.assignee)
        )
        return list(self.db.execute(stmt).all())

    def top_tags(self, document_id: int, limit: int = 5) -> list[tuple[str, int]]:
        stmt = (
            select(models.RiskTag.tag, func.count())
            .join(models.Clause, models.Clause.id == models.RiskTag.clause_id)
            .where(models.Clause.document_id == document_id, models.Clause.is_deprecated.is_(False))
            .group_by(models.RiskTag.tag)
            .order_by(func.count().desc(), models.RiskTag.tag)
            .limit(limit)
        )
        return list(self.db.execute(stmt).all())

    def overdue_open_comments(self, document_id: int, today: date) -> list[tuple]:
        """已分配且 due_date 已过期的未废弃条款上的 open 意见。"""
        stmt = (
            select(models.ReviewComment, models.Clause.sequence, models.ClauseAssignment)
            .join(models.Clause, models.Clause.id == models.ReviewComment.clause_id)
            .join(models.ClauseAssignment, models.ClauseAssignment.clause_id == models.Clause.id)
            .where(
                models.Clause.document_id == document_id,
                models.Clause.is_deprecated.is_(False),
                models.ReviewComment.status == "open",
                models.ClauseAssignment.due_date.is_not(None),
                models.ClauseAssignment.due_date < today,
            )
            .order_by(models.ClauseAssignment.due_date)
        )
        return list(self.db.execute(stmt).all())

    def high_risk_clauses(self, document_id: int) -> list[models.Clause]:
        """文档内存在 high/critical 意见的未废弃条款。"""
        risk_comment = (
            select(models.ReviewComment.clause_id)
            .where(models.ReviewComment.risk_level.in_(["high", "critical"]))
            .distinct()
            .subquery()
        )
        stmt = (
            select(models.Clause)
            .where(
                models.Clause.document_id == document_id,
                models.Clause.is_deprecated.is_(False),
                models.Clause.id.in_(select(risk_comment)),
            )
            .order_by(models.Clause.sequence)
        )
        return list(self.db.execute(stmt).scalars())
