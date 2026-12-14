"""End-to-end CLI and Web flows for medical_record_qc using a synthetic HTTP model."""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path

import pytest
from conftest import fresh_output, sample
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from medical_record_qc.iface.cli import app as cli_app
from medical_record_qc.iface.web import app as web_app

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_PATH = ROOT / "examples" / "medical-record-qc-case.json"


def test_cli_full_flow(
    model_server: object, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = tmp_path / "reviews.db"
    monkeypatch.setenv("MEDICAL_RECORD_QC_DB", str(db))
    runner = CliRunner()
    facts = tmp_path / "facts.json"
    bundle = tmp_path / "review.json"
    confirmed_path = tmp_path / "confirmed.json"
    md = tmp_path / "review.md"
    intake = runner.invoke(cli_app, ["intake", "--input", str(SAMPLE_PATH), "--out", str(facts)])
    assert intake.exit_code == 0, intake.output
    assert json.loads(facts.read_text(encoding="utf-8"))["status"] == "facts_ready"
    review = runner.invoke(cli_app, ["review", "--input", str(SAMPLE_PATH), "--out", str(bundle)])
    assert review.exit_code == 0, review.output
    assert json.loads(bundle.read_text(encoding="utf-8"))["status"] == "review_ready"
    confirmed = runner.invoke(
        cli_app,
        ["confirm", "--bundle", str(bundle), "--out", str(confirmed_path)],
    )
    assert confirmed.exit_code == 0, confirmed.output
    match = re.search(r"review_id=([0-9a-f-]{36})", confirmed.output)
    assert match, confirmed.output
    review_id = match.group(1)
    export = runner.invoke(
        cli_app,
        ["export", "--review-id", review_id, "--format", "md", "--out", str(md)],
    )
    assert export.exit_code == 0, export.output
    text = md.read_text(encoding="utf-8")
    assert "编码差异修订单" in text
    assert "模型判断" in text
    assert "SPECIFICITY_GAP" in text
    shown = runner.invoke(cli_app, ["show", "--review-id", review_id])
    assert shown.exit_code == 0
    shown_record = json.loads(shown.output)
    assert shown_record["status"] == "confirmed"
    assert shown_record["review_id"] == review_id


def test_cli_confirm_is_idempotent(
    model_server: object, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MEDICAL_RECORD_QC_DB", str(tmp_path / "reviews.db"))
    runner = CliRunner()
    bundle = tmp_path / "review.json"
    assert (
        runner.invoke(
            cli_app,
            ["review", "--input", str(SAMPLE_PATH), "--out", str(bundle)],
        ).exit_code
        == 0
    )
    first = runner.invoke(
        cli_app, ["confirm", "--bundle", str(bundle), "--out", str(tmp_path / "a.json")]
    )
    second = runner.invoke(
        cli_app, ["confirm", "--bundle", str(bundle), "--out", str(tmp_path / "b.json")]
    )
    assert first.exit_code == 0 and second.exit_code == 0
    first_id = re.search(r"review_id=([0-9a-f-]{36})", first.output)
    second_id = re.search(r"review_id=([0-9a-f-]{36})", second.output)
    assert first_id and second_id
    assert first_id.group(1) == second_id.group(1)


def test_cli_without_model_exits_3(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LLM_BASE_URL", raising=False)
    monkeypatch.delenv("LLM_MODEL", raising=False)
    result = CliRunner().invoke(
        cli_app,
        ["review", "--input", str(SAMPLE_PATH), "--out", str(tmp_path / "out.json")],
    )
    assert result.exit_code == 3, result.output


def test_cli_invalid_input_exits_2(tmp_path: Path) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text('{"case_id":"x"}', encoding="utf-8")
    result = CliRunner().invoke(
        cli_app, ["intake", "--input", str(bad), "--out", str(tmp_path / "draft.json")]
    )
    assert result.exit_code == 2, result.output


def test_cli_export_missing_record_exits_4(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MEDICAL_RECORD_QC_DB", str(tmp_path / "reviews.db"))
    result = CliRunner().invoke(
        cli_app,
        ["export", "--review-id", "missing", "--format", "json", "--out", str(tmp_path / "x.json")],
    )
    assert result.exit_code == 4, result.output


def test_web_flow_and_evidence_bundle(
    model_server: object, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = tmp_path / "reviews.db"
    evidence_path = tmp_path / "synthetic-http-evidence.json"
    monkeypatch.setenv("MEDICAL_RECORD_QC_DB", str(db))
    client = TestClient(web_app)
    home = client.get("/")
    assert home.status_code == 200
    assert "编码差异修订单" in home.text
    assert "/api/review" in home.text
    case = sample()
    intake = client.post("/api/intake", json=case)
    assert intake.status_code == 200
    draft = intake.json()
    review = client.post("/api/review", json=case)
    assert review.status_code == 200
    bundle = review.json()
    assert bundle["status"] == "review_ready"
    confirmed = client.post("/api/confirm", json=bundle)
    assert confirmed.status_code == 200
    record = confirmed.json()
    assert record["status"] == "confirmed"
    assert record["selected_diff_ids"] == [
        "SPECIFICITY_GAP",
        "SEQUENCE_ORDER",
        "HOME_PAGE_DIAG_MISMATCH",
        "PROCEDURE_EVIDENCE_GAP",
        "LOS_RECONCILIATION",
    ]
    assert client.get(f"/api/reviews/{record['review_id']}").status_code == 200
    json_response = client.get(f"/download/{record['review_id']}.json")
    md_response = client.get(f"/download/{record['review_id']}.md")
    assert json_response.status_code == 200
    assert md_response.status_code == 200
    assert "filename*=UTF-8''" in md_response.headers["content-disposition"]
    evidence = {
        "task_id": "next40-05-medical-record-qc-fix-9bcd4b5-20261214",
        "artifact_kind": record["artifact_kind"],
        "case_id": record["case_id"],
        "request": model_server.requests[0],  # type: ignore[attr-defined]
        "request_sha256": record["model_run"]["request_sha256"],
        "hard_facts_sha256": record["hard_facts_sha256"],
        "model_output_sha256": record["model_output_sha256"],
        "selected_diff_ids": record["selected_diff_ids"],
        "unselected_diff_ids": record["unselected_diff_ids"],
        "formal_object_id": record["review_id"],
        "formal_object_status": record["status"],
        "formal_object_sha256": hashlib.sha256(
            json.dumps(record, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode(
                "utf-8"
            )
        ).hexdigest(),
        "download_json_sha256": hashlib.sha256(json_response.content).hexdigest(),
        "download_markdown_sha256": hashlib.sha256(md_response.content).hexdigest(),
        "model_run": record["model_run"],
        "candidate_count": draft["candidate_count"],
        "critical_diff_ids": draft["critical_diff_ids"],
        "sources": record["sources"],
    }
    evidence_path.write_text(
        json.dumps(evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    target = os.getenv("MEDICAL_RECORD_QC_SYNTHETIC_EVIDENCE", "").strip()
    if target:
        Path(target).write_text(
            json.dumps(evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )


def test_web_home_and_model_status(
    model_server: object, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MEDICAL_RECORD_QC_DB", str(tmp_path / "reviews.db"))
    client = TestClient(web_app)
    status = client.get("/api/model-status")
    assert status.status_code == 200
    assert status.json()["status"] == "configured"
    assert client.get("/healthz").json()["status"] == "ok"
    sample_response = client.get("/api/sample")
    assert sample_response.status_code == 200
    assert sample_response.json()["record"]["deidentified"] is True


def test_web_model_absent_returns_503(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MEDICAL_RECORD_QC_DB", str(tmp_path / "reviews.db"))
    monkeypatch.delenv("LLM_BASE_URL", raising=False)
    monkeypatch.delenv("LLM_MODEL", raising=False)
    client = TestClient(web_app)
    response = client.post("/api/review", json=sample())
    assert response.status_code == 503
    assert "未配置" in response.json()["detail"] or "required" in response.json()["detail"]


def test_web_invalid_model_output_returns_422(
    model_server: object, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MEDICAL_RECORD_QC_DB", str(tmp_path / "reviews.db"))
    bad = fresh_output()
    bad["items"][0]["priority"] = 99
    model_server.output = bad  # type: ignore[attr-defined]
    response = TestClient(web_app).post("/api/review", json=sample())
    assert response.status_code == 422
    assert "priority" in response.json()["detail"]


def test_web_confirm_tampered_bundle_returns_422(
    model_server: object, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MEDICAL_RECORD_QC_DB", str(tmp_path / "reviews.db"))
    client = TestClient(web_app)
    bundle = client.post("/api/review", json=sample()).json()
    bundle["review"]["summary"] = "篡改摘要"
    response = client.post("/api/confirm", json=bundle)
    assert response.status_code == 422
    assert "hash" in response.json()["detail"]


def test_web_confirm_tampered_fact_returns_422(
    model_server: object, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MEDICAL_RECORD_QC_DB", str(tmp_path / "reviews.db"))
    client = TestClient(web_app)
    bundle = client.post("/api/review", json=sample()).json()
    bundle["case"]["record"]["documented_los_days"] = 9
    response = client.post("/api/confirm", json=bundle)
    assert response.status_code == 422
    assert "hash" in response.json()["detail"]


def test_web_intake_rejects_empty_sources(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MEDICAL_RECORD_QC_DB", str(tmp_path / "reviews.db"))
    case = sample()
    case["sources"] = []
    response = TestClient(web_app).post("/api/intake", json=case)
    assert response.status_code == 422
    assert "sources" in response.json()["detail"]


def test_web_missing_review_returns_404(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MEDICAL_RECORD_QC_DB", str(tmp_path / "reviews.db"))
    client = TestClient(web_app)
    assert client.get("/api/reviews/missing").status_code == 404
    assert client.get("/download/missing.json").status_code == 404
