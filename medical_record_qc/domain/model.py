"""Runtime OpenAI-compatible model call and strict output guard for medical_record_qc."""

from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse

from medical_record_qc.domain.analysis import sha256_value

ALLOWED_STANCE = {"revise_candidates", "query_evidence", "mixed", "insufficient_evidence"}
ALLOWED_SEVERITY = {"low", "medium", "high"}
ITEM_KEYS = {
    "diff_id",
    "priority",
    "severity",
    "finding",
    "proposed_action",
    "proposed_code",
    "proposed_text",
    "rationale",
    "source_refs",
    "evidence_refs",
}
NUMBER_PATTERN = re.compile(r"(?<![A-Za-z0-9])[-+]?\d+(?:\.\d+)?(?:%|天|条|类|项)?")


class ModelConfigError(RuntimeError):
    """The runtime model is not configured."""


class ModelCallError(RuntimeError):
    """The runtime model endpoint failed."""


class ModelOutputError(ValueError):
    """The model output violates schema, evidence or numeric rules."""


def _text(value: Any, field: str, *, max_len: int) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ModelOutputError(f"{field} must be a non-empty string")
    result = value.strip()
    if len(result) > max_len:
        raise ModelOutputError(f"{field} exceeds {max_len} characters")
    return result


def _nullable_text(value: Any, field: str, *, max_len: int) -> str | None:
    if value is None:
        return None
    return _text(value, field, max_len=max_len)


def _string_list(value: Any, field: str) -> list[str]:
    if not isinstance(value, list) or not value:
        raise ModelOutputError(f"{field} must be a non-empty array")
    result: list[str] = []
    for index, item in enumerate(value):
        if not isinstance(item, str) or not item.strip():
            raise ModelOutputError(f"{field}[{index}] must be a non-empty string")
        result.append(item.strip())
    if len(set(result)) != len(result):
        raise ModelOutputError(f"{field} must not contain duplicates")
    return result


def _allowed_numbers(draft: dict[str, Any]) -> str:
    facts = draft["hard_facts"]
    pieces: list[str] = []
    for metric in facts["metrics"].values():
        pieces.append(str(metric.get("display", "")))
        pieces.append(str(metric.get("value", "")))
    for item in draft["candidates"]:
        pieces.append(str(item.get("metric_display", "")))
        pieces.append(str(item.get("rule", "")))
    for value in facts["derived"].values():
        pieces.append(str(value))
    pieces.append(facts["data_as_of"])
    pieces.append(facts["jurisdiction"])
    pieces.append(facts["record"]["admission_date"])
    pieces.append(facts["record"]["discharge_date"])
    for source in facts["sources"]:
        pieces.append(source["version"])
        pieces.append(source["id"])
    for code, text in draft.get("code_catalog", {}).items():
        pieces.append(code)
        pieces.append(text)
    return " ".join(pieces)


def _check_numbers(text: str, allowed: str, field: str) -> None:
    for match in NUMBER_PATTERN.finditer(text):
        token = match.group(0)
        if token not in allowed:
            raise ModelOutputError(f"{field} contains a number not present in hard facts: {token}")


def validate_model_output(output: Any, draft: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(output, dict):
        raise ModelOutputError("model output must be a JSON object")
    if set(output) != {"summary", "stance", "items", "focus_refs"}:
        raise ModelOutputError("model output keys must be summary, stance, items, focus_refs")
    summary = _text(output["summary"], "summary", max_len=500)
    stance = _text(output["stance"], "stance", max_len=40)
    if stance not in ALLOWED_STANCE:
        raise ModelOutputError(f"invalid stance: {stance}")
    focus_refs = _string_list(output["focus_refs"], "focus_refs")
    expected_focus = set(draft["hard_facts"]["user_focus"])
    if set(focus_refs) != expected_focus:
        raise ModelOutputError("focus_refs must exactly cover user_focus")
    items = output["items"]
    if not isinstance(items, list) or not (3 <= len(items) <= 5):
        raise ModelOutputError("items must contain 3-5 entries")

    candidate_map = {item["diff_id"]: item for item in draft["candidates"]}
    evidence_map = {item["ref"]: item for item in draft["evidence"]}
    critical = set(draft["critical_diff_ids"])
    catalog = draft.get("code_catalog", {})
    selected_ids: list[str] = []
    selected_priorities: list[int] = []
    allowed_text = _allowed_numbers(draft)

    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise ModelOutputError(f"items[{index}] must be an object")
        if set(item) != ITEM_KEYS:
            raise ModelOutputError(f"items[{index}] keys must be exactly {sorted(ITEM_KEYS)}")
        diff_id = _text(item["diff_id"], f"items[{index}].diff_id", max_len=80)
        if diff_id not in candidate_map:
            raise ModelOutputError(f"unknown or untriggered diff_id: {diff_id}")
        if diff_id in selected_ids:
            raise ModelOutputError(f"duplicate diff_id: {diff_id}")
        priority = item["priority"]
        if isinstance(priority, bool) or not isinstance(priority, int) or not (1 <= priority <= 5):
            raise ModelOutputError(f"items[{index}].priority must be an integer 1-5")
        severity = _text(item["severity"], f"items[{index}].severity", max_len=20)
        if severity not in ALLOWED_SEVERITY:
            raise ModelOutputError(f"invalid severity: {severity}")
        finding = _text(item["finding"], f"items[{index}].finding", max_len=500)
        proposed_action = _text(
            item["proposed_action"], f"items[{index}].proposed_action", max_len=400
        )
        rationale = _text(item["rationale"], f"items[{index}].rationale", max_len=500)
        proposed_code = _nullable_text(
            item["proposed_code"], f"items[{index}].proposed_code", max_len=20
        )
        proposed_text = _nullable_text(
            item["proposed_text"], f"items[{index}].proposed_text", max_len=160
        )
        source_refs = _string_list(item["source_refs"], f"items[{index}].source_refs")
        evidence_refs = _string_list(item["evidence_refs"], f"items[{index}].evidence_refs")

        candidate = candidate_map[diff_id]
        if not set(source_refs).issubset(set(candidate["source_ids"])):
            raise ModelOutputError(f"items[{index}].source_refs outside candidate source_ids")
        if not set(evidence_refs).issubset(set(candidate["evidence_refs"])):
            raise ModelOutputError(f"items[{index}].evidence_refs outside candidate evidence_refs")
        for ref in evidence_refs:
            evidence = evidence_map.get(ref)
            if not evidence:
                raise ModelOutputError(f"unknown evidence ref: {ref}")
            if evidence["source_id"] not in source_refs:
                raise ModelOutputError(
                    f"evidence {ref} source {evidence['source_id']} not cited in source_refs"
                )
        if proposed_code is not None:
            if proposed_code not in candidate["allowed_codes"]:
                raise ModelOutputError(
                    f"items[{index}].proposed_code is not an allowed code for the candidate"
                )
            expected_text = catalog.get(proposed_code)
            if not expected_text:
                raise ModelOutputError(f"items[{index}].proposed_code is absent from catalog")
            if proposed_text != expected_text:
                raise ModelOutputError(
                    f"items[{index}].proposed_text must equal catalog text for proposed_code"
                )
        elif proposed_text is not None:
            raise ModelOutputError(f"items[{index}].proposed_text requires proposed_code")
        for field, text in (
            ("summary", summary),
            ("finding", finding),
            ("proposed_action", proposed_action),
            ("rationale", rationale),
        ):
            _check_numbers(text, allowed_text, field)
        selected_ids.append(diff_id)
        selected_priorities.append(priority)

    if selected_priorities != sorted(selected_priorities, reverse=True):
        raise ModelOutputError("items must be sorted by priority descending")
    missing_critical = critical.difference(selected_ids)
    if missing_critical:
        raise ModelOutputError(f"critical differences omitted: {sorted(missing_critical)}")

    return {
        "summary": summary,
        "stance": stance,
        "focus_refs": focus_refs,
        "items": items,
    }


def model_config() -> dict[str, str]:
    from medical_record_qc.domain.ai_settings import effective_config

    config = effective_config()
    base_url = config["base_url"].strip()
    model = config["model"].strip()
    api_key = config["api_key"].strip()
    if not base_url or not model:
        raise ModelConfigError("LLM_BASE_URL and LLM_MODEL are required")
    timeout_raw = config["timeout"].strip()
    try:
        timeout = float(timeout_raw)
    except ValueError as exc:
        raise ModelConfigError("LLM_TIMEOUT must be a number") from exc
    if timeout <= 0:
        raise ModelConfigError("LLM_TIMEOUT must be > 0")
    return {
        "base_url": base_url,
        "model": model,
        "api_key": api_key,
        "timeout": str(timeout),
    }


def _endpoint(config: dict[str, str]) -> str:
    base = config["base_url"].rstrip("/")
    return base if base.endswith("/chat/completions") else f"{base}/chat/completions"


def _headers(config: dict[str, str]) -> dict[str, str]:
    headers = {"Content-Type": "application/json"}
    if config["api_key"]:
        headers["Authorization"] = f"Bearer {config['api_key']}"
    return headers


def chat_json(
    messages: list[dict[str, str]],
    *,
    retries: int = 1,
    config: dict[str, str] | None = None,
) -> dict[str, Any]:
    """One OpenAI-compatible JSON completion; only transport failures retry."""
    cfg = config or model_config()
    endpoint = _endpoint(cfg)
    payload = {
        "model": cfg["model"],
        "messages": messages,
        "temperature": 0,
        "response_format": {"type": "json_object"},
    }
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    attempt = 0
    while True:
        attempt += 1
        request = urllib.request.Request(
            endpoint, data=body, headers=_headers(cfg), method="POST"
        )
        try:
            with urllib.request.urlopen(request, timeout=float(cfg["timeout"])) as response:
                raw = response.read()
            break
        except urllib.error.HTTPError as exc:
            raise ModelCallError(f"model HTTP error: {exc.code}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            if attempt > retries:
                raise ModelCallError(f"model transport error: {exc}") from exc
            time.sleep(0.4)
    try:
        envelope = json.loads(raw.decode("utf-8"))
        content = envelope["choices"][0]["message"]["content"]
    except (json.JSONDecodeError, KeyError, IndexError, TypeError) as exc:
        raise ModelCallError("model response envelope is invalid") from exc
    if not isinstance(content, str):
        raise ModelCallError("model message content must be a JSON string")
    try:
        parsed = json.loads(content)
    except json.JSONDecodeError as exc:
        raise ModelCallError(f"model content is not valid JSON: {exc}") from exc
    if not isinstance(parsed, dict):
        raise ModelCallError("model content must be a JSON object")
    return parsed


def probe_model() -> dict[str, Any]:
    """Minimal live probe: configured, reachable, JSON-capable."""
    try:
        cfg = model_config()
    except ModelConfigError as exc:
        return {"status": "absent", "detail": str(exc)}
    try:
        result = chat_json(
            [
                {"role": "system", "content": "只输出 JSON 对象。"},
                {"role": "user", "content": '返回 {"ok": true}'},
            ],
            config=cfg,
        )
    except (ModelCallError, ModelOutputError) as exc:
        return {
            "status": "failed",
            "detail": f"{type(exc).__name__}: {exc}",
            "host": urlparse(_endpoint(cfg)).netloc,
            "model": cfg["model"],
        }
    return {
        "status": "ok",
        "host": urlparse(_endpoint(cfg)).netloc,
        "model": cfg["model"],
        "sample": sorted(result)[:4],
    }


PLANNER_SYSTEM = (
    "你是病案编码质控的规划器。每轮只输出一个 JSON 对象，且只有两种动作："
    '{"action":"tool","tool":"工具名","args":{...},"reason":"为何查它"} 或 '
    '{"action":"final","output":{summary,stance,focus_refs,items},"reason":"结论依据"}。'
    "必须先查证据再下结论：final 之前至少成功调用一次工具；最多 5 步。"
    "可用工具在每轮 tools 列表里；args 只能是指定键，不得编造。"
    "final 的 output 必须严格符合：summary≤500字；stance ∈ revise_candidates/"
    "query_evidence/mixed/insufficient_evidence；focus_refs 逐字覆盖 user_focus；"
    "items 3-5 项，每项含 diff_id（只能来自候选）、priority 1-5 整数（5 最优先）、"
    "severity low/medium/high、finding≤500字、proposed_action≤400字、"
    "proposed_code（候选 allowed_codes 或 null）、proposed_text（与目录文本一致或 null）、"
    "rationale≤500字、source_refs 与 evidence_refs 为候选子集且证据来源必须在 source_refs 中；"
    "必须覆盖 critical_diff_ids；按 priority 降序；"
    "文本中的数字必须逐字来自 hard_facts 或候选规则的 display，不得自行计算。"
    "不要输出 Markdown，不要输出额外键。"
)


def _trace_view(trace: list[dict[str, Any]]) -> list[dict[str, Any]]:
    view: list[dict[str, Any]] = []
    for item in trace[-4:]:
        observation = item.get("observation")
        text = json.dumps(observation, ensure_ascii=False, sort_keys=True) if observation else ""
        view.append(
            {
                "step": item.get("step"),
                "action": item.get("action"),
                "tool": item.get("tool"),
                "args": item.get("args"),
                "ok": item.get("ok"),
                "observation_sha256": item.get("observation_sha256"),
                "observation": text[:1600],
                "error": item.get("error", ""),
            }
        )
    return view


def planner_messages(draft: dict[str, Any], state: dict[str, Any]) -> list[dict[str, str]]:
    payload = {
        "step": state.get("step"),
        "tools": state.get("tools"),
        "previous": _trace_view(state.get("trace") or []),
        "task": draft["model_task"],
        "hard_facts": draft["hard_facts"],
        "candidates": draft["candidates"],
        "evidence": draft["evidence"],
        "critical_diff_ids": draft["critical_diff_ids"],
        "code_catalog": draft.get("code_catalog", {}),
    }
    return [
        {"role": "system", "content": PLANNER_SYSTEM},
        {
            "role": "user",
            "content": json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
        },
    ]


def _messages(draft: dict[str, Any]) -> list[dict[str, str]]:
    system = (
        "你是病案编码质控助手，只做编码证据一致性核对与修订候选整理，不提供临床诊断、"
        "治疗或报销建议。只允许从给定差异候选中选择事项；不能新增差异，不能改写编码、日期、"
        "住院天数、资源强度、规则或证据。正式结果必须由病案编码专业人员在授权数据范围内复核。"
        "输出严格 JSON：summary（中文，500字以内）、stance（revise_candidates/query_evidence/"
        "mixed/insufficient_evidence）、focus_refs（必须逐字覆盖 user_focus 全部条目）、"
        "items（3-5项）。每项必须含 diff_id、priority（1-5整数，5最优先）、severity"
        "（low/medium/high）、finding（500字以内）、proposed_action（400字以内）、"
        "proposed_code（候选 allowed_codes 中的代码或 null）、proposed_text（与目录文本一致或 "
        "null）、rationale（500字以内）、source_refs（候选 source_ids 的非空子集）、"
        "evidence_refs（候选 evidence_refs 的非空子集，且证据来源必须出现在 source_refs）。"
        "必须覆盖 critical_diff_ids，按 priority 从高到低排序。文本引用数字时必须逐字使用"
        "hard_facts 或候选规则中的 display，不得自行计算或编造。"
        "只输出 JSON，不要 Markdown。"
    )
    user_payload = {
        "task": draft["model_task"],
        "artifact_kind": draft["artifact_kind"],
        "hard_facts": draft["hard_facts"],
        "candidates": draft["candidates"],
        "evidence": draft["evidence"],
        "critical_diff_ids": draft["critical_diff_ids"],
        "code_catalog": draft.get("code_catalog", {}),
        "instructions": draft["notice"],
    }
    return [
        {"role": "system", "content": system},
        {
            "role": "user",
            "content": json.dumps(user_payload, ensure_ascii=False, separators=(",", ":")),
        },
    ]


def base_request_sha256(draft: dict[str, Any], model: str) -> str:
    """Reproduce the base model request hash from draft and model name."""
    payload = {
        "model": model,
        "messages": _messages(draft),
        "temperature": 0,
        "response_format": {"type": "json_object"},
    }
    return sha256_value(payload)


def run_model(draft: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    config = model_config()
    base = config["base_url"].rstrip("/")
    endpoint = base if base.endswith("/chat/completions") else f"{base}/chat/completions"
    payload = {
        "model": config["model"],
        "messages": _messages(draft),
        "temperature": 0,
        "response_format": {"type": "json_object"},
    }
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if config["api_key"]:
        headers["Authorization"] = f"Bearer {config['api_key']}"
    request = urllib.request.Request(endpoint, data=body, headers=headers, method="POST")
    run_id = str(uuid.uuid4())
    started = time.monotonic()
    try:
        with urllib.request.urlopen(request, timeout=float(config["timeout"])) as response:
            raw = response.read()
    except urllib.error.HTTPError as exc:
        raise ModelCallError(f"model HTTP error: {exc.code}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ModelCallError(f"model transport error: {exc}") from exc
    elapsed_ms = int((time.monotonic() - started) * 1000)
    try:
        envelope = json.loads(raw.decode("utf-8"))
        content = envelope["choices"][0]["message"]["content"]
    except (json.JSONDecodeError, KeyError, IndexError, TypeError) as exc:
        raise ModelCallError("model response envelope is invalid") from exc
    if not isinstance(content, str):
        raise ModelCallError("model message content must be a JSON string")
    try:
        parsed = json.loads(content)
    except json.JSONDecodeError as exc:
        raise ModelOutputError(f"model content is not valid JSON: {exc}") from exc
    review = validate_model_output(parsed, draft)
    model_run = {
        "run_id": run_id,
        "provider": "openai-compatible",
        "model": config["model"],
        "host": urlparse(endpoint).netloc,
        "endpoint_path": urlparse(endpoint).path,
        "temperature": 0,
        "response_format": "json_object",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "elapsed_ms": elapsed_ms,
        "request_sha256": sha256_value(payload),
        "output_sha256": sha256_value(review),
        "status": "validated",
    }
    return review, model_run
