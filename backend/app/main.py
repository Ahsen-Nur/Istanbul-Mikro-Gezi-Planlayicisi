from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ValidationError
from sqlalchemy.exc import SQLAlchemyError
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException

from .plan_repository import PlanRepository, dispose_repository, get_repository
from .planner import Planner, ToolUnavailable, search_places
from .planning_contracts import (
    AgentRunTraceResponse,
    ErrorDetail,
    ErrorResponse,
    PlanRequest,
    PlanResult,
    RevisionRequest,
    ToolCallsResponse,
)
from .planning_llm import ChatInterpreter, LLMError, LLMSettings
from .travel.contracts import Limit, PlaceMatches, Query


@asynccontextmanager
async def lifespan(_: FastAPI):
    try:
        yield
    finally:
        await run_in_threadpool(dispose_repository)


app = FastAPI(title="İstanbul Mikro Gezi Planlayıcısı", version="0.2.0", lifespan=lifespan)
api = APIRouter(prefix="/api/v1", responses={
    422: {"model": ErrorResponse, "description": "Geçersiz istek"},
    429: {"model": ErrorResponse, "description": "Dil modeli kullanım sınırına ulaştı"},
    502: {"model": ErrorResponse, "description": "Dil modeli isteği veya kimlik doğrulaması reddedildi"},
    503: {"model": ErrorResponse, "description": "Bağımlı servis kullanılamıyor"},
})


def endpoint_error(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status, detail={"code": code, "message": message})


def error_payload(status: int, code: str, message: str, headers=None) -> JSONResponse:
    return JSONResponse(
        status_code=status, headers=headers,
        content=ErrorResponse(error=ErrorDetail(code=code, message=message)).model_dump(),
    )


@app.exception_handler(StarletteHTTPException)
async def http_error(_: Request, error: StarletteHTTPException) -> JSONResponse:
    if isinstance(error.detail, dict):
        return error_payload(error.status_code, error.detail["code"], error.detail["message"], error.headers)
    return error_payload(error.status_code, f"http_{error.status_code}", str(error.detail), error.headers)


@app.exception_handler(RequestValidationError)
async def validation_error(_: Request, error: RequestValidationError) -> JSONResponse:
    fields = sorted({".".join(str(part) for part in item["loc"]) for item in error.errors()})
    return error_payload(422, "invalid_request", "Geçersiz istek alanları: " + ", ".join(fields))


@app.exception_handler(LLMError)
async def llm_error(_: Request, error: LLMError) -> JSONResponse:
    status = {
        "llm_bad_request": 502,
        "llm_auth": 502,
        "llm_forbidden": 502,
        "llm_invalid_response": 502,
        "llm_rate_limited": 429,
    }.get(error.code, 503)
    return error_payload(status, error.code, str(error))


@app.exception_handler(ToolUnavailable)
async def tool_error(_: Request, error: ToolUnavailable) -> JSONResponse:
    return error_payload(503, "tool_unavailable", str(error))


@app.exception_handler(SQLAlchemyError)
async def storage_error(_: Request, error: SQLAlchemyError) -> JSONResponse:
    return error_payload(503, "storage_unavailable", "Plan veritabanına erişilemedi.")


@app.exception_handler(Exception)
async def unexpected_error(_: Request, error: Exception) -> JSONResponse:
    return error_payload(500, "internal_error", "İstek sırasında beklenmeyen bir hata oluştu.")


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"


@app.get("/health", tags=["health"])
@api.get("/health", tags=["health"])
def health() -> HealthResponse:
    return HealthResponse()


def get_planner() -> Planner:
    try:
        return Planner(ChatInterpreter(LLMSettings()))
    except ValidationError:
        raise endpoint_error(503, "llm_not_configured", "Dil modeli yapılandırmasını kontrol et.") from None


def repository() -> PlanRepository:
    try:
        return get_repository()
    except ValidationError:
        raise endpoint_error(503, "storage_not_configured", "Veritabanı ayarlarını kontrol et.") from None


Planning = Annotated[Planner, Depends(get_planner)]
Storage = Annotated[PlanRepository, Depends(repository)]


@api.post("/plans", tags=["plans"])
async def create_plan(request: PlanRequest, planner: Planning) -> PlanResult:
    started = datetime.now(UTC)
    result, state = await planner.run(request)
    if result.kind in {"plan", "locations"}:
        return await run_in_threadpool(repository().save, request.message, result, state, started)
    return result


@api.get("/plans/{plan_id}", tags=["plans"], responses={404: {"model": ErrorResponse}})
def read_plan(plan_id: UUID, storage: Storage) -> PlanResult:
    saved = storage.load(plan_id)
    if saved is None:
        raise endpoint_error(404, "plan_not_found", "Plan bulunamadı.")
    return saved[1]


@api.post("/plans/{plan_id}/revisions", tags=["plans"], responses={404: {"model": ErrorResponse}})
async def revise_plan(plan_id: UUID, request: RevisionRequest, storage: Storage, planner: Planning) -> PlanResult:
    saved = await run_in_threadpool(storage.load, plan_id)
    if saved is None or saved[1].kind != "plan":
        raise endpoint_error(404, "plan_not_found", "Revize edilecek plan bulunamadı.")
    original_message, previous = saved
    started = datetime.now(UTC)
    intent_request = PlanRequest(message=original_message, preferences=request.preferences)
    result, state = await planner.run(intent_request, previous, request.feedback)
    if result.kind != "plan":
        return result
    return await run_in_threadpool(storage.save, original_message, result, state, started, plan_id)


@api.get("/places/search", tags=["places"])
async def search(query: Query, limit: Limit = 5) -> PlaceMatches:
    return await search_places(query, limit)


@api.get("/agent-runs/{run_id}/tool-calls", tags=["agent"], responses={404: {"model": ErrorResponse}})
def tool_calls(run_id: UUID, storage: Storage) -> ToolCallsResponse:
    records = storage.calls(run_id)
    if records is None:
        raise endpoint_error(404, "run_not_found", "Agent çalışması bulunamadı.")
    return records


@api.get("/agent-runs/{run_id}/trace", tags=["agent"], responses={404: {"model": ErrorResponse}})
def agent_run_trace(run_id: UUID, storage: Storage) -> AgentRunTraceResponse:
    record = storage.run_trace(run_id)
    if record is None:
        raise endpoint_error(404, "run_not_found", "Agent çalışması bulunamadı.")
    return record


app.include_router(api)
