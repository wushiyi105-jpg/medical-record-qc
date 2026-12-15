#!/usr/bin/env python3
"""CI-only synthetic OpenAI-compatible endpoint for the wheel full-chain smoke.

This server is started from a non-source working directory in CI. It returns
the checked-in synthetic model output and records every request/reply pair so
the wheel-installed CLI evidence is auditable.

No real key or patient data is used.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def append_jsonl(path: Path, payload: dict[str, Any], lock: threading.Lock) -> None:
    line = json.dumps(payload, ensure_ascii=False) + "\n"
    with lock:
        with path.open("a", encoding="utf-8") as handle:
            handle.write(line)
            handle.flush()
            os.fsync(handle.fileno())


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: A003
        return

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        if self.path.rstrip("/") == "/healthz":
            self._send_json(200, {"status": "ok", "synthetic": True})
            return
        self._send_json(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        if not self.path.endswith("/chat/completions"):
            self._send_json(404, {"error": "not found"})
            return
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length)
        try:
            request_body = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._send_json(400, {"error": "invalid JSON request"})
            return

        server = self.server
        request_index = len(server.requests)  # type: ignore[attr-defined]
        request_record = {
            "at": now(),
            "index": request_index,
            "path": self.path,
            "authorization_present": bool(self.headers.get("Authorization")),
            "body": request_body,
            "body_sha256": sha256_bytes(raw),
        }
        server.requests.append(request_record)  # type: ignore[attr-defined]
        append_jsonl(server.requests_path, request_record, server.lock)  # type: ignore[attr-defined]

        if not server.decisions:  # type: ignore[attr-defined]
            error = {"error": "synthetic plan exhausted"}
            reply_record = {
                "at": now(),
                "request_index": request_index,
                "status": 500,
                "content_sha256": "",
                "body": error,
            }
            server.replies.append(reply_record)  # type: ignore[attr-defined]
            append_jsonl(server.replies_path, reply_record, server.lock)  # type: ignore[attr-defined]
            self._send_json(500, error)
            return
        decision = server.decisions.pop(0)  # type: ignore[attr-defined]
        content = json.dumps(decision, ensure_ascii=False)
        envelope = {
            "id": f"chatcmpl-synthetic-wheel-{request_index}",
            "object": "chat.completion",
            "created": int(datetime.now(timezone.utc).timestamp()),
            "model": request_body.get("model", "synthetic-model"),
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": content},
                    "finish_reason": "stop",
                }
            ],
        }
        reply_record = {
            "at": now(),
            "request_index": request_index,
            "status": 200,
            "content_sha256": sha256_bytes(content.encode("utf-8")),
            "body": envelope,
        }
        server.replies.append(reply_record)  # type: ignore[attr-defined]
        append_jsonl(server.replies_path, reply_record, server.lock)  # type: ignore[attr-defined]
        self._send_json(200, envelope)


def build_plan(output: dict[str, Any]) -> list[dict[str, Any]]:
    """Return a valid T1 tool-or-final plan ending in the checked-in output."""
    return [
        {
            "action": "tool",
            "tool": "case_profile",
            "args": {},
            "reason": "先读病案概况与候选数",
        },
        {
            "action": "tool",
            "tool": "diagnosis_detail",
            "args": {"seq": 1},
            "reason": "核对主诊断编码与证据",
        },
        {
            "action": "tool",
            "tool": "home_page_detail",
            "args": {},
            "reason": "核对首页诊断与住院天数",
        },
        {
            "action": "final",
            "output": output,
            "reason": "依据已核病案与编码证据提出修订候选",
        },
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="synthetic model output JSON")
    parser.add_argument(
        "--record-dir",
        type=Path,
        required=True,
        help="directory for request/reply JSONL",
    )
    parser.add_argument("--port", type=int, default=8899)
    args = parser.parse_args()

    output = json.loads(args.output.read_text(encoding="utf-8"))
    args.record_dir.mkdir(parents=True, exist_ok=True)
    requests_path = args.record_dir / "model-requests.jsonl"
    replies_path = args.record_dir / "model-replies.jsonl"
    for path in (requests_path, replies_path):
        path.write_text("", encoding="utf-8")

    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    server.lock = threading.Lock()  # type: ignore[attr-defined]
    server.requests = []  # type: ignore[attr-defined]
    server.replies = []  # type: ignore[attr-defined]
    server.output = output  # type: ignore[attr-defined]
    server.decisions = build_plan(output)  # type: ignore[attr-defined]
    server.requests_path = requests_path  # type: ignore[attr-defined]
    server.replies_path = replies_path  # type: ignore[attr-defined]

    info = {
        "started_at": now(),
        "pid": os.getpid(),
        "python": sys.version,
        "port": server.server_address[1],
        "output": str(args.output),
        "output_sha256": sha256_bytes(args.output.read_bytes()),
        "plan_steps": len(server.decisions),  # type: ignore[attr-defined]
        "requests_path": str(requests_path),
        "replies_path": str(replies_path),
    }
    (args.record_dir / "server-info.json").write_text(
        json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(info, ensure_ascii=False), flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())