"""FastAPI entry point for medical_record_qc."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import quote

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from medical_record_qc import __version__
from medical_record_qc.domain.ai_settings import (
    apply_env,
    clear_key,
    probe_saved,
    save_settings,
    settings_view,
)
from medical_record_qc.domain.analysis import CaseValidationError
from medical_record_qc.domain.engine import (
    ConfirmError,
    build_draft,
    confirm_bundle,
    export_json,
    export_markdown,
    make_review_bundle,
    run_agent_review,
)
from medical_record_qc.domain.model import (
    ModelCallError,
    ModelConfigError,
    ModelOutputError,
    model_config,
    run_model,
)
from medical_record_qc.domain.plan import PlanError
from medical_record_qc.domain.render import SEVERITY_LABELS, STANCE_LABELS
from medical_record_qc.domain.store import ReviewStore

app = FastAPI(title="病案质控", version=__version__)
PKG = Path(__file__).resolve().parents[1]
templates = Jinja2Templates(directory=str(PKG / "templates"))
app.mount("/static", StaticFiles(directory=str(PKG / "static")), name="static")

_state: dict[str, bool] = {"env": False}


@app.middleware("http")
async def lazy_settings(request: Request, call_next: Any) -> Any:
    if not _state["env"]:
        _state["env"] = True
        apply_env()
    return await call_next(request)


def page(request: Request, name: str, context: dict[str, Any] | None = None) -> HTMLResponse:
    base = {"request": request, "version": __version__}
    base.update(context or {})
    return templates.TemplateResponse(request=request, name=name, context=base)


def _sample_path() -> Path:
    candidates = [
        PKG.parent / "examples" / "medical-record-qc-case.json",
        Path.cwd() / "examples" / "medical-record-qc-case.json",
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return candidates[0]


@app.get("/", response_class=HTMLResponse)
def landing(request: Request) -> HTMLResponse:
    return page(request, "landing.html", {"title": "病案质控", "active": "home"})


@app.get("/app", response_class=HTMLResponse)
def workbench(request: Request) -> HTMLResponse:
    return page(
        request,
        "app_home.html",
        {"title": "工作台", "active": "app", "record_count": len(ReviewStore().list())},
    )


@app.get("/records", response_class=HTMLResponse)
def record_list(request: Request) -> HTMLResponse:
    rows = []
    for record in ReviewStore().list():
        rows.append(
            {
                "review_id": record["review_id"],
                "title": record["title"],
                "record_id": record["hard_facts"]["record"]["record_id"],
                "stance": STANCE_LABELS.get(record["review"]["stance"], record["review"]["stance"]),
                "data_as_of": record["data_as_of"],
            }
        )
    return page(
        request,
        "records.html",
        {"title": "修订单库", "active": "records", "records": rows},
    )


@app.get("/records/{review_id}", response_class=HTMLResponse)
def record_detail(request: Request, review_id: str) -> HTMLResponse:
    record = ReviewStore().get(review_id)
    if not record:
        raise HTTPException(status_code=404, detail="review not found")
    metrics = [
        record["hard_facts"]["metrics"][key]
        for key in (
            "main_diagnosis",
            "secondary_diagnoses",
            "home_page",
            "computed_los",
            "documented_los",
            "home_page_los",
            "procedures",
            "required_sections",
            "rule_versions",
            "specificity_options",
        )
    ]
    titles = {item["diff_id"]: item["title"] for item in record["candidates"]}
    return page(
        request,
        "record_detail.html",
        {
            "title": record["title"],
            "active": "records",
            "record": record,
            "metrics": metrics,
            "diff_titles": titles,
            "stance": STANCE_LABELS.get(record["review"]["stance"], record["review"]["stance"]),
            "severity_labels": SEVERITY_LABELS,
        },
    )


@app.get("/assistant", response_class=HTMLResponse)
def assistant(request: Request) -> HTMLResponse:
    return page(request, "assistant.html", {"title": "模型对照", "active": "assistant"})


@app.get("/settings/ai", response_class=HTMLResponse)
def settings_page(request: Request) -> HTMLResponse:
    return page(
        request,
        "settings_ai.html",
        {"title": "AI 设置", "active": "settings", "view": settings_view()},
    )


@app.get("/help", response_class=HTMLResponse)
def help_page(request: Request) -> HTMLResponse:
    return page(request, "help.html", {"title": "帮助", "active": "help"})


@app.get("/api/sample")
def sample() -> dict[str, Any]:
    path = _sample_path()
    if not path.exists():
        raise HTTPException(status_code=404, detail="sample not found")
    return json.loads(path.read_text(encoding="utf-8"))


@app.get("/api/model-status")
def model_status() -> dict[str, Any]:
    try:
        config = model_config()
    except ModelConfigError as exc:
        return {"status": "unconfigured", "detail": str(exc)}
    return {
        "status": "configured",
        "provider": "openai-compatible",
        "model": config["model"],
        "host": config["base_url"],
        "timeout_seconds": config["timeout"],
    }


@app.get("/api/stats")
def stats() -> dict[str, int]:
    records = ReviewStore().list()
    return {
        "records": len(records),
        "confirmed": sum(1 for record in records if record["status"] == "confirmed"),
        "agent_records": sum(1 for record in records if record.get("stage") == "agent"),
    }


@app.post("/api/intake")
def intake(case: Annotated[dict[str, Any], Body()]) -> dict[str, Any]:
    try:
        return build_draft(case)
    except CaseValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/agent")
def agent(case: Annotated[dict[str, Any], Body()]) -> dict[str, Any]:
    try:
        return run_agent_review(case)
    except CaseValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ModelConfigError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ModelCallError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except (PlanError, ModelOutputError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/review")
def review(case: Annotated[dict[str, Any], Body()]) -> dict[str, Any]:
    try:
        draft = build_draft(case)
    except CaseValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    try:
        model_output, model_run = run_model(draft)
    except ModelConfigError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ModelCallError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except ModelOutputError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    try:
        return make_review_bundle(case, model_output, model_run)
    except ModelOutputError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/confirm")
def confirm(bundle: Annotated[dict[str, Any], Body()]) -> dict[str, Any]:
    try:
        return confirm_bundle(bundle, ReviewStore())
    except ConfirmError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except (CaseValidationError, ModelOutputError, PlanError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/api/reviews/{review_id}")
def get_review(review_id: str) -> dict[str, Any]:
    record = ReviewStore().get(review_id)
    if not record:
        raise HTTPException(status_code=404, detail="review not found")
    return record


@app.get("/api/settings")
def read_settings() -> dict[str, Any]:
    return settings_view()


@app.post("/api/settings")
def write_settings(payload: Annotated[dict[str, Any], Body()]) -> dict[str, Any]:
    try:
        return save_settings(
            str(payload.get("base_url", "")),
            str(payload.get("model", "")),
            payload.get("api_key") if isinstance(payload.get("api_key"), str) else None,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/settings/probe")
def probe_settings() -> dict[str, Any]:
    try:
        return probe_saved()
    except ModelConfigError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ModelCallError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.post("/api/settings/clear")
def clear_settings() -> dict[str, Any]:
    return clear_key()


def _content_disposition(extension: str, review_id: str, filename: str) -> dict[str, str]:
    prefix = f"attachment; filename={review_id}.{extension}; "
    suffix = f"filename*=UTF-8''{quote(filename)}"
    return {"Content-Disposition": prefix + suffix}


@app.get("/download/{review_id}.json")
def download_json(review_id: str) -> Response:
    record = ReviewStore().get(review_id)
    if not record:
        raise HTTPException(status_code=404, detail="review not found")
    filename = f"编码差异修订单-{review_id}.json"
    return Response(
        export_json(record),
        media_type="application/json; charset=utf-8",
        headers=_content_disposition("json", review_id, filename),
    )


@app.get("/download/{review_id}.md")
def download_markdown(review_id: str) -> Response:
    record = ReviewStore().get(review_id)
    if not record:
        raise HTTPException(status_code=404, detail="review not found")
    filename = f"编码差异修订单-{review_id}.md"
    return Response(
        export_markdown(record),
        media_type="text/markdown; charset=utf-8",
        headers=_content_disposition("md", review_id, filename),
    )


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok", "version": __version__}
