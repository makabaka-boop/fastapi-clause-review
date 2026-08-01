from datetime import date, datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class RiskLevel(str, Enum):
    low = "low"
    medium = "medium"
    high = "high"
    critical = "critical"


class CommentStatus(str, Enum):
    open = "open"
    accepted = "accepted"
    rejected = "rejected"
    resolved = "resolved"


class DocumentStatus(str, Enum):
    draft = "draft"
    in_review = "in_review"
    finalized = "finalized"
    archived = "archived"


class Importance(str, Enum):
    low = "low"
    normal = "normal"
    high = "high"


class HandlingAction(str, Enum):
    accept = "accept"
    reject = "reject"
    resolve = "resolve"
    reopen = "reopen"


class IsoModel(BaseModel):
    """响应基类。datetime 由 FastAPI 的 jsonable_encoder 统一序列化为 ISO 8601 字符串。"""

    model_config = ConfigDict(from_attributes=True)


# ---------- Document ----------

class DocumentCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    source_department: str = Field(min_length=1, max_length=100)
    version: str = Field(min_length=1, max_length=50)


class DocumentStatusUpdate(BaseModel):
    status: DocumentStatus


class DocumentOut(IsoModel):
    id: int
    title: str
    source_department: str
    version: str
    status: str
    created_at: datetime


# ---------- Clause ----------

class ClauseCreate(BaseModel):
    sequence: int = Field(ge=1)
    content: str = Field(min_length=1)
    clause_type: str = Field(min_length=1, max_length=50)
    importance: Importance = Importance.normal


class ClauseBatchCreate(BaseModel):
    clauses: list[ClauseCreate] = Field(min_length=1)


class ClauseOut(IsoModel):
    id: int
    document_id: int
    sequence: int
    content: str
    clause_type: str
    importance: str
    is_deprecated: bool


class ClauseWithLatestComment(ClauseOut):
    latest_comment: Optional["ReviewCommentOut"] = None
    tags: list[str] = []


# ---------- ReviewComment ----------

class ReviewCommentCreate(BaseModel):
    reviewer: str = Field(min_length=1, max_length=100)
    content: str = Field(min_length=1)
    risk_level: RiskLevel


class ReviewCommentOut(IsoModel):
    id: int
    clause_id: int
    reviewer: str
    content: str
    risk_level: str
    status: str
    created_at: datetime


class CommentStatusUpdate(BaseModel):
    handler: str = Field(min_length=1, max_length=100)
    action: HandlingAction
    note: str = ""


# ---------- RiskTag ----------

class RiskTagCreate(BaseModel):
    tag: str = Field(min_length=1, max_length=50)


class RiskTagOut(IsoModel):
    id: int
    clause_id: int
    tag: str


class TagDistributionItem(BaseModel):
    tag: str
    total: int
    by_risk_level: dict[str, int]


# ---------- HandlingRecord ----------

class HandlingRecordOut(IsoModel):
    id: int
    comment_id: int
    handler: str
    action: str
    note: str
    created_at: datetime


# ---------- Health ----------

class HealthOut(BaseModel):
    status: str
    database: str


# ---------- 审阅工作台 ----------

class AssignmentPriority(str, Enum):
    low = "low"
    medium = "medium"
    high = "high"
    urgent = "urgent"


class ReviewPlanUpsert(BaseModel):
    owner: str = Field(min_length=1, max_length=100)
    target_date: Optional[date] = None
    note: str = ""


class ReviewPlanOut(IsoModel):
    id: int
    document_id: int
    owner: str
    target_date: Optional[date]
    note: str
    updated_at: datetime


class ClauseAssignmentUpsert(BaseModel):
    assignee: str = Field(min_length=1, max_length=100)
    priority: AssignmentPriority = AssignmentPriority.medium
    due_date: Optional[date] = None
    note: str = ""


class ClauseAssignmentOut(IsoModel):
    id: int
    clause_id: int
    assignee: str
    priority: str
    due_date: Optional[date]
    note: str
    updated_at: datetime


class StageConclusionCreate(BaseModel):
    stage: str = Field(min_length=1, max_length=100)
    author: str = Field(min_length=1, max_length=100)
    content: str = Field(min_length=1)


class StageConclusionOut(IsoModel):
    id: int
    document_id: int
    stage: str
    author: str
    content: str
    created_at: datetime


class AssigneePendingItem(BaseModel):
    assignee: str
    pending_clauses: int


class TopTagItem(BaseModel):
    tag: str
    count: int


class OverdueClauseItem(BaseModel):
    """逾期条款（按条款聚合，一个条款只出现一次）。"""

    clause_id: int
    sequence: int
    assignee: str
    due_date: date
    open_comments: int
    highest_risk_level: str


class TrailEntry(IsoModel):
    handler: str
    action: str
    note: str
    created_at: datetime


class HighRiskClauseItem(BaseModel):
    clause_id: int
    sequence: int
    content: str
    clause_type: str
    assignee: Optional[str]
    priority: Optional[str]
    latest_comment: ReviewCommentOut
    handling_trail: list[TrailEntry]


class WorkbenchDashboard(BaseModel):
    document_id: int
    title: str
    status: str
    plan: Optional[ReviewPlanOut]
    total_clauses: int
    deprecated_clauses: int
    comments_by_risk_level: dict[str, int]
    comments_by_status: dict[str, int]
    pending_by_assignee: list[AssigneePendingItem]
    top_tags: list[TopTagItem]
    overdue_clauses: list[OverdueClauseItem]
    high_risk_clauses: list[HighRiskClauseItem]
