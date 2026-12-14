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
from medical_record_qc.domain.model import (
    ModelOutputError,
    base_request_sha256,
    chat_json,
    model_config,
    planner_messages,
    validate_model_output,
)
from medical_record_qc.domain.plan import (
    PlanError,
    explain_trace,
    plan_summary,
    planner_request_sha256,
    run_plan,
    validate_plan,
)
from medical_record_qc.domain.render import render_markdown
from medical_record_qc.domain.store import ReviewStore
from medical_record_qc.domain.tools import TOOL_STEP_LIMIT, TOOL_VERSION


class ConfirmError(ValueError):
    """Review bundle cannot be confirmed because facts or model output changed."""


def canonical_digest(case: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_payload(case).encode("utf-8")).hexdigest()


def load_case(path: Path) -> dict[str, Any]:
    return load_case_file(path)


def build_draft(case: dict[str, Any]) -> dict[str, Any]:
    return build_facts_draft(case)


def build_capabilities(
    review: dict[str, Any], trace: list[dict[str, Any]], summary: dict[str, Any]
) -> dict[str, Any]:
    return {
        "judgement": {
            "where": "review.items 只在已触发差异中选择，覆盖关键差异与用户关注点，stance 四选一",
            "evidence": "critical_diff_ids + candidate.source_ids",
        },
        "explanation": {
            "where": "explanation 逐步说明查了哪个工具、看到什么、最终依据",
            "step_count": len(trace),
        },
        "generation": {
            "where": "summary + items 中文成文；编码候选受 allowed_codes 与目录文本约束",
            "items": len(review["items"]),
            "codes": [item["proposed_code"] for item in review["items"] if item["proposed_code"]],
        },
        "planning": {
            "where": "run_plan 的 tool-or-final 协议",
            "tool_version": TOOL_VERSION,
            "step_limit": TOOL_STEP_LIMIT,
            "tool_calls": summary["tool_calls"],
        },
    }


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
        "stage": "base",
        "artifact_kind": ARTIFACT_KIND,
        "model_task": MODEL_TASK,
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


def run_agent_review(case: dict[str, Any], decide: Any = None) -> dict[str, Any]:
    """Runtime model must query read-only tools before writing the revision order."""
    draft = build_facts_draft(case)
    config: dict[str, str] | None = None
    if decide is None:
        config = model_config()

        def decide(state: dict[str, Any], trace: list[dict[str, Any]]) -> dict[str, Any]:
            return chat_json(planner_messages(draft, state), config=config)

    review, trace = run_plan(draft, case, decide)
    summary = plan_summary(trace)
    summary["output_sha256"] = sha256_value(review)
    capabilities = build_capabilities(review, trace, summary)
    request_sha = planner_request_sha256(draft, case)
    return {
        "bundle_version": "0.3",
        "stage": "agent",
        "artifact_kind": ARTIFACT_KIND,
        "model_task": MODEL_TASK,
        "status": "review_ready",
        "case": copy.deepcopy(case),
        "draft": draft,
        "review": review,
        "explanation": explain_trace(trace),
        "plan": {"trace": trace, "summary": summary},
        "capabilities": capabilities,
        "model_run": {
            "run_id": str(uuid.uuid4()),
            "provider": "openai-compatible",
            "model": config["model"] if config is not None else "injected-decider",
            "host": request_host(config) if config is not None else "",
            "temperature": 0,
            "request_sha256": request_sha,
            "output_sha256": summary["output_sha256"],
            "decisions": len(trace),
            "status": "validated",
            "created_at": datetime.now(timezone.utc).isoformat(),
        },
        "input_sha256": draft["input_sha256"],
        "hard_facts_sha256": draft["hard_facts_sha256"],
        "model_output_sha256": summary["output_sha256"],
        "notice": (
            "这是待人工确认的编码差异修订候选，尚未写入正式对象；"
            "确认前请由病案编码专业人员在授权数据范围内复核来源、编码与证据。"
        ),
    }


def request_host(config: dict[str, str]) -> str:
    from urllib.parse import urlparse

    base = config["base_url"].rstrip("/")
    endpoint = base if base.endswith("/chat/completions") else f"{base}/chat/completions"
    return urlparse(endpoint).netloc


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
        "stage",
        "bundle_version",
        "artifact_kind",
        "model_task",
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
    if bundle["draft"] != rebuilt:
        raise ConfirmError("bundle draft does not match recomputed facts")
    if bundle["artifact_kind"] != ARTIFACT_KIND or bundle["model_task"] != MODEL_TASK:
        raise ConfirmError("bundle artifact kind or model task mismatch")

    review = validate_model_output(bundle["review"], rebuilt)
    review_sha = sha256_value(review)
    if bundle["model_output_sha256"] != review_sha:
        raise ConfirmError("model output hash mismatch: review changed before confirmation")

    stage = bundle["stage"]
    if stage not in {"base", "agent"}:
        raise ConfirmError("bundle.stage must be base or agent")
    expected_version = {"base": "0.2", "agent": "0.3"}[stage]
    if bundle["bundle_version"] != expected_version:
        raise ConfirmError("bundle_version does not match stage")

    plan_doc = None
    summary = None
    explanation = ""
    capabilities = None
    if stage == "base":
        if "plan" in bundle or "capabilities" in bundle or "explanation" in bundle:
            raise ConfirmError("base bundle must not carry plan, capabilities or explanation")
    else:
        plan_doc = bundle.get("plan")
        if not isinstance(plan_doc, dict) or not isinstance(plan_doc.get("trace"), list):
            raise ConfirmError("agent bundle must carry plan.trace")
        try:
            validate_plan(plan_doc["trace"], bundle["review"], rebuilt, case)
        except (PlanError, ModelOutputError) as exc:
            raise ConfirmError(f"plan validation failed: {exc}") from exc
        summary = plan_summary(plan_doc["trace"])
        summary["output_sha256"] = review_sha
        if plan_doc.get("summary") != summary:
            raise ConfirmError("plan summary does not match validated trace")
        explanation = explain_trace(plan_doc["trace"])
        if bundle.get("explanation") != explanation:
            raise ConfirmError("bundle explanation does not match validated trace")
        capabilities = build_capabilities(review, plan_doc["trace"], summary)
        if bundle.get("capabilities") != capabilities:
            raise ConfirmError("bundle capabilities do not match validated trace")

    run = _validate_model_run(bundle["model_run"])
    if run["output_sha256"] != review_sha:
        raise ConfirmError("model_run output hash does not match review")
    if stage == "base":
        if run["request_sha256"] != base_request_sha256(rebuilt, run["model"]):
            raise ConfirmError("base model_run request_sha256 does not match rebuilt request")
    else:
        if run["request_sha256"] != planner_request_sha256(rebuilt, case):
            raise ConfirmError("agent model_run request_sha256 does not match planner request")
        if run.get("decisions") != len(plan_doc["trace"]):
            raise ConfirmError("agent model_run decisions do not match plan steps")

    facts = rebuilt["hard_facts"]
    selected = [item["diff_id"] for item in review["items"]]
    all_ids = [item["diff_id"] for item in rebuilt["candidates"]]
    record = {
        "artifact_kind": ARTIFACT_KIND,
        "model_task": MODEL_TASK,
        "stage": stage,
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
    if stage == "agent":
        record["plan"] = {"trace": copy.deepcopy(plan_doc["trace"]), "summary": summary}
        record["capabilities"] = capabilities
        record["explanation"] = explanation
    return (store or ReviewStore()).save(record)


def export_json(record: dict[str, Any]) -> str:
    return json.dumps(record, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def export_markdown(record: dict[str, Any]) -> str:
    return render_markdown(record)
