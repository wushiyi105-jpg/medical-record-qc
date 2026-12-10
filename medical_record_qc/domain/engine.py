"""Business orchestration for medical_record_qc.

Covers hard facts, model review, confirmation and exports.
"""

from __future__ import annotations

import copy
import hashlib
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from medical_record_qc.domain.analysis import (
    ARTIFACT_KIND,
    MODEL_TASK,
    canonical_payload,
    sha256_value,
)
from medical_record_qc.domain.analysis import (
    build_draft as build_facts_draft,
)
from medical_record_qc.domain.analysis import (
    load_case as load_case_file,
)
from medical_record_qc.domain.model import ModelOutputError, validate_model_output
from medical_record_qc.domain.render import render_markdown
from medical_record_qc.domain.store import ReviewStore


class ConfirmError(ValueError):
    """Review bundle cannot be confirmed because facts or model output changed."""


def canonical_digest(case: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_payload(case).encode("utf-8")).hexdigest()


def load_case(path: Path) -> dict[str, Any]:
    return load_case_file(path)


def build_draft(case: dict[str, Any]) -> dict[str, Any]:
    return build_facts_draft(case)


def make_review_bundle(
    case: dict[str, Any], review: dict[str, Any], model_run: dict[str, Any]
) -> dict[str, Any]:
    draft = build_facts_draft(case)
    checked = validate_model_output(review, draft)
    output_sha = sha256_value(checked)
    if model_run.get("output_sha256") != output_sha:
        raise ModelOutputError("model_run output_sha256 does not match validated review")
    return {
        "bundle_version": "0.2",
        "status": "review_ready",
        "case": copy.deepcopy(case),
        "draft": draft,
        "review": checked,
        "model_run": model_run,
        "input_sha256": draft["input_sha256"],
        "hard_facts_sha256": draft["hard_facts_sha256"],
        "model_output_sha256": output_sha,
        "notice": (
            "这是待人工确认的编码差异修订候选，尚未写入正式对象；"
            "确认前请由病案编码专业人员在授权数据范围内复核来源、编码与证据。"
        ),
    }


def load_review_bundle(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ConfirmError(f"review JSON 解析失败：{exc}") from exc
    if not isinstance(data, dict):
        raise ConfirmError("review bundle root must be an object")
    return data


def _validate_model_run(run: Any) -> dict[str, Any]:
    if not isinstance(run, dict):
        raise ConfirmError("model_run must be an object")
    required = ("run_id", "provider", "model", "request_sha256", "output_sha256", "status")
    for field in required:
        if not isinstance(run.get(field), str) or not run[field].strip():
            raise ConfirmError(f"model_run.{field} must be a non-empty string")
    if run["status"] != "validated":
        raise ConfirmError("model_run.status must be validated")
    return run


def confirm_bundle(bundle: dict[str, Any], store: ReviewStore | None = None) -> dict[str, Any]:
    if not isinstance(bundle, dict):
        raise ConfirmError("review bundle must be an object")
    if bundle.get("status") != "review_ready":
        raise ConfirmError("review bundle.status must be review_ready")
    required = (
        "case",
        "draft",
        "review",
        "model_run",
        "input_sha256",
        "hard_facts_sha256",
        "model_output_sha256",
    )
    for field in required:
        if field not in bundle:
            raise ConfirmError(f"missing bundle field: {field}")
    case = bundle["case"]
    if not isinstance(case, dict):
        raise ConfirmError("bundle.case must be an object")

    rebuilt = build_facts_draft(case)
    if rebuilt["input_sha256"] != bundle["input_sha256"]:
        raise ConfirmError("input hash mismatch after recomputing hard facts")
    if rebuilt["hard_facts_sha256"] != bundle["hard_facts_sha256"]:
        raise ConfirmError("hard facts hash mismatch: facts changed before confirmation")
    if bundle["draft"].get("hard_facts_sha256") != rebuilt["hard_facts_sha256"]:
        raise ConfirmError("bundle draft hard facts hash mismatch")

    review = validate_model_output(bundle["review"], rebuilt)
    review_sha = sha256_value(review)
    if bundle["model_output_sha256"] != review_sha:
        raise ConfirmError("model output hash mismatch: review changed before confirmation")
    run = _validate_model_run(bundle["model_run"])
    if run["output_sha256"] != review_sha:
        raise ConfirmError("model_run output hash does not match review")

    facts = rebuilt["hard_facts"]
    selected = [item["diff_id"] for item in review["items"]]
    all_ids = [item["diff_id"] for item in rebuilt["candidates"]]
    record = {
        "artifact_kind": ARTIFACT_KIND,
        "model_task": MODEL_TASK,
        "review_id": str(uuid.uuid4()),
        "status": "confirmed",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "case_id": facts["case_id"],
        "title": facts["title"],
        "jurisdiction": facts["jurisdiction"],
        "data_as_of": facts["data_as_of"],
        "synthetic": facts["synthetic"],
        "input_sha256": rebuilt["input_sha256"],
        "hard_facts_sha256": rebuilt["hard_facts_sha256"],
        "model_output_sha256": review_sha,
        "hard_facts": facts,
        "evidence": rebuilt["evidence"],
        "candidates": rebuilt["candidates"],
        "critical_diff_ids": rebuilt["critical_diff_ids"],
        "selected_diff_ids": selected,
        "unselected_diff_ids": [item for item in all_ids if item not in selected],
        "review": review,
        "model_run": run,
        "sources": facts["sources"],
        "boundary": (
            "本修订单仅对给定已去标识病案材料做编码证据一致性核对和候选整理，"
            "不提供临床诊断、治疗、报销或法律结论；所有编码变更须由病案编码专业人员复核。"
        ),
    }
    return (store or ReviewStore()).save(record)


def export_json(record: dict[str, Any]) -> str:
    return json.dumps(record, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def export_markdown(record: dict[str, Any]) -> str:
    return render_markdown(record)
