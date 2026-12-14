"""Stage C tests: read-only tools, tool-or-final plan, confirm gates and pages."""

from __future__ import annotations

import copy
import hashlib
import json

import pytest
from conftest import fresh_output, sample
from fastapi.testclient import TestClient

from medical_record_qc.domain.engine import (
    ConfirmError,
    build_draft,
    confirm_bundle,
    run_agent_review,
)
from medical_record_qc.domain.model import ModelOutputError, probe_model
from medical_record_qc.domain.plan import PlanError, PlanStepLimitError, run_plan
from medical_record_qc.domain.store import ReviewStore
from medical_record_qc.domain.tools import ToolArgumentError, ToolNotFoundError, ToolRegistry
from medical_record_qc.iface.web import app


@pytest.fixture
def case() -> dict:
    return sample()


@pytest.fixture
def draft(case: dict) -> dict:
    return build_draft(case)


def test_tool_registry_lists_eight_read_only_tools(draft, case):
    registry = ToolRegistry(draft, case)
    assert len(registry.names) == 8
    profile = registry.call("case_profile", {})
    assert profile["observation"]["case_id"] == draft["case_id"]
    assert profile["observation_sha256"]
    diagnosis = registry.call("diagnosis_detail", {"seq": 1})
    assert diagnosis["observation"]["code"] == "J18.9"
    home = registry.call("home_page_detail", {})
    assert home["observation"]["main_diag_code"] == "J18.1"
    code = registry.call("code_lookup", {"code": "J18.1"})
    assert "左下叶" in " ".join(code["observation"]["includes"])


def test_tool_registry_rejects_unknown_and_bad_args(draft, case):
    registry = ToolRegistry(draft, case)
    with pytest.raises(ToolNotFoundError):
        registry.call("drop_table", {})
    with pytest.raises(ToolArgumentError):
        registry.call("metric_lookup", {})
    with pytest.raises(ToolArgumentError):
        registry.call("metric_lookup", {"key": "main_diagnosis", "extra": "x"})
    with pytest.raises(ToolArgumentError):
        registry.call("metric_lookup", {"key": 42})
    with pytest.raises(ToolArgumentError):
        registry.call("candidate_detail", {"diff_id": "NOT_TRIGGERED"})
    with pytest.raises(ToolArgumentError):
        registry.call("evidence_lookup", {"ref": "E9"})
    with pytest.raises(ToolArgumentError):
        registry.call("diagnosis_detail", {"seq": 9})
    with pytest.raises(ToolArgumentError):
        registry.call("rule_lookup", {"rule_id": "R-NOPE"})


def test_plan_requires_tool_before_final(draft, case):
    steps = [{"action": "final", "output": fresh_output(), "reason": "直接下结论"}]
    with pytest.raises(PlanError):
        run_plan(draft, case, lambda state, trace: steps.pop(0))


def test_plan_enforces_step_limit(draft, case):
    calls = {"n": 0}

    def decide(state, trace):
        calls["n"] += 1
        return {"action": "tool", "tool": "case_profile", "args": {}, "reason": "再查一次"}

    with pytest.raises(PlanStepLimitError):
        run_plan(draft, case, decide)
    assert calls["n"] == 5


def test_plan_records_failed_tool_then_recovers(draft, case):
    steps = [
        {"action": "tool", "tool": "metric_lookup", "args": {"key": "nope"}, "reason": "查错键"},
        {"action": "tool", "tool": "home_page_detail", "args": {}, "reason": "查首页"},
        {"action": "final", "output": fresh_output(), "reason": "依据首页与目录"},
    ]
    review, trace = run_plan(draft, case, lambda state, trace: steps.pop(0))
    assert review["stance"] == "mixed"
    assert [item["ok"] for item in trace] == [False, True, True]
    assert trace[0]["error"].startswith("ToolArgumentError")
    assert trace[1]["observation_sha256"]


def test_plan_rejects_unknown_difference_in_final(draft, case):
    bad = fresh_output()
    bad["items"][0]["diff_id"] = "MADE_UP"
    steps = [
        {
            "action": "tool",
            "tool": "candidate_detail",
            "args": {"diff_id": "SPECIFICITY_GAP"},
            "reason": "查差异",
        },
        {"action": "final", "output": bad, "reason": "结论"},
    ]
    with pytest.raises(PlanError):
        run_plan(draft, case, lambda state, trace: steps.pop(0))


def test_run_agent_bundle_carries_plan_and_capabilities(case, model_server, db):
    steps = [
        {"action": "tool", "tool": "case_profile", "args": {}, "reason": "先看病案与关注点"},
        {"action": "tool", "tool": "diagnosis_detail", "args": {"seq": 1}, "reason": "查主诊断"},
        {
            "action": "tool",
            "tool": "candidate_detail",
            "args": {"diff_id": "SPECIFICITY_GAP"},
            "reason": "查特异性差异规则",
        },
        {"action": "final", "output": fresh_output(), "reason": "依据三步观测写修订单"},
    ]
    bundle = run_agent_review(case, lambda state, trace: steps.pop(0))
    assert bundle["stage"] == "agent"
    assert bundle["bundle_version"] == "0.3"
    assert bundle["plan"]["summary"]["step_count"] == 4
    assert bundle["plan"]["summary"]["tool_calls"] == 3
    assert set(bundle["capabilities"]) == {"judgement", "explanation", "generation", "planning"}
    assert bundle["capabilities"]["generation"]["codes"] == ["J18.1"]
    assert bundle["explanation"].startswith("step 1: case_profile ok")
    record = confirm_bundle(copy.deepcopy(bundle), ReviewStore())
    assert record["stage"] == "agent"
    assert record["plan"]["summary"]["output_sha256"] == record["model_output_sha256"]
    assert record["capabilities"]["planning"]["step_limit"] == 5


def test_confirm_rejects_tampered_agent_review(case, model_server, db):
    steps = [
        {"action": "tool", "tool": "case_profile", "args": {}, "reason": "先看"},
        {"action": "final", "output": fresh_output(), "reason": "结论"},
    ]
    bundle = run_agent_review(case, lambda state, trace: steps.pop(0))
    bundle["review"]["summary"] = bundle["review"]["summary"] + " 变更"
    with pytest.raises(ConfirmError):
        confirm_bundle(copy.deepcopy(bundle), ReviewStore())


def test_confirm_rejects_plan_without_observation(case, model_server, db):
    steps = [
        {"action": "tool", "tool": "case_profile", "args": {}, "reason": "先看"},
        {"action": "final", "output": fresh_output(), "reason": "结论"},
    ]
    bundle = run_agent_review(case, lambda state, trace: steps.pop(0))
    bundle["plan"]["trace"][0]["observation_sha256"] = ""
    with pytest.raises(ConfirmError):
        confirm_bundle(copy.deepcopy(bundle), ReviewStore())


def _observation_digest(observation: dict) -> str:
    payload = json.dumps(
        {key: value for key, value in observation.items() if key != "observation_sha256"},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _two_step_bundle(case):
    steps = [
        {"action": "tool", "tool": "case_profile", "args": {}, "reason": "先看"},
        {"action": "final", "output": fresh_output(), "reason": "结论"},
    ]
    return run_agent_review(case, lambda state, trace: steps.pop(0))


def test_confirm_rejects_rehashed_fake_observation(case, model_server, db):
    bundle = _two_step_bundle(case)
    fake = dict(bundle["plan"]["trace"][0]["observation"])
    fake["case_id"] = "FAKE-CASE"
    bundle["plan"]["trace"][0]["observation"] = fake
    bundle["plan"]["trace"][0]["observation_sha256"] = _observation_digest(fake)
    with pytest.raises(ConfirmError) as error:
        confirm_bundle(copy.deepcopy(bundle), ReviewStore())
    assert "replay" in str(error.value)


def test_confirm_rejects_derived_summary_or_explanation(case, model_server, db):
    for field, value in (
        ("summary", {"step_count": 1}),
        ("explanation", "step 1: final"),
    ):
        bundle = _two_step_bundle(case)
        if field == "summary":
            bundle["plan"]["summary"] = value
        else:
            bundle["explanation"] = value
        with pytest.raises(ConfirmError):
            confirm_bundle(copy.deepcopy(bundle), ReviewStore())


def test_confirm_rejects_agent_relabelled_as_base(case, model_server, db):
    bundle = _two_step_bundle(case)
    bundle["stage"] = "base"
    bundle["bundle_version"] = "0.2"
    with pytest.raises(ConfirmError) as error:
        confirm_bundle(copy.deepcopy(bundle), ReviewStore())
    assert "base bundle must not carry" in str(error.value)


def test_confirm_rejects_agent_request_hash_or_decision_count(case, model_server, db):
    bundle = _two_step_bundle(case)
    bundle["model_run"]["decisions"] = 99
    with pytest.raises(ConfirmError) as error:
        confirm_bundle(copy.deepcopy(bundle), ReviewStore())
    assert "decisions" in str(error.value)

    bundle = _two_step_bundle(case)
    bundle["model_run"]["request_sha256"] = "0" * 64
    with pytest.raises(ConfirmError) as error:
        confirm_bundle(copy.deepcopy(bundle), ReviewStore())
    assert "request_sha256" in str(error.value)


def test_http_agent_confirm_and_pages(case, model_server, db):
    model_server.responses = [  # type: ignore[attr-defined]
        {"action": "tool", "tool": "home_page_detail", "args": {}, "reason": "看首页"},
        {"action": "tool", "tool": "diagnosis_detail", "args": {"seq": 1}, "reason": "看主诊断"},
        {"action": "final", "output": fresh_output(), "reason": "依据首页与主诊断"},
    ]
    client = TestClient(app)
    assert client.get("/healthz").json()["status"] == "ok"
    for path in ("/", "/app", "/records", "/assistant", "/settings/ai", "/help"):
        assert client.get(path).status_code == 200, path
    assert client.get("/static/app.css").status_code == 200
    response = client.post("/api/agent", json=case)
    assert response.status_code == 200
    bundle = response.json()
    assert bundle["plan"]["summary"]["tool_calls"] == 2
    record = client.post("/api/confirm", json=bundle).json()
    assert record["status"] == "confirmed"
    detail = client.get(f"/records/{record['review_id']}")
    assert detail.status_code == 200
    assert "规划轨迹" in detail.text
    assert client.get(f"/download/{record['review_id']}.json").status_code == 200
    assert client.get(f"/download/{record['review_id']}.md").status_code == 200


def test_http_agent_rejects_bad_plan(case, model_server, db):
    model_server.responses = [  # type: ignore[attr-defined]
        {"action": "final", "output": fresh_output(), "reason": "不查直接写"},
    ]
    client = TestClient(app)
    response = client.post("/api/agent", json=case)
    assert response.status_code == 422


def test_settings_roundtrip_masks_key(db):
    client = TestClient(app)
    saved = client.post(
        "/api/settings",
        json={"base_url": "http://127.0.0.1:9/v1", "model": "synthetic", "api_key": "sk-test-1234"},
    )
    assert saved.status_code == 200
    assert saved.json()["key_masked"] == "••••1234"
    assert client.post("/api/settings/probe").status_code == 502
    cleared = client.post("/api/settings/clear").json()
    assert cleared["has_key"] is False
    assert cleared["key_masked"] == ""


def test_probe_model_ok(case, model_server):
    model_server.responses = [  # type: ignore[attr-defined]
        {"ok": True},
    ]
    result = probe_model()
    assert result["status"] == "ok"
    assert result["model"] == "synthetic-model"


def test_model_output_error_on_missing_critical(draft, case):
    output = fresh_output()
    output["items"] = [item for item in output["items"] if item["diff_id"] != "SPECIFICITY_GAP"]
    steps = [
        {
            "action": "tool",
            "tool": "candidate_detail",
            "args": {"diff_id": "SPECIFICITY_GAP"},
            "reason": "查关键差异",
        },
        {"action": "final", "output": output, "reason": "漏关键"},
    ]
    with pytest.raises(PlanError) as error:
        run_plan(draft, case, lambda state, trace: steps.pop(0))
    assert isinstance(error.value.__cause__, ModelOutputError)
