from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app import schemas
from app.database import get_db
from app.services import RiskTagService

router = APIRouter(prefix="/tags", tags=["tags"])


@router.get("/distribution", response_model=list[schemas.TagDistributionItem])
def tag_distribution(db: Session = Depends(get_db)):
    return RiskTagService(db).distribution()
