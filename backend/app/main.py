from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .config import Settings, get_settings
from .db import get_conn, init_db
from .providers.eastmoney import DataFetchError, fetch_raw_klines
from .services.ai_service import create_ai_job, get_ai_job, review_annotation_ai
from .services.annotation_engine import AnnotationValidationError
from .services.export import export_csv, export_json
from .services.llm_client import LLMError, LLMNotConfiguredError
from .services.workbench_service import (
    NotFoundError,
    create_manual_annotation,
    get_annotation,
    ingest_demo,
    ingest_raw_rows,
    list_annotations,
    list_events,
    load_workbench,
    update_annotation,
)

app = FastAPI(title="Gold Brooks Workbench", version="0.2.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173", "http://localhost:8000", "http://127.0.0.1:8000"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def _startup() -> None:
    init_db()


def _error(status_code: int, code: str, message: str, details: Any = None) -> JSONResponse:
    body: dict[str, Any] = {"error": {"code": code, "message": message}}
    if details is not None:
        body["error"]["details"] = details
    return JSONResponse(status_code=status_code, content=body)


@app.exception_handler(RequestValidationError)
async def _validation_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    return _error(422, "VALIDATION_ERROR", "请求参数校验失败", exc.errors())


@app.exception_handler(AnnotationValidationError)
async def _annotation_validation_handler(_: Request, exc: AnnotationValidationError) -> JSONResponse:
    return _error(422, "ANNOTATION_INVALID", exc.message, {"field": exc.field})


@app.exception_handler(DataFetchError)
async def _data_fetch_handler(_: Request, exc: DataFetchError) -> JSONResponse:
    return _error(502, exc.code, exc.message)


@app.exception_handler(NotFoundError)
async def _not_found_handler(_: Request, exc: NotFoundError) -> JSONResponse:
    return _error(404, "NOT_FOUND", str(exc))


@app.exception_handler(LLMNotConfiguredError)
async def _llm_not_configured_handler(_: Request, exc: LLMNotConfiguredError) -> JSONResponse:
    return _error(409, "LLM_NOT_CONFIGURED", str(exc))


@app.exception_handler(LLMError)
async def _llm_error_handler(_: Request, exc: LLMError) -> JSONResponse:
    status = 400 if exc.code in {"NO_ANNOTATIONS", "LLM_BAD_REQUEST"} else 502
    return _error(status, exc.code, exc.message)


# ---------------------------------------------------------------------------
# Request models
# ---------------------------------------------------------------------------
class FetchRequest(BaseModel):
    days: int = Field(default=3, ge=1, le=10)
    force_refresh: bool = False


class ManualAnnotationRequest(BaseModel):
    signal_bar_ts: str
    direction: str
    setup_code: str
    entry_trigger: float
    stop_price: float
    target_1: float
    target_2: float
    review_note: str = ""


class AnnotationPatchRequest(BaseModel):
    status: str | None = None
    setup_code: str | None = None
    direction: str | None = None
    entry_trigger: float | None = None
    stop_price: float | None = None
    target_1: float | None = None
    target_2: float | None = None
    review_note: str | None = None


class AIJobRequest(BaseModel):
    annotation_ids: list[int] | None = None
    only_pending: bool = True
    limit: int = Field(default=20, ge=1, le=100)


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------
@app.get("/api/health")
def health() -> dict[str, Any]:
    settings = get_settings()
    init_db(settings.db_path)
    conn = get_conn(settings.db_path)
    try:
        bar_count = conn.execute("SELECT COUNT(*) AS c FROM bars").fetchone()["c"]
        has_data = bar_count > 0
        source = conn.execute("SELECT source FROM fetch_runs WHERE status='success' ORDER BY id DESC LIMIT 1").fetchone()
    finally:
        conn.close()
    return {
        "status": "ok",
        "app_version": app.version,
        "db": "ok",
        "has_data": has_data,
        "data_source": source["source"] if source else None,
        "llm": {"configured": settings.llm_configured, "model": settings.llm_model or None},
        "eastmoney_secid": settings.eastmoney_secid,
    }


@app.post("/api/data/fetch")
def data_fetch(req: FetchRequest) -> dict[str, Any]:
    settings = get_settings()
    raw_rows, meta = fetch_raw_klines(settings, force_refresh=req.force_refresh)
    return ingest_raw_rows(
        raw_rows,
        "eastmoney",
        settings=settings,
        from_cache=bool(meta.get("from_cache")),
        fetched_at=meta.get("fetched_at"),
        meta=meta.get("meta"),
        fetch_errors=meta.get("errors"),
        days=req.days,
    )


@app.post("/api/data/demo")
def data_demo() -> dict[str, Any]:
    return ingest_demo(get_settings())


@app.get("/api/workbench")
def workbench() -> dict[str, Any]:
    return load_workbench(get_settings())


@app.get("/api/bars")
def bars() -> dict[str, Any]:
    wb = load_workbench(get_settings())
    return {
        "summary": wb["summary"],
        "bars": wb["bars"],
        "sessions": wb.get("sessions", []),
        "swing_highs": wb["swing_highs"],
        "swing_lows": wb["swing_lows"],
        "wedges": wb["wedges"],
    }


@app.get("/api/annotations")
def annotations(
    status: str | None = Query(default=None),
    direction: str | None = Query(default=None),
    setup_code: str | None = Query(default=None),
) -> list[dict[str, Any]]:
    return list_annotations(get_settings(), status=status, direction=direction, setup_code=setup_code)


@app.post("/api/annotations")
def annotation_create(req: ManualAnnotationRequest) -> dict[str, Any]:
    return create_manual_annotation(req.model_dump(), get_settings())


@app.patch("/api/annotations/{annotation_id}")
def annotation_patch(annotation_id: int, req: AnnotationPatchRequest) -> dict[str, Any]:
    payload = req.model_dump(exclude_unset=True, exclude_none=True)
    if not payload:
        raise AnnotationValidationError("没有可更新的字段", "payload")
    return update_annotation(annotation_id, payload, get_settings())


@app.get("/api/annotations/{annotation_id}")
def annotation_get(annotation_id: int) -> dict[str, Any]:
    return get_annotation(annotation_id, get_settings())


@app.get("/api/annotations/{annotation_id}/events")
def annotation_events(annotation_id: int) -> list[dict[str, Any]]:
    return list_events(annotation_id, get_settings())


@app.post("/api/annotations/{annotation_id}/ai-review")
def annotation_ai_review(annotation_id: int) -> dict[str, Any]:
    return review_annotation_ai(annotation_id, get_settings())


@app.post("/api/ai/jobs")
def ai_job_create(req: AIJobRequest) -> dict[str, Any]:
    return create_ai_job(
        annotation_ids=req.annotation_ids,
        only_pending=req.only_pending,
        limit=req.limit,
        settings=get_settings(),
    )


@app.get("/api/ai/jobs/{job_id}")
def ai_job_get(job_id: int) -> dict[str, Any]:
    return get_ai_job(job_id, get_settings())


@app.get("/api/stats")
def stats() -> dict[str, Any]:
    return load_workbench(get_settings())["stats"]


@app.get("/api/export")
def export(format: str = Query(default="json", pattern="^(json|csv)$")) -> Response:
    settings = get_settings()
    if format == "csv":
        body, filename, media_type = export_csv(settings)
    else:
        body, filename, media_type = export_json(settings)
    headers = {"Content-Disposition": f'attachment; filename="{filename}"'}
    return Response(content=body, media_type=media_type, headers=headers)


# ---------------------------------------------------------------------------
# Serve built frontend (production / preview), keep /api routes first
# ---------------------------------------------------------------------------
_settings = get_settings()
_DIST = _settings.root_dir / "frontend" / "dist"
if _DIST.exists():
    _assets = _DIST / "assets"
    if _assets.exists():
        app.mount("/assets", StaticFiles(directory=str(_assets)), name="assets")


@app.get("/{full_path:path}", include_in_schema=False)
def spa_fallback(full_path: str) -> Response:
    if full_path.startswith("api/"):
        return _error(404, "NOT_FOUND", "接口不存在")
    dist = get_settings().root_dir / "frontend" / "dist"
    candidate = (dist / full_path).resolve() if full_path else None
    if candidate and dist.exists() and str(candidate).startswith(str(dist.resolve())) and candidate.is_file():
        return FileResponse(candidate)
    index = dist / "index.html"
    if index.exists():
        return FileResponse(index)
    return JSONResponse(
        status_code=503,
        content={
            "error": {
                "code": "FRONTEND_NOT_BUILT",
                "message": "前端尚未构建：请在 frontend/ 执行 npm install && npm run build，或使用 npm run dev 启动开发服务器。",
            }
        },
    )
