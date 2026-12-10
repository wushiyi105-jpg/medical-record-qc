"""Model gate and synthetic HTTP tests for medical_record_qc."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from conftest import fresh_output, sample

from medical_record_qc.domain.analysis import build_draft
from medical_record_qc.domain.model import (
    ModelCallError,
    ModelConfigError,
    ModelOutputError,
    run_model,
    validate_model_output,
)


def draft():
    return build_draft(sample())


def test_synthetic_fixture_matches_example_output() -> None:
    example = Path(__file__).resolve().parents[1] / "examples" / "synthetic-model-output.json"
    assert json.loads(example.read_text(encoding="utf-8")) == output()


def output():
    return fresh_output()


def test_valid_model_output_passes() -> None:
    checked = validate_model_output(output(), draft())
    assert checked["stance"] == "mixed"
    assert len(checked["items"]) == 5


def test_exact_keys_are_required() -> None:
    bad = output()
    bad["extra"] = True
    with pytest.raises(ModelOutputError, match="keys"):
        validate_model_output(bad, draft())


def test_invalid_stance_is_rejected() -> None:
    bad = output()
    bad["stance"] = "accept"
    with pytest.raises(ModelOutputError, match="invalid stance"):
        validate_model_output(bad, draft())


def test_items_must_be_three_to_five() -> None:
    bad = output()
    bad["items"] = bad["items"][:2]
    with pytest.raises(ModelOutputError, match="3-5"):
        validate_model_output(bad, draft())


def test_unknown_diff_id_is_rejected() -> None:
    bad = output()
    bad["items"][0]["diff_id"] = "UNKNOWN"
    with pytest.raises(ModelOutputError, match="unknown or untriggered"):
        validate_model_output(bad, draft())


def test_duplicate_diff_id_is_rejected() -> None:
    bad = output()
    bad["items"][1]["diff_id"] = bad["items"][0]["diff_id"]
    with pytest.raises(ModelOutputError, match="duplicate diff_id"):
        validate_model_output(bad, draft())


def test_priority_must_be_integer() -> None:
    bad = output()
    bad["items"][0]["priority"] = True
    with pytest.raises(ModelOutputError, match="integer 1-5"):
        validate_model_output(bad, draft())


def test_priority_must_be_in_range() -> None:
    bad = output()
    bad["items"][0]["priority"] = 0
    with pytest.raises(ModelOutputError, match="integer 1-5"):
        validate_model_output(bad, draft())


def test_priorities_must_descend() -> None:
    bad = output()
    bad["items"][0]["priority"] = 1
    bad["items"][1]["priority"] = 5
    with pytest.raises(ModelOutputError, match="priority descending"):
        validate_model_output(bad, draft())


def test_critical_differences_must_be_covered() -> None:
    bad = output()
    bad["items"] = [item for item in bad["items"] if item["diff_id"] != "SPECIFICITY_GAP"]
    with pytest.raises(ModelOutputError, match="critical"):
        validate_model_output(bad, draft())


def test_source_refs_must_be_candidate_subset() -> None:
    bad = output()
    bad["items"][0]["source_refs"] = ["S1", "S9"]
    with pytest.raises(ModelOutputError, match="source_refs outside"):
        validate_model_output(bad, draft())


def test_evidence_refs_must_be_candidate_subset() -> None:
    bad = output()
    bad["items"][0]["evidence_refs"] = ["E3"]
    with pytest.raises(ModelOutputError, match="evidence_refs outside"):
        validate_model_output(bad, draft())


def test_evidence_source_must_be_in_source_refs() -> None:
    bad = output()
    bad["items"][0]["source_refs"] = ["S2", "S3"]
    with pytest.raises(ModelOutputError, match="not cited"):
        validate_model_output(bad, draft())


def test_proposed_code_must_be_allowed() -> None:
    bad = output()
    bad["items"][1]["proposed_code"] = "J18.1"
    with pytest.raises(ModelOutputError, match="allowed code"):
        validate_model_output(bad, draft())


def test_proposed_text_must_match_catalog() -> None:
    bad = output()
    bad["items"][0]["proposed_text"] = "肺炎"
    with pytest.raises(ModelOutputError, match="catalog text"):
        validate_model_output(bad, draft())


def test_proposed_text_requires_code() -> None:
    bad = output()
    bad["items"][1]["proposed_text"] = "测试"
    with pytest.raises(ModelOutputError, match="requires proposed_code"):
        validate_model_output(bad, draft())


def test_focus_refs_must_cover_all_focus() -> None:
    bad = output()
    bad["focus_refs"] = ["主诊断编码依据"]
    with pytest.raises(ModelOutputError, match="focus_refs"):
        validate_model_output(bad, draft())


def test_unfounded_number_is_rejected() -> None:
    bad = output()
    bad["items"][0]["finding"] = "住院天数相差 42 天。"
    with pytest.raises(ModelOutputError, match="number not present"):
        validate_model_output(bad, draft())


def test_summary_length_is_bounded() -> None:
    bad = output()
    bad["summary"] = "字" * 501
    with pytest.raises(ModelOutputError, match="exceeds"):
        validate_model_output(bad, draft())


def test_severity_is_bounded() -> None:
    bad = output()
    bad["items"][0]["severity"] = "critical"
    with pytest.raises(ModelOutputError, match="invalid severity"):
        validate_model_output(bad, draft())


def test_run_model_returns_validated_run(
    model_server: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    review, model_run = run_model(draft())
    assert review["stance"] == "mixed"
    assert model_run["status"] == "validated"
    assert len(model_run["request_sha256"]) == 64
    assert len(model_run["output_sha256"]) == 64
    assert model_server.requests  # type: ignore[attr-defined]
    request = model_server.requests[0]  # type: ignore[attr-defined]
    user_payload = request["messages"][1]["content"]
    assert "SPECIFICITY_GAP" in user_payload
    assert "code_catalog" in user_payload


def test_run_model_rejects_invalid_output(
    model_server: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    model_server.output["items"][0]["priority"] = 99  # type: ignore[attr-defined]
    with pytest.raises(ModelOutputError, match="priority"):
        run_model(draft())


def test_run_model_transport_failure(model_server: object, monkeypatch: pytest.MonkeyPatch) -> None:
    model_server.fail_status = 500  # type: ignore[attr-defined]
    with pytest.raises(ModelCallError, match="HTTP error"):
        run_model(draft())


def test_absent_model_config_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LLM_BASE_URL", raising=False)
    monkeypatch.delenv("LLM_MODEL", raising=False)
    with pytest.raises(ModelConfigError, match="required"):
        run_model(draft())


def test_invalid_timeout_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_BASE_URL", "http://127.0.0.1:1/v1")
    monkeypatch.setenv("LLM_MODEL", "x")
    monkeypatch.setenv("LLM_TIMEOUT", "not-a-number")
    with pytest.raises(ModelConfigError, match="number"):
        run_model(draft())


def test_output_is_deep_copy_independent() -> None:
    first = output()
    second = copy.deepcopy(first)
    second["items"][0]["finding"] = "changed"
    assert first["items"][0]["finding"] != second["items"][0]["finding"]
