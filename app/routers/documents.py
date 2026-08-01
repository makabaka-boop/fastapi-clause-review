from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app import schemas
from app.database import get_db
from app.services import DocumentService

router = APIRouter(prefix="/documents", tags=["documents"])


@router.post("", response_model=schemas.DocumentOut, status_code=status.HTTP_201_CREATED)
def create_document(data: schemas.DocumentCreate, db: Session = Depends(get_db)):
    return DocumentService(db).create_document(data)


@router.patch("/{document_id}/status", response_model=schemas.DocumentOut)
def update_document_status(document_id: int, data: schemas.DocumentStatusUpdate, db: Session = Depends(get_db)):
    return DocumentService(db).update_status(document_id, data.status.value)


@router.post("/{document_id}/clauses", response_model=list[schemas.ClauseOut], status_code=status.HTTP_201_CREATED)
def add_clauses(document_id: int, data: schemas.ClauseBatchCreate, db: Session = Depends(get_db)):
    return DocumentService(db).add_clauses(document_id, data)


@router.get("/{document_id}/clauses", response_model=list[schemas.ClauseWithLatestComment])
def list_clauses(document_id: int, db: Session = Depends(get_db)):
    return DocumentService(db).list_clauses_with_latest_comment(document_id)
