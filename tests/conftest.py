"""Shared synthetic OpenAI-compatible HTTP endpoint for medical_record_qc tests."""

from __future__ import annotations

import copy
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_PATH = ROOT / "examples" / "medical-record-qc-case.json"


def sample() -> dict[str, Any]:
    return json.loads(SAMPLE_PATH.read_text(encoding="utf-8"))


def valid_model_output() -> dict[str, Any]:
    focus = ["主诊断编码依据", "修订候选是否需要编码员复核"]
    return {
        "summary": (
            "规则核对发现主诊断编码存在更具体证据，同时首页主诊断、住院天数、"
            "操作证据与规则适用版本存在差异；以下只提出待病案编码员复核的修订候选。"
        ),
        "stance": "mixed",
        "focus_refs": focus,
        "items": [
            {
                "diff_id": "SPECIFICITY_GAP",
                "priority": 5,
                "severity": "high",
                "finding": (
                    "主诊断编码 J18.9 的目录文本为肺炎，未特指，"
                    "入院记录和病程记录均明确左下叶肺炎，存在更具体编码 J18.1 的证据。"
                ),
                "proposed_action": (
                    "请编码员核对后，将主诊断编码候选由 J18.9 调整为 J18.1，并同步复核病案首页。"
                ),
                "proposed_code": "J18.1",
                "proposed_text": "左下叶肺炎",
                "rationale": (
                    "编码规则 R-SPEC-01 要求在证据支持时提出更具体编码候选，不替代编码员判断。"
                ),
                "source_refs": ["S1", "S2", "S3"],
                "evidence_refs": ["E1", "E2"],
            },
            {
                "diff_id": "SEQUENCE_ORDER",
                "priority": 4,
                "severity": "high",
                "finding": (
                    "主诊断资源强度为 2，其他诊断 E11.9 资源强度为 3 且入院时存在，"
                    "主诊断顺序需要复核。"
                ),
                "proposed_action": (
                    "请编码员核对主诊断选择和编码顺序，确认前保留规则事实，不直接改写诊断记录。"
                ),
                "proposed_code": None,
                "proposed_text": None,
                "rationale": "编码规则 R-SEQ-01 要求资源强度更高的其他诊断触发顺序复核。",
                "source_refs": ["S1", "S3"],
                "evidence_refs": ["E3"],
            },
            {
                "diff_id": "HOME_PAGE_DIAG_MISMATCH",
                "priority": 3,
                "severity": "medium",
                "finding": (
                    "首页主诊断填报 J18.1，病案主诊断记录为 J18.9，"
                    "首页与病案记录的诊断编码存在差异。"
                ),
                "proposed_action": (
                    "先由编码员确认最终主诊断编码，再同步病案首页；确认前保留差异并标记待复核。"
                ),
                "proposed_code": None,
                "proposed_text": None,
                "rationale": "编码规则 R-HOME-01 要求首页诊断与病案记录勾稽一致。",
                "source_refs": ["S1", "S3", "S4"],
                "evidence_refs": ["E5"],
            },
            {
                "diff_id": "PROCEDURE_EVIDENCE_GAP",
                "priority": 2,
                "severity": "medium",
                "finding": (
                    "操作编码 99.04 输血无手术记录证据，手术记录仅见配血医嘱，不能确认操作已发生。"
                ),
                "proposed_action": "先补手术记录或核对操作编码；证据完整前不得确认输血操作。",
                "proposed_code": None,
                "proposed_text": None,
                "rationale": "编码规则 R-PROC-01 要求操作编码有操作记录和有效诊断关联。",
                "source_refs": ["S1", "S3", "S4"],
                "evidence_refs": ["E4"],
            },
            {
                "diff_id": "LOS_RECONCILIATION",
                "priority": 1,
                "severity": "low",
                "finding": "按入院与出院日期核算住院天数为 7 天，首页填报 6 天，存在天数差异。",
                "proposed_action": "请核对日期边界后将首页住院天数修订候选改为 7 天。",
                "proposed_code": None,
                "proposed_text": None,
                "rationale": "编码规则 R-LOS-01 要求住院天数与出入院日期及首页填报勾稽一致。",
                "source_refs": ["S1", "S4"],
                "evidence_refs": ["E5"],
            },
        ],
    }


def fresh_output() -> dict[str, Any]:
    return copy.deepcopy(valid_model_output())


def valid_model_output_b() -> dict[str, Any]:
    base = valid_model_output()
    return {
        "summary": (
            "规则核对发现主诊断编码存在更具体证据，首页主诊断与操作证据也需复核；"
            "本轮仅列四项优先修订候选，住院天数差异留待下一轮确认。"
        ),
        "stance": "revise_candidates",
        "focus_refs": list(base["focus_refs"]),
        "items": copy.deepcopy(base["items"][:4]),
    }


def fresh_output_b() -> dict[str, Any]:
    return copy.deepcopy(valid_model_output_b())


def valid_recovery_output() -> dict[str, Any]:
    base = valid_model_output()
    return {
        "summary": (
            "先查指标失败后改查病案概览，依据可核编码事实提出待复核修订候选；"
            "结论不替代病案编码员判断。"
        ),
        "stance": "mixed",
        "focus_refs": list(base["focus_refs"]),
        "items": copy.deepcopy(base["items"]),
    }


def fresh_recovery_output() -> dict[str, Any]:
    return copy.deepcopy(valid_recovery_output())


class _Handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:  # noqa: N802
        if not self.path.endswith("/chat/completions"):
            self.send_response(404)
            self.end_headers()
            return
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length).decode("utf-8"))
        self.server.requests.append(body)  # type: ignore[attr-defined]
        self.server.auth_headers.append(self.headers.get("Authorization", ""))  # type: ignore[attr-defined]
        if self.server.fail_status:  # type: ignore[attr-defined]
            self.send_response(self.server.fail_status)  # type: ignore[attr-defined]
            self.end_headers()
            self.wfile.write(b'{"error":"synthetic failure"}')
            return
        queue = self.server.responses  # type: ignore[attr-defined]
        output = queue.pop(0) if queue else self.server.output  # type: ignore[attr-defined]
        self.server.replies.append(copy.deepcopy(output))  # type: ignore[attr-defined]
        content = json.dumps(output, ensure_ascii=False)
        envelope = {"choices": [{"message": {"content": content}}]}
        payload = json.dumps(envelope, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, format: str, *args: Any) -> None:
        return


@pytest.fixture
def db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    path = tmp_path / "reviews.db"
    monkeypatch.setenv("MEDICAL_RECORD_QC_DB", str(path))
    return str(path)


@pytest.fixture
def model_server(monkeypatch: pytest.MonkeyPatch) -> Any:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    server.requests = []  # type: ignore[attr-defined]
    server.auth_headers = []  # type: ignore[attr-defined]
    server.replies = []  # type: ignore[attr-defined]
    server.output = fresh_output()  # type: ignore[attr-defined]
    server.responses = []  # type: ignore[attr-defined]
    server.fail_status = 0  # type: ignore[attr-defined]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host = f"http://127.0.0.1:{server.server_port}/v1"
    monkeypatch.setenv("LLM_BASE_URL", host)
    monkeypatch.setenv("LLM_MODEL", "synthetic-model")
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    monkeypatch.setenv("LLM_TIMEOUT", "5")
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
