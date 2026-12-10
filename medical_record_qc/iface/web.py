"""FastAPI entry point for medical_record_qc."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from fastapi.templating import Jinja2Templates

from medical_record_qc import __version__
from medical_record_qc.domain.analysis import CaseValidationError
from medical_record_qc.domain.engine import (
    ConfirmError,
    build_draft,
    confirm_bundle,
    export_json,
    export_markdown,
    make_review_bundle,
)
from medical_record_qc.domain.model import (
    ModelCallError,
    ModelConfigError,
    ModelOutputError,
    model_config,
    run_model,
)
from medical_record_qc.domain.store import ReviewStore

ROOT = Path(__file__).resolve().parents[2]
app = FastAPI(title="病案质控", version=__version__)
templates = Jinja2Templates(directory=str(Path(__file__).resolve().parents[1] / "templates"))


def _sample_path() -> Path:
    candidates = [
        ROOT / "examples" / "medical-record-qc-case.json",
        Path.cwd() / "examples" / "medical-record-qc-case.json",
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return candidates[0]


@app.get("/", response_class=HTMLResponse)
def index(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "title": "病案质控",
            "difference": "病案编码专岗工具(对标 record-coding-evidence)",
            "model_task": "识别主诊断与编码证据不一致处并提出可核对修订候选",
            "artifact": "编码差异修订单",
            "stage": "B · 规则硬事实 + 运行时模型候选 + 人工确认",
        },
    )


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
        "timeout_seconds": config["timeout"],
    }


@app.post("/api/intake")
def intake(case: dict[str, Any]) -> dict[str, Any]:
    try:
        return build_draft(case)
    except CaseValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/review")
def review(case: dict[str, Any]) -> dict[str, Any]:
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
def confirm(bundle: dict[str, Any]) -> dict[str, Any]:
    try:
        return confirm_bundle(bundle)
    except ConfirmError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/api/reviews/{review_id}")
def get_review(review_id: str) -> dict[str, Any]:
    record = ReviewStore().get(review_id)
    if not record:
        raise HTTPException(status_code=404, detail="review not found")
    return record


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
