"""Actual confirmation and fixed-input dual-output evidence for medical_record_qc."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import threading
from contextlib import contextmanager
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest
from conftest import (
    _Handler,
    fresh_output,
    fresh_output_b,
    fresh_recovery_output,
    sample,
)
from fastapi.testclient import TestClient

from medical_record_qc.domain.ai_settings import clear_key, effective_config, save_settings
from medical_record_qc.domain.engine import (
    confirm_bundle,
    export_json,
    export_markdown,
    run_agent_review,
)
from medical_record_qc.domain.store import ReviewStore
from medical_record_qc.iface.web import app


def _sha_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _write(path: Path, content: str) -> dict[str, str]:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    encoded = content.encode("utf-8")
    return {"path": str(path), "sha256": _sha_bytes(encoded), "bytes": str(len(encoded))}


@pytest.fixture
def evidence_dir() -> Path:
    path = Path(os.getenv("MEDICAL_RECORD_QC_EVIDENCE_DIR", "test-evidence"))
    path.mkdir(parents=True, exist_ok=True)
    return path


def _run_with(model_server, output):
    start_request = len(model_server.requests)
    start_reply = len(model_server.replies)
    model_server.responses = [
        {"action": "tool", "tool": "case_profile", "args": {}, "reason": "先看病案与关注点"},
        {"action": "tool", "tool": "diagnosis_detail", "args": {"seq": 1}, "reason": "查主诊断"},
        {"action": "final", "output": output, "reason": "依据可核编码事实写修订单"},
    ]
    bundle = run_agent_review(sample())
    record = confirm_bundle(bundle, ReviewStore())
    return bundle, record, {
        "requests": model_server.requests[start_request:],
        "replies": model_server.replies[start_reply:],
        "auth_headers": model_server.auth_headers[start_request:],
    }


def test_same_input_dual_final_artifacts(model_server, db, evidence_dir):
    bundle_a, record_a, exchange_a = _run_with(model_server, fresh_output())
    bundle_b, record_b, exchange_b = _run_with(model_server, fresh_output_b())
    assert record_a["input_sha256"] == record_b["input_sha256"]
    assert record_a["model_output_sha256"] != record_b["model_output_sha256"]
    assert record_a["review_id"] != record_b["review_id"]
    assert len(record_a["selected_diff_ids"]) == 5
    assert len(record_b["selected_diff_ids"]) == 4
    assert record_a["model_run"]["decisions"] == 3
    assert record_b["model_run"]["decisions"] == 3
    assert len(exchange_a["requests"]) == 3
    assert len(exchange_b["requests"]) == 3

    client = TestClient(app)
    records = {}
    for label, record, bundle, exchange in (
        ("a", record_a, bundle_a, exchange_a),
        ("b", record_b, bundle_b, exchange_b),
    ):
        review_id = record["review_id"]
        actual_json = client.get(f"/download/{review_id}.json")
        actual_md = client.get(f"/download/{review_id}.md")
        assert actual_json.status_code == 200
        assert actual_md.status_code == 200
        assert actual_json.content.decode("utf-8") == export_json(record)
        assert actual_md.content.decode("utf-8") == export_markdown(record)
        records[f"record-{label}.json"] = _write(
            evidence_dir / f"medical-record-qc-record-{label}.json", export_json(record)
        )
        records[f"review-{label}.md"] = _write(
            evidence_dir / f"medical-record-qc-review-{label}.md", export_markdown(record)
        )
        records[f"plan-{label}.json"] = _write(
            evidence_dir / f"medical-record-qc-plan-{label}.json",
            json.dumps(bundle["plan"], ensure_ascii=False, indent=2) + "\n",
        )
        records[f"exchange-{label}.json"] = _write(
            evidence_dir / f"medical-record-qc-exchange-{label}.json",
            json.dumps(exchange, ensure_ascii=False, indent=2) + "\n",
        )
        records[f"download-json-{label}.sha256"] = _write(
            evidence_dir / f"download-json-{label}.sha256",
            _sha_bytes(actual_json.content) + "\n",
        )
        records[f"download-md-{label}.sha256"] = _write(
            evidence_dir / f"download-md-{label}.sha256",
            _sha_bytes(actual_md.content) + "\n",
        )
    manifest = {
        "task_id": "next40-05-medical-record-qc-fix-9bcd4b5-20261214",
        "case_id": record_a["case_id"],
        "input_sha256": record_a["input_sha256"],
        "hard_facts_sha256": record_a["hard_facts_sha256"],
        "record_a": {
            "review_id": record_a["review_id"],
            "output_sha256": record_a["model_output_sha256"],
            "selected_count": len(record_a["selected_diff_ids"]),
        },
        "record_b": {
            "review_id": record_b["review_id"],
            "output_sha256": record_b["model_output_sha256"],
            "selected_count": len(record_b["selected_diff_ids"]),
        },
        "same_input": record_a["input_sha256"] == record_b["input_sha256"],
        "different_outputs": record_a["model_output_sha256"] != record_b["model_output_sha256"],
        "files": records,
    }
    _write(
        evidence_dir / "medical-record-qc-manifest.json",
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
    )


def test_tool_error_recovery_is_archived(db, evidence_dir):
    steps = [
        {"action": "tool", "tool": "metric_lookup", "args": {"key": "nope"}, "reason": "查错指标"},
        {"action": "tool", "tool": "case_profile", "args": {}, "reason": "改查病案概览"},
        {"action": "final", "output": fresh_recovery_output(), "reason": "依据可核事实恢复"},
    ]
    bundle = run_agent_review(sample(), lambda state, trace: steps.pop(0))
    record = confirm_bundle(bundle, ReviewStore())
    assert record["status"] == "confirmed"
    assert record["plan"]["trace"][0]["ok"] is False
    assert record["plan"]["trace"][0]["error"].startswith("ToolArgumentError")
    assert record["plan"]["trace"][1]["ok"] is True
    client = TestClient(app)
    actual_json = client.get(f"/download/{record['review_id']}.json")
    actual_md = client.get(f"/download/{record['review_id']}.md")
    assert actual_json.status_code == 200
    assert actual_md.status_code == 200
    files = {
        "record": _write(
            evidence_dir / "medical-record-qc-recovery-record.json", export_json(record)
        ),
        "plan": _write(
            evidence_dir / "medical-record-qc-recovery-plan.json",
            json.dumps(bundle["plan"], ensure_ascii=False, indent=2) + "\n",
        ),
        "review": _write(
            evidence_dir / "medical-record-qc-recovery-review.md", export_markdown(record)
        ),
    }
    _write(
        evidence_dir / "medical-record-qc-recovery.json",
        json.dumps(
            {
                "task_id": "next40-05-medical-record-qc-fix-9bcd4b5-20261214",
                "case_id": record["case_id"],
                "review_id": record["review_id"],
                "input_sha256": record["input_sha256"],
                "error_step": record["plan"]["trace"][0],
                "recovery_step": record["plan"]["trace"][1],
                "download_json_sha256": _sha_bytes(actual_json.content),
                "download_markdown_sha256": _sha_bytes(actual_md.content),
                "files": files,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
    )


@contextmanager
def _endpoint(output):
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    server.requests = []
    server.auth_headers = []
    server.replies = []
    server.output = output
    server.responses = []
    server.fail_status = 0
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_settings_page_and_business_use_live_effective_config(db, monkeypatch):
    for name in ("LLM_BASE_URL", "LLM_MODEL", "LLM_API_KEY", "LLM_TIMEOUT"):
        monkeypatch.delenv(name, raising=False)
    with _endpoint(fresh_output()) as endpoint_a, _endpoint(fresh_output_b()) as endpoint_b:
        client = TestClient(app)
        page = client.get("/settings/ai")
        assert page.status_code == 200
        assert "生效配置" in page.text

        saved_a = client.post(
            "/api/settings",
            json={
                "base_url": f"http://127.0.0.1:{endpoint_a.server_port}/v1",
                "model": "synthetic-a",
                "api_key": "key-a",
            },
        ).json()
        assert saved_a["source"] == "app"
        assert saved_a["effective_model"] == "synthetic-a"
        endpoint_a.responses = [
            {"action": "tool", "tool": "case_profile", "args": {}, "reason": "先看"},
            {"action": "final", "output": fresh_output(), "reason": "结论A"},
        ]
        response_a = client.post("/api/agent", json=sample())
        assert response_a.status_code == 200
        assert endpoint_a.auth_headers[-1] == "Bearer key-a"

        saved_b = client.post(
            "/api/settings",
            json={
                "base_url": f"http://127.0.0.1:{endpoint_b.server_port}/v1",
                "model": "synthetic-b",
                "api_key": "key-b",
            },
        ).json()
        assert saved_b["effective_model"] == "synthetic-b"
        endpoint_b.responses = [
            {"action": "tool", "tool": "case_profile", "args": {}, "reason": "先看"},
            {"action": "final", "output": fresh_output_b(), "reason": "结论B"},
        ]
        response_b = client.post("/api/agent", json=sample())
        assert response_b.status_code == 200
        assert endpoint_b.auth_headers[-1] == "Bearer key-b"

        cleared = client.post("/api/settings/clear").json()
        assert cleared["has_key"] is False
        assert cleared["effective_model"] == "synthetic-b"
        endpoint_b.responses = [
            {"action": "tool", "tool": "case_profile", "args": {}, "reason": "再查"},
            {"action": "final", "output": fresh_output_b(), "reason": "结论B2"},
        ]
        response_after_clear = client.post("/api/agent", json=sample())
        assert response_after_clear.status_code == 200
        assert endpoint_b.auth_headers[-1] == ""
        assert client.get("/settings/ai").status_code == 200


def test_external_env_wins_and_clear_key_does_not_mutate_it(db, monkeypatch):
    monkeypatch.setenv("LLM_BASE_URL", "http://env.example/v1")
    monkeypatch.setenv("LLM_MODEL", "env-model")
    monkeypatch.setenv("LLM_API_KEY", "env-key")
    save_settings("http://app.example/v1", "app-model", "app-key")
    effective = effective_config()
    assert effective["base_url"] == "http://env.example/v1"
    assert effective["model"] == "env-model"
    assert effective["api_key"] == "env-key"
    assert effective["source"] == "env"
    assert set(effective["env_fields"]) == {"LLM_BASE_URL", "LLM_MODEL", "LLM_API_KEY"}
    clear_key()
    after_clear = effective_config()
    assert after_clear["api_key"] == "env-key"
    assert after_clear["base_url_source"] == "env"


def test_store_migrates_legacy_input_only_unique_key(tmp_path, monkeypatch):
    legacy = tmp_path / "legacy.db"
    record = {
        "review_id": "legacy-review",
        "case_id": "legacy-case",
        "input_sha256": "legacy-input",
        "model_output_sha256": "legacy-output",
        "created_at": "2026-12-14T00:00:00+00:00",
    }
    payload = json.dumps(record, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    with sqlite3.connect(legacy) as conn:
        conn.execute(
            """
            CREATE TABLE reviews (
                review_id TEXT PRIMARY KEY,
                case_id TEXT NOT NULL,
                input_sha256 TEXT NOT NULL,
                record_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(case_id, input_sha256)
            )
            """
        )
        conn.execute(
            "INSERT INTO reviews (review_id, case_id, input_sha256, record_json, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (
                record["review_id"],
                record["case_id"],
                record["input_sha256"],
                payload,
                record["created_at"],
            ),
        )
    monkeypatch.setenv("MEDICAL_RECORD_QC_DB", str(legacy))
    ReviewStore()
    with sqlite3.connect(legacy) as conn:
        sql = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'reviews'"
        ).fetchone()[0]
        assert "output_sha256" in sql
        count = conn.execute("SELECT COUNT(*) FROM reviews").fetchone()[0]
        assert count == 1

