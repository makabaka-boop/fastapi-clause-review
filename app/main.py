from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app import schemas
from app.database import engine, init_db
from app.exceptions import AppError
from app.routers import clauses, comments, documents, tags, workbench


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(title="合规条款审阅记录服务", lifespan=lifespan)


@app.exception_handler(AppError)
async def app_error_handler(request: Request, exc: AppError):
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.message})


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422, content={"detail": exc.errors()})


@app.get("/health", response_model=schemas.HealthOut, tags=["health"])
def health():
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return schemas.HealthOut(status="ok", database="connected")
    except Exception as exc:
        return JSONResponse(status_code=503, content={"status": "error", "database": f"unavailable: {exc}"})


app.include_router(documents.router)
app.include_router(clauses.router)
app.include_router(comments.router)
app.include_router(tags.router)
app.include_router(workbench.router)
