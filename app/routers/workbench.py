from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app import schemas
from app.database import get_db
from app.services import WorkbenchService

router = APIRouter(tags=["workbench"])


@router.put("/documents/{document_id}/plan", response_model=schemas.ReviewPlanOut)
def upsert_plan(document_id: int, data: schemas.ReviewPlanUpsert, db: Session = Depends(get_db)):
    return WorkbenchService(db).upsert_plan(document_id, data)


@router.get("/documents/{document_id}/plan", response_model=schemas.ReviewPlanOut)
def get_plan(document_id: int, db: Session = Depends(get_db)):
    return WorkbenchService(db).get_plan(document_id)


@router.put("/clauses/{clause_id}/assignment", response_model=schemas.ClauseAssignmentOut)
def upsert_assignment(clause_id: int, data: schemas.ClauseAssignmentUpsert, db: Session = Depends(get_db)):
    return WorkbenchService(db).upsert_assignment(clause_id, data)


@router.post(
    "/documents/{document_id}/conclusions",
    response_model=schemas.StageConclusionOut,
    status_code=status.HTTP_201_CREATED,
)
def add_conclusion(document_id: int, data: schemas.StageConclusionCreate, db: Session = Depends(get_db)):
    return WorkbenchService(db).add_conclusion(document_id, data)


@router.get("/documents/{document_id}/conclusions", response_model=list[schemas.StageConclusionOut])
def list_conclusions(document_id: int, db: Session = Depends(get_db)):
    return WorkbenchService(db).list_conclusions(document_id)


@router.get("/documents/{document_id}/dashboard", response_model=schemas.WorkbenchDashboard)
def dashboard(document_id: int, db: Session = Depends(get_db)):
    return WorkbenchService(db).dashboard(document_id)
