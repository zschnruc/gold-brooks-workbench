from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .config import get_settings
from .db import get_conn, init_db
from .instruments import DEFAULT_SYMBOL, UnknownInstrumentError, catalog_public, resolve_instrument
from .providers.eastmoney import DataFetchError
from .providers.market_data import fetch_market_data
from .services.annotation_engine import AnnotationValidationError
from .services.data_service import resolve_fetch_range
from .services.export import export_csv, export_json
from .services.sessions import SHANGHAI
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

app = FastAPI(title="Gold Brooks Workbench", version="0.14.0")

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


@app.exception_handler(UnknownInstrumentError)
async def _instrument_handler(_: Request, exc: UnknownInstrumentError) -> JSONResponse:
    return _error(422, "UNKNOWN_INSTRUMENT", str(exc))


# ---------------------------------------------------------------------------
# Request models
# ---------------------------------------------------------------------------
class FetchRequest(BaseModel):
    symbol: str | None = None
    days: int = Field(default=3, ge=1, le=30)
    force_refresh: bool = False
    # Optional custom fetch window in Beijing time (YYYY-MM-DDTHH:MM). Both must be set.
    start: str | None = None
    end: str | None = None


class ManualAnnotationRequest(BaseModel):
    symbol: str | None = None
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
        "primary_source": "tradingvue",
        "tradingvue_symbol": "X:GOLD",
        "futures_sources": ["tradingvue_futures", "eastmoney_futures", "sina_futures"],
        "eastmoney_secid": settings.eastmoney_secid,
        "default_instrument": DEFAULT_SYMBOL,
        "instruments": len(catalog_public()),
    }


@app.get("/api/instruments")
def instruments(symbol: str | None = Query(default=None)) -> dict[str, Any]:
    active = resolve_instrument(symbol)
    return {
        "active": active.symbol,
        "default": DEFAULT_SYMBOL,
        "instruments": catalog_public(),
        "active_detail": active.to_public(),
    }


# Serialize manual refreshes: FastAPI runs this sync endpoint in a thread pool,
# so rapid repeated clicks would otherwise fire several Eastmoney requests in
# parallel before the first one records its backoff — exactly the pattern that
# triggers Eastmoney's empty-response rate limit.
_fetch_lock = threading.Lock()


@app.post("/api/data/fetch")
def data_fetch(req: FetchRequest) -> Any:
    settings = get_settings(req.symbol)
    has_start = req.start is not None and req.start.strip() != ""
    has_end = req.end is not None and req.end.strip() != ""
    if has_start != has_end:
        return _error(422, "INVALID_RANGE", "自定义时间范围需要同时提供开始时间与结束时间（北京时间）")
    start_utc: datetime | None = None
    end_utc: datetime | None = None
    if has_start and has_end:
        try:
            start_utc, end_utc = resolve_fetch_range(req.start or "", req.end or "")
        except ValueError as exc:
            return _error(422, "INVALID_RANGE", str(exc))
    elif req.days > 5:
        # The providers' rolling stores only cover ~5 trading days, so wider
        # "last N days" requests are served by the explicit range endpoint.
        now_utc = datetime.now(timezone.utc)
        now_bj = now_utc.astimezone(SHANGHAI)
        start_bj = now_bj.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=req.days - 1)
        start_utc = start_bj.astimezone(timezone.utc)
        end_utc = now_utc
    with _fetch_lock:
        if start_utc is not None and end_utc is not None:
            raw_rows, meta = fetch_market_data(
                settings,
                force_refresh=req.force_refresh,
                start_utc=start_utc,
                end_utc=end_utc,
            )
        else:
            raw_rows, meta = fetch_market_data(settings, force_refresh=req.force_refresh)
        return ingest_raw_rows(
            raw_rows,
            meta.get("source") or "eastmoney",
            settings=settings,
            from_cache=bool(meta.get("from_cache")),
            fetched_at=meta.get("fetched_at"),
            meta=meta.get("meta"),
            fetch_errors=meta.get("errors"),
            days=None if has_start else req.days,
            cache_reason=meta.get("cache_reason"),
            start_utc=start_utc,
            end_utc=end_utc,
        )


@app.post("/api/data/demo")
def data_demo(symbol: str | None = Query(default=None)) -> Any:
    settings = get_settings(symbol)
    if settings.market != "xauusd":
        return _error(422, "DEMO_UNAVAILABLE", "演示数据仅支持现货黄金 XAUUSD；中国期货品种请使用手动抓取。")
    return ingest_demo(settings)


@app.get("/api/workbench")
def workbench(symbol: str | None = Query(default=None)) -> dict[str, Any]:
    return load_workbench(get_settings(symbol))


@app.get("/api/bars")
def bars(symbol: str | None = Query(default=None)) -> dict[str, Any]:
    wb = load_workbench(get_settings(symbol))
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
    symbol: str | None = Query(default=None),
    status: str | None = Query(default=None),
    direction: str | None = Query(default=None),
    setup_code: str | None = Query(default=None),
) -> list[dict[str, Any]]:
    return list_annotations(get_settings(symbol), status=status, direction=direction, setup_code=setup_code)


@app.post("/api/annotations")
def annotation_create(req: ManualAnnotationRequest) -> dict[str, Any]:
    payload = req.model_dump()
    symbol = payload.pop("symbol", None)
    return create_manual_annotation(payload, get_settings(symbol))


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


@app.get("/api/stats")
def stats(symbol: str | None = Query(default=None)) -> dict[str, Any]:
    return load_workbench(get_settings(symbol))["stats"]


@app.get("/api/export")
def export(format: str = Query(default="json", pattern="^(json|csv)$"), symbol: str | None = Query(default=None)) -> Response:
    settings = get_settings(symbol)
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
        # Never let a stale cached index.html hide a newly built frontend.
        return FileResponse(index, headers={"Cache-Control": "no-cache, must-revalidate"})
    return JSONResponse(
        status_code=503,
        content={
            "error": {
                "code": "FRONTEND_NOT_BUILT",
                "message": "前端尚未构建：请在 frontend/ 执行 npm install && npm run build，或使用 npm run dev 启动开发服务器。",
            }
        },
    )
