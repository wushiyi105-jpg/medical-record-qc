"""Read-only tool registry over deterministic medical-record draft facts and candidates."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from typing import Any

TOOL_VERSION = "1.0"
TOOL_STEP_LIMIT = 5


class ToolError(ValueError):
    """A tool name, argument or selection is invalid."""


class ToolNotFoundError(ToolError):
    """The requested tool is not registered."""


class ToolArgumentError(ToolError):
    """The arguments do not match the tool contract."""


def _sha(value: Any) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _require_str(args: dict[str, Any], key: str) -> str:
    if key not in args:
        raise ToolArgumentError(f"missing argument: {key}")
    value = args[key]
    if not isinstance(value, str) or not value.strip():
        raise ToolArgumentError(f"argument {key} must be a non-empty string")
    return value.strip()


def _require_one(args: dict[str, Any], keys: tuple[str, ...]) -> None:
    extra = [key for key in args if key not in keys]
    if extra:
        raise ToolArgumentError(f"unexpected arguments: {sorted(extra)}")


def _integer(value: Any, key: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ToolArgumentError(f"argument {key} must be an integer")
    return value


class ToolRegistry:
    """Each tool returns a bounded observation plus its sha256 for the plan trace."""

    def __init__(self, draft: dict[str, Any], case: dict[str, Any]) -> None:
        self.draft = draft
        self.case = case
        self.facts = draft["hard_facts"]
        self._tools: dict[str, tuple[str, Callable[[dict[str, Any]], dict[str, Any]]]] = {
            "case_profile": (
                "病案与数据概况：案号、标题、地区、基准日、住院日期、诊断/操作数量、关注点、来源数",
                self._case_profile,
            ),
            "diagnosis_detail": (
                "按诊断序号读取角色、编码、病案文本、目录文本、入院时存在标记、资源强度与证据编号",
                self._diagnosis_detail,
            ),
            "code_lookup": (
                "按编码读取目录分类、名称、includes 关键词与来源编号",
                self._code_lookup,
            ),
            "home_page_detail": (
                "读取病案首页主诊断、其他诊断、操作编码、填报住院天数与首页主要证据",
                self._home_page_detail,
            ),
            "metric_lookup": (
                "按指标键读取 hard_facts.metrics 或 derived 的显示值、原始值与来源",
                self._metric_lookup,
            ),
            "candidate_detail": (
                "按 diff_id 读取已触发差异的规则、指标显示、允许编码、来源与证据编号",
                self._candidate_detail,
            ),
            "evidence_lookup": (
                "按 E: 编号读取病案证据的章节、日期、原文与来源版本",
                self._evidence_lookup,
            ),
            "rule_lookup": (
                "按规则编号读取标题、规则原文、来源与生效日期",
                self._rule_lookup,
            ),
        }

    @property
    def names(self) -> list[str]:
        return sorted(self._tools)

    def describe(self) -> list[dict[str, Any]]:
        return [
            {"name": name, "description": desc}
            for name, (desc, _) in sorted(self._tools.items())
        ]

    def call(self, name: Any, args: Any) -> dict[str, Any]:
        if not isinstance(name, str) or name not in self._tools:
            raise ToolNotFoundError(f"unknown tool: {name!r}")
        if not isinstance(args, dict):
            raise ToolArgumentError("arguments must be an object")
        _, handler = self._tools[name]
        observation = handler(args)
        return {
            "tool": name,
            "args": args,
            "observation": observation,
            "observation_sha256": _sha(observation),
        }

    def _case_profile(self, args: dict[str, Any]) -> dict[str, Any]:
        _require_one(args, ())
        facts = self.facts
        record = facts["record"]
        derived = facts["derived"]
        return {
            "case_id": facts["case_id"],
            "title": facts["title"],
            "record_id": record["record_id"],
            "jurisdiction": facts["jurisdiction"],
            "data_as_of": facts["data_as_of"],
            "synthetic": facts["synthetic"],
            "admission_date": record["admission_date"],
            "discharge_date": record["discharge_date"],
            "age": record["age"],
            "sex": record["sex"],
            "diagnosis_count": derived["diagnosis_count"],
            "procedure_count": derived["procedure_count"],
            "main_code": derived["main_code"],
            "user_focus": facts["user_focus"],
            "candidate_count": self.draft["candidate_count"],
            "critical_diff_ids": self.draft["critical_diff_ids"],
            "source_count": len(facts["sources"]),
        }

    def _diagnosis_detail(self, args: dict[str, Any]) -> dict[str, Any]:
        seq = _integer(args.get("seq"), "seq")
        _require_one(args, ("seq",))
        for item in self.facts["record"]["diagnoses"]:
            if item["seq"] == seq:
                return {
                    "seq": item["seq"],
                    "role": item["role"],
                    "code": item["code"],
                    "text": item["text"],
                    "catalog_text": item["catalog_text"],
                    "present_on_admission": item["present_on_admission"],
                    "resource_intensity": item["resource_intensity"],
                    "evidence_refs": item["evidence_refs"],
                }
        raise ToolArgumentError(f"unknown diagnosis seq: {seq}")

    def _code_lookup(self, args: dict[str, Any]) -> dict[str, Any]:
        code = _require_str(args, "code")
        _require_one(args, ("code",))
        for item in self.case["code_catalog"]:
            if item["code"] == code:
                return {
                    "code": item["code"],
                    "category": item["category"],
                    "text": item["text"],
                    "includes": item["includes"],
                    "source_id": item["source_id"],
                }
        raise ToolArgumentError(f"code absent from catalog: {code}")

    def _home_page_detail(self, args: dict[str, Any]) -> dict[str, Any]:
        _require_one(args, ())
        return dict(self.facts["record"]["home_page"])

    def _metric_lookup(self, args: dict[str, Any]) -> dict[str, Any]:
        key = _require_str(args, "key")
        _require_one(args, ("key",))
        metrics = self.facts["metrics"]
        derived = self.facts["derived"]
        if key in metrics:
            metric = metrics[key]
            return {
                "key": key,
                "label": metric["label"],
                "display": metric["display"],
                "value": metric["value"],
                "unit": metric["unit"],
                "source_id": metric.get("source_id"),
            }
        if key in derived:
            return {"key": key, "value": derived[key], "kind": "derived"}
        raise ToolArgumentError(f"unknown metric key: {key}")

    def _candidate_detail(self, args: dict[str, Any]) -> dict[str, Any]:
        diff_id = _require_str(args, "diff_id")
        _require_one(args, ("diff_id",))
        for item in self.draft["candidates"]:
            if item["diff_id"] == diff_id:
                return {
                    "diff_id": item["diff_id"],
                    "title": item["title"],
                    "category": item["category"],
                    "critical": item["critical"],
                    "rule_id": item["rule_id"],
                    "rule_title": item["rule_title"],
                    "rule": item["rule"],
                    "rule_source_id": item["rule_source_id"],
                    "rule_effective_date": item["rule_effective_date"],
                    "metric_display": item["metric_display"],
                    "allowed_codes": item["allowed_codes"],
                    "suggested_code": item["suggested_code"],
                    "suggested_text": item["suggested_text"],
                    "source_ids": item["source_ids"],
                    "evidence_refs": item["evidence_refs"],
                    "focus_keys": item["focus_keys"],
                }
        raise ToolArgumentError(f"difference not triggered or unknown: {diff_id}")

    def _evidence_lookup(self, args: dict[str, Any]) -> dict[str, Any]:
        ref = _require_str(args, "ref")
        _require_one(args, ("ref",))
        for item in self.draft["evidence"]:
            if item["ref"] == ref:
                return {
                    "ref": item["ref"],
                    "label": item["label"],
                    "display": item["display"],
                    "section": item["section"],
                    "date": item["date"],
                    "source_id": item["source_id"],
                    "source_name": item["source_name"],
                    "source_version": item["source_version"],
                }
        raise ToolArgumentError(f"unknown evidence ref: {ref}")

    def _rule_lookup(self, args: dict[str, Any]) -> dict[str, Any]:
        rule_id = _require_str(args, "rule_id")
        _require_one(args, ("rule_id",))
        for item in self.case["coding_rules"]:
            if item["rule_id"] == rule_id:
                return {
                    "rule_id": item["rule_id"],
                    "title": item["title"],
                    "rule": item["rule"],
                    "source_id": item["source_id"],
                    "effective_date": item["effective_date"],
                }
        raise ToolArgumentError(f"unknown coding rule: {rule_id}")
