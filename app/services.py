from __future__ import annotations

from datetime import date

from sqlalchemy.orm import Session

from app import models, schemas
from app.exceptions import ConflictError, InvalidStateError, NotFoundError
from app.repositories import (
    ClauseRepository,
    CommentRepository,
    DocumentRepository,
    HandlingRecordRepository,
    RiskTagRepository,
    WorkbenchRepository,
)

# 意见处理状态流转规则：open 可接受/拒绝/解决；accepted、rejected 可解决；任何非 open 状态可重新打开
_STATUS_TRANSITIONS: dict[str, set[str]] = {
    "open": {"accepted", "rejected", "resolved"},
    "accepted": {"resolved", "open"},
    "rejected": {"resolved", "open"},
    "resolved": {"open"},
}

_RISK_RANK = {"low": 0, "medium": 1, "high": 2, "critical": 3}

_ACTION_TO_STATUS = {
    schemas.HandlingAction.accept: "accepted",
    schemas.HandlingAction.reject: "rejected",
    schemas.HandlingAction.resolve: "resolved",
    schemas.HandlingAction.reopen: "open",
}


class DocumentService:
    def __init__(self, db: Session):
        self.db = db
        self.docs = DocumentRepository(db)
        self.clauses = ClauseRepository(db)

    def create_document(self, data: schemas.DocumentCreate) -> models.Document:
        doc = self.docs.create(data.title, data.source_department, data.version)
        self.db.commit()
        return doc

    def update_status(self, document_id: int, status: str) -> models.Document:
        doc = self._get_or_404(document_id)
        doc.status = status
        self.db.commit()
        return doc

    def get_document(self, document_id: int) -> models.Document:
        return self._get_or_404(document_id)

    def add_clauses(self, document_id: int, data: schemas.ClauseBatchCreate) -> list[models.Clause]:
        self._get_or_404(document_id)
        seen: set[int] = set()
        for item in data.clauses:
            if item.sequence in seen:
                raise ConflictError(f"请求体内序号 {item.sequence} 重复")
            seen.add(item.sequence)
            if self.clauses.sequence_exists(document_id, item.sequence):
                raise ConflictError(f"文档内序号 {item.sequence} 已存在")
        items = [item.model_dump() for item in data.clauses]
        for item in items:
            item["importance"] = item["importance"].value
        clauses = self.clauses.create_many(document_id, items)
        self.db.commit()
        return clauses

    def list_clauses_with_latest_comment(self, document_id: int) -> list[schemas.ClauseWithLatestComment]:
        self._get_or_404(document_id)
        comments = CommentRepository(self.db)
        tags = RiskTagRepository(self.db)
        result = []
        for clause in self.clauses.list_by_document(document_id):
            latest = comments.latest_for_clause(clause.id)
            result.append(
                schemas.ClauseWithLatestComment(
                    id=clause.id,
                    document_id=clause.document_id,
                    sequence=clause.sequence,
                    content=clause.content,
                    clause_type=clause.clause_type,
                    importance=clause.importance,
                    is_deprecated=clause.is_deprecated,
                    latest_comment=schemas.ReviewCommentOut.model_validate(latest) if latest else None,
                    tags=tags.tags_for_clause(clause.id),
                )
            )
        return result

    def _get_or_404(self, document_id: int) -> models.Document:
        doc = self.docs.get(document_id)
        if doc is None:
            raise NotFoundError(f"文档 {document_id} 不存在")
        return doc


class ClauseService:
    def __init__(self, db: Session):
        self.db = db
        self.clauses = ClauseRepository(db)
        self.tags = RiskTagRepository(db)

    def deprecate(self, clause_id: int) -> models.Clause:
        clause = self._get_or_404(clause_id)
        if clause.is_deprecated:
            raise InvalidStateError(f"条款 {clause_id} 已是废弃状态")
        clause.is_deprecated = True
        self.db.commit()
        return clause

    def add_tag(self, clause_id: int, tag: str) -> models.RiskTag:
        self._get_or_404(clause_id)
        if self.tags.exists(clause_id, tag):
            raise ConflictError(f"条款 {clause_id} 已绑定标签 {tag}")
        risk_tag = self.tags.create(clause_id, tag)
        self.db.commit()
        return risk_tag

    def _get_or_404(self, clause_id: int) -> models.Clause:
        clause = self.clauses.get(clause_id)
        if clause is None:
            raise NotFoundError(f"条款 {clause_id} 不存在")
        return clause


class CommentService:
    def __init__(self, db: Session):
        self.db = db
        self.clauses = ClauseRepository(db)
        self.comments = CommentRepository(db)
        self.records = HandlingRecordRepository(db)

    def add_comment(self, clause_id: int, data: schemas.ReviewCommentCreate) -> models.ReviewComment:
        clause = self.clauses.get(clause_id)
        if clause is None:
            raise NotFoundError(f"条款 {clause_id} 不存在")
        if clause.is_deprecated:
            raise InvalidStateError(f"条款 {clause_id} 已废弃，不能新增审阅意见")
        comment = self.comments.create(clause_id, data.reviewer, data.content, data.risk_level.value)
        self.db.commit()
        return comment

    def change_status(self, comment_id: int, data: schemas.CommentStatusUpdate) -> models.ReviewComment:
        comment = self._get_or_404(comment_id)
        target = _ACTION_TO_STATUS[data.action]
        allowed = _STATUS_TRANSITIONS.get(comment.status, set())
        if target not in allowed:
            raise InvalidStateError(f"意见状态不允许从 {comment.status} 变更为 {target}")
        comment.status = target
        self.records.create(comment_id, data.handler, data.action.value, data.note)
        self.db.commit()
        return comment

    def list_open_by_risk_level(self, risk_level: str) -> list[models.ReviewComment]:
        return self.comments.list_open_by_risk_level(risk_level)

    def history(self, comment_id: int) -> list[models.HandlingRecord]:
        self._get_or_404(comment_id)
        return self.records.list_for_comment(comment_id)

    def _get_or_404(self, comment_id: int) -> models.ReviewComment:
        comment = self.comments.get(comment_id)
        if comment is None:
            raise NotFoundError(f"审阅意见 {comment_id} 不存在")
        return comment


class RiskTagService:
    def __init__(self, db: Session):
        self.db = db
        self.tags = RiskTagRepository(db)

    def distribution(self) -> list[schemas.TagDistributionItem]:
        grouped: dict[str, dict[str, int]] = {}
        for tag, risk_level, count in self.tags.distribution():
            grouped.setdefault(tag, {})[risk_level] = count
        return [
            schemas.TagDistributionItem(tag=tag, total=sum(levels.values()), by_risk_level=levels)
            for tag, levels in sorted(grouped.items())
        ]


class WorkbenchService:
    def __init__(self, db: Session):
        self.db = db
        self.docs = DocumentRepository(db)
        self.clauses = ClauseRepository(db)
        self.comments = CommentRepository(db)
        self.records = HandlingRecordRepository(db)
        self.workbench = WorkbenchRepository(db)

    # ----- 审阅计划 -----

    def upsert_plan(self, document_id: int, data: schemas.ReviewPlanUpsert) -> models.ReviewPlan:
        self._get_doc_or_404(document_id)
        plan = self.workbench.upsert_plan(document_id, data.owner, data.target_date, data.note)
        self.db.commit()
        return plan

    def get_plan(self, document_id: int) -> models.ReviewPlan:
        self._get_doc_or_404(document_id)
        plan = self.workbench.get_plan(document_id)
        if plan is None:
            raise NotFoundError(f"文档 {document_id} 尚未创建审阅计划")
        return plan

    # ----- 条款分配 -----

    def upsert_assignment(self, clause_id: int, data: schemas.ClauseAssignmentUpsert) -> models.ClauseAssignment:
        clause = self.clauses.get(clause_id)
        if clause is None:
            raise NotFoundError(f"条款 {clause_id} 不存在")
        if clause.is_deprecated:
            raise InvalidStateError(f"条款 {clause_id} 已废弃，不能分配负责人")
        assignment = self.workbench.upsert_assignment(
            clause_id, data.assignee, data.priority.value, data.due_date, data.note
        )
        self.db.commit()
        return assignment

    # ----- 阶段结论 -----

    def add_conclusion(self, document_id: int, data: schemas.StageConclusionCreate) -> models.StageConclusion:
        self._get_doc_or_404(document_id)
        conclusion = self.workbench.create_conclusion(document_id, data.stage, data.author, data.content)
        self.db.commit()
        return conclusion

    def list_conclusions(self, document_id: int) -> list[models.StageConclusion]:
        self._get_doc_or_404(document_id)
        return self.workbench.list_conclusions(document_id)

    # ----- 看板 -----

    def dashboard(self, document_id: int) -> schemas.WorkbenchDashboard:
        doc = self._get_doc_or_404(document_id)
        total, deprecated = self.workbench.clause_counts(document_id)
        risk_dist = dict(self.workbench.comment_distribution(document_id, models.ReviewComment.risk_level))
        status_dist = dict(self.workbench.comment_distribution(document_id, models.ReviewComment.status))
        pending = [
            schemas.AssigneePendingItem(assignee=assignee, pending_clauses=count)
            for assignee, count in self.workbench.pending_by_assignee(document_id)
        ]
        top_tags = [
            schemas.TopTagItem(tag=tag, count=count)
            for tag, count in self.workbench.top_tags(document_id)
        ]
        overdue = self._overdue_items(document_id)
        high_risk = self._high_risk_items(document_id)
        plan = self.workbench.get_plan(document_id)
        return schemas.WorkbenchDashboard(
            document_id=doc.id,
            title=doc.title,
            status=doc.status,
            plan=schemas.ReviewPlanOut.model_validate(plan) if plan else None,
            total_clauses=total,
            deprecated_clauses=deprecated,
            comments_by_risk_level=risk_dist,
            comments_by_status=status_dist,
            pending_by_assignee=pending,
            top_tags=top_tags,
            overdue_clauses=overdue,
            high_risk_clauses=high_risk,
        )

    def _overdue_items(self, document_id: int) -> list[schemas.OverdueClauseItem]:
        """按条款聚合逾期的 open 意见，一个条款只出现一次。"""
        grouped: dict[int, schemas.OverdueClauseItem] = {}
        for comment, sequence, assignment in self.workbench.overdue_open_comments(document_id, date.today()):
            item = grouped.get(comment.clause_id)
            if item is None:
                item = schemas.OverdueClauseItem(
                    clause_id=comment.clause_id,
                    sequence=sequence,
                    assignee=assignment.assignee,
                    due_date=assignment.due_date,
                    open_comments=0,
                    highest_risk_level=comment.risk_level,
                )
                grouped[comment.clause_id] = item
            item.open_comments += 1
            if _RISK_RANK[comment.risk_level] > _RISK_RANK[item.highest_risk_level]:
                item.highest_risk_level = comment.risk_level
        return list(grouped.values())

    def _high_risk_items(self, document_id: int) -> list[schemas.HighRiskClauseItem]:
        assignments = {a.clause_id: a for a in self.workbench.assignments_for_document(document_id)}
        items = []
        for clause in self.workbench.high_risk_clauses(document_id):
            latest = self.comments.latest_for_clause(clause.id)
            trail = [
                schemas.TrailEntry(
                    handler=r.handler, action=r.action, note=r.note, created_at=r.created_at
                )
                for r in self.records.list_for_comment(latest.id)
            ]
            assignment = assignments.get(clause.id)
            items.append(
                schemas.HighRiskClauseItem(
                    clause_id=clause.id,
                    sequence=clause.sequence,
                    content=clause.content,
                    clause_type=clause.clause_type,
                    assignee=assignment.assignee if assignment else None,
                    priority=assignment.priority if assignment else None,
                    latest_comment=schemas.ReviewCommentOut.model_validate(latest),
                    handling_trail=trail,
                )
            )
        return items

    def _get_doc_or_404(self, document_id: int) -> models.Document:
        doc = self.docs.get(document_id)
        if doc is None:
            raise NotFoundError(f"文档 {document_id} 不存在")
        return doc
