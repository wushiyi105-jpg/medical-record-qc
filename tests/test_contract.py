"""Contract and deterministic hard-fact tests for medical_record_qc."""

from __future__ import annotations

import copy

import pytest
from conftest import sample

from medical_record_qc.domain.analysis import (
    CaseValidationError,
    build_draft,
    canonical_payload,
    sha256_value,
    validate_case,
)


def test_sample_is_synthetic_and_deidentified() -> None:
    case = sample()
    assert case["case_id"] == "medical-record-qc-synthetic-001"
    assert case["synthetic"] is True
    assert case["record"]["deidentified"] is True
    assert case["record"]["synthetic"] is True
    assert "name" not in case["record"]


def test_sample_passes_validation() -> None:
    validate_case(sample())


def test_draft_is_facts_ready_and_digest_bound() -> None:
    draft = build_draft(sample())
    assert draft["status"] == "facts_ready"
    assert draft["artifact_kind"] == "编码差异修订单"
    assert len(draft["input_sha256"]) == 64
    assert len(draft["hard_facts_sha256"]) == 64
    assert draft["hard_facts"]["schema"] == "medical_record_qc.hard_facts.v1"


def test_candidate_count_and_critical_set() -> None:
    draft = build_draft(sample())
    assert draft["candidate_count"] == 8
    assert draft["critical_diff_ids"] == [
        "SPECIFICITY_GAP",
        "SEQUENCE_ORDER",
        "HOME_PAGE_DIAG_MISMATCH",
    ]


def test_main_diagnosis_and_specificity_are_computed() -> None:
    draft = build_draft(sample())
    derived = draft["hard_facts"]["derived"]
    assert derived["main_code"] == "J18.9"
    assert derived["best_specific_code"] == "J18.1"
    assert derived["best_specific_text"] == "左下叶肺炎"
    assert derived["main_code_supported"] is True


def test_los_and_section_facts_are_computed() -> None:
    draft = build_draft(sample())
    derived = draft["hard_facts"]["derived"]
    assert derived["computed_los_days"] == 7
    assert derived["reported_los_days"] == 6
    assert derived["los_delta"] == -1
    assert derived["missing_sections"] == ["出院小结"]
    assert derived["rules_after_discharge"] == ["R-LOS-01"]


def test_candidates_keep_sources_and_evidence_intersections() -> None:
    draft = build_draft(sample())
    source_ids = {item["id"] for item in draft["hard_facts"]["sources"]}
    evidence_refs = {item["ref"] for item in draft["evidence"]}
    for item in draft["candidates"]:
        assert item["source_ids"]
        assert set(item["source_ids"]).issubset(source_ids)
        assert item["evidence_refs"]
        assert set(item["evidence_refs"]).issubset(evidence_refs)


def test_missing_sources_is_rejected() -> None:
    case = sample()
    case["sources"] = []
    with pytest.raises(CaseValidationError, match="sources"):
        build_draft(case)


def test_identity_card_like_value_is_rejected() -> None:
    case = sample()
    case["record"]["evidence"][0]["text"] = "身份证 11010519491231002X"
    with pytest.raises(CaseValidationError, match="identity-card"):
        build_draft(case)


def test_direct_identifier_key_is_rejected() -> None:
    case = sample()
    case["record"]["name"] = "测试姓名"
    with pytest.raises(CaseValidationError, match="direct identifier"):
        build_draft(case)


def test_deidentified_false_is_rejected() -> None:
    case = sample()
    case["record"]["deidentified"] = False
    with pytest.raises(CaseValidationError, match="deidentified"):
        build_draft(case)


def test_two_main_diagnoses_are_rejected() -> None:
    case = sample()
    case["record"]["diagnoses"][1]["role"] = "main"
    with pytest.raises(CaseValidationError, match="exactly one main"):
        build_draft(case)


def test_duplicate_diagnosis_seq_is_rejected() -> None:
    case = sample()
    case["record"]["diagnoses"][1]["seq"] = 1
    with pytest.raises(CaseValidationError, match="duplicate diagnosis seq"):
        build_draft(case)


def test_code_must_be_in_catalog() -> None:
    case = sample()
    case["record"]["diagnoses"][0]["code"] = "J18.8"
    with pytest.raises(CaseValidationError, match="diagnosis catalog"):
        build_draft(case)


def test_procedure_date_must_be_in_stay() -> None:
    case = sample()
    case["record"]["procedures"][0]["performed_date"] = "2026-11-20"
    with pytest.raises(CaseValidationError, match="outside admission"):
        build_draft(case)


def test_unknown_evidence_reference_is_rejected() -> None:
    case = sample()
    case["record"]["evidence"][0]["source_id"] = "S9"
    with pytest.raises(CaseValidationError, match="unknown source"):
        build_draft(case)


def test_duplicate_evidence_id_is_rejected() -> None:
    case = sample()
    case["record"]["evidence"][1]["id"] = "E1"
    with pytest.raises(CaseValidationError, match="duplicate evidence id"):
        build_draft(case)


def test_invalid_code_format_is_rejected() -> None:
    case = sample()
    case["code_catalog"][0]["code"] = "NOT-A-CODE"
    with pytest.raises(CaseValidationError, match="invalid format"):
        build_draft(case)


def test_invalid_date_is_rejected() -> None:
    case = sample()
    case["record"]["admission_date"] = "2026/11/02"
    with pytest.raises(CaseValidationError, match="YYYY-MM-DD"):
        build_draft(case)


def test_duplicate_source_id_is_rejected() -> None:
    case = sample()
    case["sources"][1]["id"] = "S1"
    with pytest.raises(CaseValidationError, match="duplicate source id"):
        build_draft(case)


def test_rule_unknown_source_is_rejected() -> None:
    case = sample()
    case["coding_rules"][0]["source_id"] = "S9"
    with pytest.raises(CaseValidationError, match="unknown source"):
        build_draft(case)


def test_empty_focus_is_rejected() -> None:
    case = sample()
    case["user_focus"] = []
    with pytest.raises(CaseValidationError, match="user_focus"):
        build_draft(case)


def test_digest_is_stable_for_same_object() -> None:
    case = sample()
    assert canonical_payload(case) == canonical_payload(copy.deepcopy(case))
    assert sha256_value(case) == sha256_value(sample())


def test_no_direct_identifier_in_sample_text() -> None:
    case = sample()
    for evidence in case["record"]["evidence"]:
        assert "身份证" not in evidence["text"]
