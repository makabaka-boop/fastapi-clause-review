from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app import schemas
from app.database import get_db
from app.services import CommentService

router = APIRouter(prefix="/comments", tags=["comments"])


@router.patch("/{comment_id}/status", response_model=schemas.ReviewCommentOut)
def change_comment_status(comment_id: int, data: schemas.CommentStatusUpdate, db: Session = Depends(get_db)):
    return CommentService(db).change_status(comment_id, data)


@router.get("/{comment_id}/history", response_model=list[schemas.HandlingRecordOut])
def comment_history(comment_id: int, db: Session = Depends(get_db)):
    return CommentService(db).history(comment_id)


@router.get("/open", response_model=list[schemas.ReviewCommentOut])
def list_open_comments(risk_level: schemas.RiskLevel = Query(...), db: Session = Depends(get_db)):
    return CommentService(db).list_open_by_risk_level(risk_level.value)
