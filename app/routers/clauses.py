from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app import schemas
from app.database import get_db
from app.services import ClauseService, CommentService

router = APIRouter(prefix="/clauses", tags=["clauses"])


@router.patch("/{clause_id}/deprecate", response_model=schemas.ClauseOut)
def deprecate_clause(clause_id: int, db: Session = Depends(get_db)):
    return ClauseService(db).deprecate(clause_id)


@router.post("/{clause_id}/comments", response_model=schemas.ReviewCommentOut, status_code=status.HTTP_201_CREATED)
def add_comment(clause_id: int, data: schemas.ReviewCommentCreate, db: Session = Depends(get_db)):
    return CommentService(db).add_comment(clause_id, data)


@router.post("/{clause_id}/tags", response_model=schemas.RiskTagOut, status_code=status.HTTP_201_CREATED)
def add_tag(clause_id: int, data: schemas.RiskTagCreate, db: Session = Depends(get_db)):
    return ClauseService(db).add_tag(clause_id, data.tag)
