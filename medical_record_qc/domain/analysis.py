"""Deterministic medical-record coding checks, evidence and revision candidates."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date
from pathlib import Path
from typing import Any

ARTIFACT_KIND = "编码差异修订单"
MODEL_TASK = "识别主诊断与编码证据不一致处并提出可核对修订候选"
SCHEMA_VERSION = "medical_record_qc.hard_facts.v1"
DIAGNOSIS_PATTERN = re.compile(r"^[A-Z][0-9]{2}(?:[.][0-9A-Z]{1,4})?$")
PROCEDURE_PATTERN = re.compile(r"^[0-9]{1,3}(?:[.][0-9]{1,4})?$")
ISO_DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")
ID_CARD_PATTERN = re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)")
FORBIDDEN_RECORD_KEYS = {
    "name",
    "patient_name",
    "id_number",
    "identity_number",
    "phone",
    "address",
    "mrn",
    "medical_record_number",
}


class CaseValidationError(ValueError):
    """Input or computed facts do not satisfy the product contract."""


def canonical_payload(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sha256_value(value: Any) -> str:
    return hashlib.sha256(canonical_payload(value).encode("utf-8")).hexdigest()


def load_case(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise CaseValidationError(f"JSON 解析失败：{exc}") from exc
    if not isinstance(data, dict):
        raise CaseValidationError("case root must be a JSON object")
    return data


def _text(value: Any, field: str, *, max_len: int = 2000) -> str:
    if not isinstance(value, str) or not value.strip():
        raise CaseValidationError(f"{field} must be a non-empty string")
    result = value.strip()
    if len(result) > max_len:
        raise CaseValidationError(f"{field} exceeds {max_len} characters")
    return result


def _object(value: Any, field: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise CaseValidationError(f"{field} must be an object")
    return value


def _array(value: Any, field: str, *, allow_empty: bool = False) -> list[Any]:
    if not isinstance(value, list) or (not allow_empty and not value):
        raise CaseValidationError(
            f"{field} must be a {'possibly empty ' if allow_empty else 'non-empty '}array"
        )
    return value


def _integer(value: Any, field: str, *, minimum: int = 0, maximum: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise CaseValidationError(f"{field} must be an integer")
    if value < minimum:
        raise CaseValidationError(f"{field} must be >= {minimum}")
    if maximum is not None and value > maximum:
        raise CaseValidationError(f"{field} must be <= {maximum}")
    return value


def _date(value: Any, field: str) -> date:
    text = _text(value, field, max_len=10)
    if not ISO_DATE_PATTERN.match(text):
        raise CaseValidationError(f"{field} must use YYYY-MM-DD")
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise CaseValidationError(f"{field} is not a valid date") from exc


def _text_list(value: Any, field: str, *, allow_empty: bool = False) -> list[str]:
    items = _array(value, field, allow_empty=allow_empty)
    result: list[str] = []
    for index, item in enumerate(items):
        result.append(_text(item, f"{field}[{index}]", max_len=120))
    if len(set(result)) != len(result):
        raise CaseValidationError(f"{field} must not contain duplicates")
    return result


def _assert_no_direct_identifiers(record: dict[str, Any]) -> None:
    for key in record:
        if str(key).lower() in FORBIDDEN_RECORD_KEYS:
            raise CaseValidationError(f"record contains direct identifier field: {key}")
    for index, item in enumerate(record.get("evidence", [])):
        text = str(item.get("text", "")) if isinstance(item, dict) else ""
        if ID_CARD_PATTERN.search(text):
            raise CaseValidationError(f"evidence[{index}] contains an identity-card-like value")


def _normalise(value: str) -> str:
    return re.sub(r"\s+", "", value).lower()


def _linked_label(item: dict[str, Any]) -> str:
    linked = item.get("linked_diagnosis_seq")
    return "未填" if linked is None else str(linked)


def _terms_in_text(terms: list[str], text: str) -> list[str]:
    normal = _normalise(text)
    return [term for term in terms if _normalise(term) and _normalise(term) in normal]


def _all_terms_in_text(code_item: dict[str, Any], text: str) -> bool:
    terms = code_item.get("includes", [])
    return bool(terms) and all(_normalise(term) in _normalise(text) for term in terms)


def _find_source(case: dict[str, Any], source_id: str) -> dict[str, Any]:
    for source in case["sources"]:
        if source["id"] == source_id:
            return source
    raise CaseValidationError(f"unknown source id: {source_id}")


def _find_rule(case: dict[str, Any], rule_id: str) -> dict[str, Any]:
    for rule in case["coding_rules"]:
        if rule["rule_id"] == rule_id:
            return rule
    raise CaseValidationError(f"unknown coding rule: {rule_id}")


def validate_case(case: dict[str, Any]) -> None:
    required = (
        "case_id",
        "title",
        "context",
        "jurisdiction",
        "data_as_of",
        "synthetic",
        "record",
        "coding_rules",
        "code_catalog",
        "sources",
        "user_focus",
    )
    for field in required:
        if field not in case:
            raise CaseValidationError(f"missing field: {field}")
    for field in ("case_id", "title", "context", "jurisdiction", "data_as_of"):
        _text(case[field], field)
    if not isinstance(case["synthetic"], bool):
        raise CaseValidationError("synthetic must be a boolean")
    _date(case["data_as_of"], "data_as_of")

    record = _object(case["record"], "record")
    if record.get("deidentified") is not True:
        raise CaseValidationError("record.deidentified must be true")
    if record.get("synthetic") is not case["synthetic"]:
        raise CaseValidationError("record.synthetic must match case.synthetic")
    _text(record.get("record_id"), "record.record_id")
    admission = _date(record.get("admission_date"), "record.admission_date")
    discharge = _date(record.get("discharge_date"), "record.discharge_date")
    if discharge < admission:
        raise CaseValidationError("record.discharge_date must not precede admission_date")
    _integer(record.get("age"), "record.age", minimum=0, maximum=120)
    if record.get("sex") not in {"female", "male", "other", "unknown"}:
        raise CaseValidationError("record.sex must be female/male/other/unknown")
    _integer(
        record.get("documented_los_days"), "record.documented_los_days", minimum=0, maximum=365
    )
    _text_list(record.get("required_sections"), "record.required_sections")
    _assert_no_direct_identifiers(record)

    sources = _array(case["sources"], "sources")
    source_ids: set[str] = set()
    for index, source in enumerate(sources):
        source = _object(source, f"sources[{index}]")
        source_id = _text(source.get("id"), f"sources[{index}].id", max_len=40)
        if source_id in source_ids:
            raise CaseValidationError(f"duplicate source id: {source_id}")
        source_ids.add(source_id)
        _text(source.get("name"), f"sources[{index}].name", max_len=200)
        _text(source.get("version"), f"sources[{index}].version", max_len=80)
        _text(source.get("kind"), f"sources[{index}].kind", max_len=80)

    catalog = _array(case["code_catalog"], "code_catalog")
    catalog_map: dict[str, dict[str, Any]] = {}
    for index, item in enumerate(catalog):
        item = _object(item, f"code_catalog[{index}]")
        code = _text(item.get("code"), f"code_catalog[{index}].code", max_len=20)
        if code in catalog_map:
            raise CaseValidationError(f"duplicate code catalog entry: {code}")
        category = _text(item.get("category"), f"code_catalog[{index}].category", max_len=20)
        if category not in {"diagnosis", "procedure"}:
            raise CaseValidationError(f"code_catalog[{index}].category is invalid")
        pattern = DIAGNOSIS_PATTERN if category == "diagnosis" else PROCEDURE_PATTERN
        if not pattern.match(code):
            raise CaseValidationError(f"code_catalog[{index}].code has an invalid format")
        _text(item.get("text"), f"code_catalog[{index}].text", max_len=160)
        _text_list(item.get("includes"), f"code_catalog[{index}].includes")
        source_id = _text(item.get("source_id"), f"code_catalog[{index}].source_id", max_len=40)
        if source_id not in source_ids:
            raise CaseValidationError(f"code_catalog[{index}] references unknown source")
        catalog_map[code] = item

    diagnoses = _array(record.get("diagnoses"), "record.diagnoses")
    if len(diagnoses) > 12:
        raise CaseValidationError("record.diagnoses supports at most 12 entries")
    diag_seqs: set[int] = set()
    main_count = 0
    for index, item in enumerate(diagnoses):
        item = _object(item, f"record.diagnoses[{index}]")
        seq = _integer(item.get("seq"), f"record.diagnoses[{index}].seq", minimum=1, maximum=99)
        if seq in diag_seqs:
            raise CaseValidationError(f"duplicate diagnosis seq: {seq}")
        diag_seqs.add(seq)
        role = item.get("role")
        if role not in {"main", "secondary"}:
            raise CaseValidationError(f"record.diagnoses[{index}].role is invalid")
        main_count += int(role == "main")
        code = _text(item.get("code"), f"record.diagnoses[{index}].code", max_len=20)
        if not DIAGNOSIS_PATTERN.match(code):
            raise CaseValidationError(f"record.diagnoses[{index}].code has an invalid format")
        code_item = catalog_map.get(code)
        if not code_item or code_item["category"] != "diagnosis":
            raise CaseValidationError(
                f"record.diagnoses[{index}].code is absent from diagnosis catalog"
            )
        _text(item.get("text"), f"record.diagnoses[{index}].text", max_len=160)
        if not isinstance(item.get("present_on_admission"), bool):
            raise CaseValidationError(
                f"record.diagnoses[{index}].present_on_admission must be boolean"
            )
        _integer(
            item.get("resource_intensity"),
            f"record.diagnoses[{index}].resource_intensity",
            minimum=1,
            maximum=5,
        )
        refs = _text_list(
            item.get("evidence_refs"), f"record.diagnoses[{index}].evidence_refs", allow_empty=True
        )
        if len(refs) > 6:
            raise CaseValidationError(f"record.diagnoses[{index}] cites too many evidence refs")
    if main_count != 1:
        raise CaseValidationError("record.diagnoses must contain exactly one main diagnosis")

    procedures = _array(record.get("procedures"), "record.procedures", allow_empty=True)
    if len(procedures) > 8:
        raise CaseValidationError("record.procedures supports at most 8 entries")
    proc_seqs: set[int] = set()
    for index, item in enumerate(procedures):
        item = _object(item, f"record.procedures[{index}]")
        seq = _integer(item.get("seq"), f"record.procedures[{index}].seq", minimum=1, maximum=99)
        if seq in proc_seqs:
            raise CaseValidationError(f"duplicate procedure seq: {seq}")
        proc_seqs.add(seq)
        code = _text(item.get("code"), f"record.procedures[{index}].code", max_len=20)
        if not PROCEDURE_PATTERN.match(code):
            raise CaseValidationError(f"record.procedures[{index}].code has an invalid format")
        code_item = catalog_map.get(code)
        if not code_item or code_item["category"] != "procedure":
            raise CaseValidationError(
                f"record.procedures[{index}].code is absent from procedure catalog"
            )
        _text(item.get("text"), f"record.procedures[{index}].text", max_len=160)
        performed = _date(item.get("performed_date"), f"record.procedures[{index}].performed_date")
        if not (admission <= performed <= discharge):
            raise CaseValidationError(
                f"record.procedures[{index}].performed_date is outside admission"
            )
        _text_list(
            item.get("evidence_refs"), f"record.procedures[{index}].evidence_refs", allow_empty=True
        )
        linked = item.get("linked_diagnosis_seq")
        if linked is not None:
            _integer(
                linked, f"record.procedures[{index}].linked_diagnosis_seq", minimum=1, maximum=99
            )

    evidence = _array(record.get("evidence"), "record.evidence")
    evidence_ids: set[str] = set()
    evidence_map: dict[str, dict[str, Any]] = {}
    for index, item in enumerate(evidence):
        item = _object(item, f"record.evidence[{index}]")
        ref = _text(item.get("id"), f"record.evidence[{index}].id", max_len=40)
        if ref in evidence_ids:
            raise CaseValidationError(f"duplicate evidence id: {ref}")
        evidence_ids.add(ref)
        _text(item.get("section"), f"record.evidence[{index}].section", max_len=80)
        _date(item.get("date"), f"record.evidence[{index}].date")
        _text(item.get("text"), f"record.evidence[{index}].text", max_len=900)
        source_id = _text(item.get("source_id"), f"record.evidence[{index}].source_id", max_len=40)
        if source_id not in source_ids:
            raise CaseValidationError(f"record.evidence[{index}] references unknown source")
        evidence_map[ref] = item
    for index, item in enumerate(diagnoses):
        for ref in item["evidence_refs"]:
            if ref not in evidence_map:
                raise CaseValidationError(f"record.diagnoses[{index}] cites unknown evidence {ref}")
    for index, item in enumerate(procedures):
        for ref in item["evidence_refs"]:
            if ref not in evidence_map:
                raise CaseValidationError(
                    f"record.procedures[{index}] cites unknown evidence {ref}"
                )

    home = _object(record.get("home_page"), "record.home_page")
    _text(home.get("main_diag_code"), "record.home_page.main_diag_code", max_len=20)
    _text(home.get("main_diag_text"), "record.home_page.main_diag_text", max_len=160)
    _text_list(home.get("other_diag_codes"), "record.home_page.other_diag_codes", allow_empty=True)
    _text_list(home.get("procedure_codes"), "record.home_page.procedure_codes", allow_empty=True)
    _integer(
        home.get("reported_los_days"), "record.home_page.reported_los_days", minimum=0, maximum=365
    )
    _text_list(
        home.get("primary_evidence_refs"),
        "record.home_page.primary_evidence_refs",
        allow_empty=True,
    )

    rules = _array(case["coding_rules"], "coding_rules")
    rule_ids: set[str] = set()
    for index, item in enumerate(rules):
        item = _object(item, f"coding_rules[{index}]")
        rule_id = _text(item.get("rule_id"), f"coding_rules[{index}].rule_id", max_len=40)
        if rule_id in rule_ids:
            raise CaseValidationError(f"duplicate coding rule: {rule_id}")
        rule_ids.add(rule_id)
        _text(item.get("title"), f"coding_rules[{index}].title", max_len=120)
        _text(item.get("rule"), f"coding_rules[{index}].rule", max_len=400)
        source_id = _text(item.get("source_id"), f"coding_rules[{index}].source_id", max_len=40)
        if source_id not in source_ids:
            raise CaseValidationError(f"coding_rules[{index}] references unknown source")
        _date(item.get("effective_date"), f"coding_rules[{index}].effective_date")

    focus = _text_list(case["user_focus"], "user_focus")
    if len(focus) > 5:
        raise CaseValidationError("user_focus supports at most 5 entries")


def build_hard_facts(case: dict[str, Any]) -> dict[str, Any]:
    validate_case(case)
    record = case["record"]
    admission = date.fromisoformat(record["admission_date"])
    discharge = date.fromisoformat(record["discharge_date"])
    computed_los = (discharge - admission).days
    reported_los = int(record["documented_los_days"])
    home = record["home_page"]
    home_los = int(home["reported_los_days"])
    main = next(item for item in record["diagnoses"] if item["role"] == "main")
    secondary = [item for item in record["diagnoses"] if item["role"] == "secondary"]
    catalog = {item["code"]: item for item in case["code_catalog"]}
    evidence = {item["id"]: item for item in record["evidence"]}
    rules = case["coding_rules"]
    source_map = {item["id"]: item for item in case["sources"]}
    main_text = main["text"]
    main_code_text = catalog[main["code"]]["text"]
    main_evidence_text = " ".join(
        _normalise(evidence[ref]["text"]) for ref in main["evidence_refs"]
    )
    main_terms = _terms_in_text(catalog[main["code"]]["includes"], main_evidence_text)
    main_support = bool(main_terms) or _normalise(main_text) in main_evidence_text
    specific_options = []
    if "未特指" in main_code_text:
        for code, item in catalog.items():
            if item["category"] != "diagnosis" or code == main["code"]:
                continue
            hits = _terms_in_text(item["includes"], main_evidence_text)
            if hits:
                specific_options.append(
                    {
                        "code": code,
                        "text": item["text"],
                        "matched_terms": hits,
                        "source_id": item["source_id"],
                    }
                )
    specific_options.sort(
        key=lambda item: max(len(term) for term in item["matched_terms"]), reverse=True
    )
    best_specific = specific_options[0] if specific_options else None
    secondary_max = max((item["resource_intensity"] for item in secondary), default=0)
    primary_evidence_refs = list(home.get("primary_evidence_refs", []))
    missing_sections = [
        section
        for section in record["required_sections"]
        if section not in {item["section"] for item in record["evidence"]}
    ]
    rules_after_discharge = [
        item["rule_id"] for item in rules if date.fromisoformat(item["effective_date"]) > discharge
    ]
    missing_text = ", ".join(missing_sections) or "无"

    def metric(
        label: str,
        display: str,
        source_id: str,
        *,
        value: Any = None,
        unit: str = "text",
    ) -> dict[str, Any]:
        source = source_map[source_id]
        return {
            "label": label,
            "value": value if value is not None else display,
            "unit": unit,
            "display": display,
            "source_id": source_id,
            "source_name": source["name"],
            "source_version": source["version"],
        }

    metrics = {
        "admission_date": metric("入院日期", record["admission_date"], "S1"),
        "discharge_date": metric("出院日期", record["discharge_date"], "S1"),
        "computed_los": metric(
            "按日期核算住院天数", f"{computed_los} 天", "S1", value=computed_los, unit="day"
        ),
        "documented_los": metric(
            "病案填报住院天数", f"{reported_los} 天", "S1", value=reported_los, unit="day"
        ),
        "home_page_los": metric(
            "首页填报住院天数", f"{home_los} 天", "S1", value=home_los, unit="day"
        ),
        "main_diagnosis": metric(
            "主诊断",
            (
                f"{main['code']} {main['text']}；目录文本 {main_code_text}；"
                f"证据 {len(main['evidence_refs'])} 条；证据命中 {', '.join(main_terms) or '无'}；"
                f"入院时存在：{'是' if main['present_on_admission'] else '否'}；"
                f"资源强度 {main['resource_intensity']}"
            ),
            "S3",
        ),
        "secondary_diagnoses": metric(
            "其他诊断",
            "；".join(
                f"{item['code']} {item['text']}（资源强度 {item['resource_intensity']}，"
                f"证据 {len(item['evidence_refs'])} 条）"
                for item in secondary
            )
            or "无",
            "S3",
        ),
        "home_page": metric(
            "病案首页",
            (
                f"主诊断 {home['main_diag_code']} {home['main_diag_text']}；"
                f"其他诊断 {', '.join(home['other_diag_codes']) or '无'}；"
                f"操作 {', '.join(home['procedure_codes']) or '无'}；"
                f"住院天数 {home_los} 天"
            ),
            "S1",
        ),
        "procedures": metric(
            "手术操作",
            "；".join(
                f"{item['code']} {item['text']}；操作日期 {item['performed_date']}；"
                f"证据 {len(item['evidence_refs'])} 条；关联诊断序号 "
                f"{_linked_label(item)}"
                for item in record["procedures"]
            )
            or "无",
            "S3",
        ),
        "required_sections": metric(
            "必需病案文书",
            f"要求 {len(record['required_sections'])} 类；缺失 {missing_text}",
            "S1",
        ),
        "rule_versions": metric(
            "规则适用版本",
            (
                f"规则 {len(rules)} 条；晚于出院日生效 "
                f"{', '.join(rules_after_discharge) or '无'}；出院日 {record['discharge_date']}"
            ),
            "S4",
        ),
        "source_register": metric(
            "来源登记",
            "；".join(f"{item['id']}={item['version']}" for item in case["sources"]),
            "S1",
        ),
        "specificity_options": metric(
            "证据支持的更具体编码候选",
            "；".join(
                f"{item['code']} {item['text']}（命中 {', '.join(item['matched_terms'])}）"
                for item in specific_options
            )
            or "无",
            "S2",
        ),
    }
    facts = {
        "schema": SCHEMA_VERSION,
        "case_id": case["case_id"].strip(),
        "title": case["title"].strip(),
        "context": case["context"].strip(),
        "jurisdiction": case["jurisdiction"].strip(),
        "data_as_of": case["data_as_of"].strip(),
        "synthetic": case["synthetic"],
        "record": {
            "record_id": record["record_id"].strip(),
            "admission_date": record["admission_date"],
            "discharge_date": record["discharge_date"],
            "documented_los_days": reported_los,
            "home_page_los_days": home_los,
            "age": record["age"],
            "sex": record["sex"],
            "diagnoses": [
                {
                    "seq": item["seq"],
                    "role": item["role"],
                    "code": item["code"],
                    "text": item["text"],
                    "catalog_text": catalog[item["code"]]["text"],
                    "present_on_admission": item["present_on_admission"],
                    "resource_intensity": item["resource_intensity"],
                    "evidence_refs": list(item["evidence_refs"]),
                }
                for item in record["diagnoses"]
            ],
            "procedures": [
                {
                    "seq": item["seq"],
                    "code": item["code"],
                    "text": item["text"],
                    "performed_date": item["performed_date"],
                    "evidence_refs": list(item["evidence_refs"]),
                    "linked_diagnosis_seq": item.get("linked_diagnosis_seq"),
                }
                for item in record["procedures"]
            ],
            "home_page": {
                "main_diag_code": home["main_diag_code"],
                "main_diag_text": home["main_diag_text"],
                "other_diag_codes": list(home["other_diag_codes"]),
                "procedure_codes": list(home["procedure_codes"]),
                "reported_los_days": home_los,
                "primary_evidence_refs": primary_evidence_refs,
            },
            "required_sections": list(record["required_sections"]),
        },
        "input_sha256": sha256_value(case),
        "metrics": metrics,
        "derived": {
            "computed_los_days": computed_los,
            "reported_los_days": reported_los,
            "home_page_los_days": home_los,
            "los_delta": reported_los - computed_los,
            "home_los_delta": home_los - computed_los,
            "main_code": main["code"],
            "main_text": main_text,
            "main_code_text": main_code_text,
            "main_intensity": main["resource_intensity"],
            "secondary_max_intensity": secondary_max,
            "main_code_supported": main_support,
            "main_terms": main_terms,
            "best_specific_code": best_specific["code"] if best_specific else None,
            "best_specific_text": best_specific["text"] if best_specific else None,
            "missing_sections": missing_sections,
            "rules_after_discharge": rules_after_discharge,
            "diagnosis_count": len(record["diagnoses"]),
            "procedure_count": len(record["procedures"]),
        },
        "user_focus": list(case["user_focus"]),
        "sources": [
            {
                "id": item["id"].strip(),
                "name": item["name"].strip(),
                "version": item["version"].strip(),
                "kind": item["kind"].strip(),
                "note": item.get("note", "").strip() if isinstance(item.get("note"), str) else "",
            }
            for item in case["sources"]
        ],
    }
    return facts


def build_evidence(
    case: dict[str, Any], facts: dict[str, Any], evidence: dict[str, Any]
) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    source_map = {item["id"]: item for item in case["sources"]}
    for ref, item in evidence.items():
        source = source_map[item["source_id"]]
        result.append(
            {
                "ref": ref,
                "kind": "record_evidence",
                "label": f"{item['section']} {item['date']}",
                "display": item["text"],
                "section": item["section"],
                "date": item["date"],
                "source_id": item["source_id"],
                "source_name": source["name"],
                "source_version": source["version"],
            }
        )
    return result


def build_candidates(
    case: dict[str, Any], facts: dict[str, Any], evidence: dict[str, Any]
) -> list[dict[str, Any]]:
    record = case["record"]
    main = next(item for item in record["diagnoses"] if item["role"] == "main")
    secondary = [item for item in record["diagnoses"] if item["role"] == "secondary"]
    catalog = {item["code"]: item for item in case["code_catalog"]}
    home = record["home_page"]
    main_catalog = catalog[main["code"]]
    best_code = facts["derived"]["best_specific_code"]
    best_text = facts["derived"]["best_specific_text"]
    best_catalog = catalog.get(best_code) if best_code else None
    main_ev = list(main["evidence_refs"])
    home_ev = list(home.get("primary_evidence_refs", [])) or (
        ["E5"] if "E5" in evidence else main_ev
    )
    main_text = main["text"]
    main_code_text = main_catalog["text"]
    main_supported = facts["derived"]["main_code_supported"]
    main_terms_text = ", ".join(facts["derived"]["main_terms"]) or "无"
    main_poa_text = "是" if main["present_on_admission"] else "否"
    procedure_codes_text = ", ".join(item["code"] for item in record["procedures"]) or "无"
    needed_sections = facts["derived"]["missing_sections"]
    after_discharge = facts["derived"]["rules_after_discharge"]
    procedure_gap = [item for item in record["procedures"] if not item["evidence_refs"]]
    link_gap = [
        item
        for item in record["procedures"]
        if item.get("linked_diagnosis_seq") not in {d["seq"] for d in record["diagnoses"]}
    ]
    home_diag_conflict = (
        home["main_diag_code"] != main["code"]
        or home["main_diag_text"] != main["text"]
        or sorted(home["other_diag_codes"]) != sorted(item["code"] for item in secondary)
    )
    home_proc_conflict = sorted(home["procedure_codes"]) != sorted(
        item["code"] for item in record["procedures"]
    )
    focus_code = case["user_focus"][0]
    focus_review = case["user_focus"][-1]

    def candidate(
        diff_id: str,
        title: str,
        category: str,
        rule_id: str,
        source_ids: list[str],
        evidence_refs: list[str],
        metric_display: str,
        *,
        key: bool = False,
        allowed_codes: list[str] | None = None,
        suggested_code: str | None = None,
        suggested_text: str | None = None,
        focus: list[str] | None = None,
    ) -> dict[str, Any]:
        rule = _find_rule(case, rule_id)
        return {
            "diff_id": diff_id,
            "title": title,
            "category": category,
            "critical": key,
            "rule_id": rule["rule_id"],
            "rule_title": rule["title"],
            "rule": rule["rule"],
            "rule_source_id": rule["source_id"],
            "rule_effective_date": rule["effective_date"],
            "source_ids": source_ids,
            "evidence_refs": evidence_refs,
            "metric_label": title,
            "metric_display": metric_display,
            "allowed_codes": allowed_codes or [],
            "suggested_code": suggested_code,
            "suggested_text": suggested_text,
            "focus_keys": focus or [focus_review],
        }

    return [
        candidate(
            "MAIN_EVIDENCE_GAP",
            "主诊断编码缺少病案证据支持",
            "main",
            "R-MAIN-01",
            ["S1", "S2", "S3"],
            main_ev,
            f"主诊断 {main['code']}；目录文本 {main_code_text}；证据命中 {main_terms_text}",
            key=True,
            focus=[focus_code, focus_review],
        )
        if not main_supported
        else None,
        candidate(
            "MAIN_POA_CONFLICT",
            "主诊断入院时存在标记与入院记录不一致",
            "main",
            "R-MAIN-01",
            ["S1", "S2"],
            main_ev,
            f"主诊断 {main['code']}；入院时存在标记：{main_poa_text}",
            key=True,
            focus=[focus_code],
        )
        if not main["present_on_admission"]
        else None,
        candidate(
            "SPECIFICITY_GAP",
            "主诊断编码未采用证据支持的特异性",
            "specificity",
            "R-SPEC-01",
            ["S1", "S2", "S3"],
            main_ev,
            f"主诊断 {main['code']} {main_text}；病案证据支持更具体编码 {best_code} {best_text}"
            if best_code
            else f"主诊断 {main['code']}；未发现更具体证据",
            key=True,
            allowed_codes=[best_code] if best_code else [],
            suggested_code=best_code,
            suggested_text=best_text,
            focus=[focus_code, focus_review],
        )
        if best_code
        else None,
        candidate(
            "SEQUENCE_ORDER",
            "其他诊断资源强度高于主诊断，主诊断顺序待复核",
            "sequence",
            "R-SEQ-01",
            ["S1", "S3"],
            [ref for item in secondary for ref in item["evidence_refs"]] or main_ev,
            (
                f"主诊断 {main['code']} 资源强度 {main['resource_intensity']}；"
                f"其他诊断最高资源强度 {facts['derived']['secondary_max_intensity']}；"
                f"其他诊断均标记入院时存在"
            ),
            key=True,
            focus=[focus_code, focus_review],
        )
        if any(
            item["resource_intensity"] > main["resource_intensity"]
            and item["present_on_admission"]
            and item["evidence_refs"]
            for item in secondary
        )
        else None,
        candidate(
            "HOME_PAGE_DIAG_MISMATCH",
            "病案首页诊断与病案诊断记录不一致",
            "home_page",
            "R-HOME-01",
            ["S1", "S3", "S4"],
            home_ev,
            (
                f"首页主诊断 {home['main_diag_code']} {home['main_diag_text']}；"
                f"病案主诊断 {main['code']} {main_text}；"
                f"首页其他诊断 {', '.join(home['other_diag_codes']) or '无'}"
            ),
            key=True,
            allowed_codes=[main["code"]] + ([best_code] if best_code else []),
            suggested_code=best_code or main["code"],
            suggested_text=(best_catalog["text"] if best_catalog else main_catalog["text"]),
            focus=[focus_review],
        )
        if home_diag_conflict
        else None,
        candidate(
            "HOME_PAGE_PROCEDURE_MISMATCH",
            "病案首页操作编码与操作记录不一致",
            "home_page",
            "R-HOME-01",
            ["S1", "S3", "S4"],
            home_ev,
            (
                f"首页操作 {', '.join(home['procedure_codes']) or '无'}；"
                f"病案操作 {procedure_codes_text}"
            ),
            focus=[focus_review],
        )
        if home_proc_conflict
        else None,
        candidate(
            "PROCEDURE_EVIDENCE_GAP",
            "手术操作编码缺少操作记录证据",
            "procedure",
            "R-PROC-01",
            ["S1", "S3", "S4"],
            [ref for item in procedure_gap for ref in item["evidence_refs"]]
            or (
                [key for key, item in evidence.items() if item["section"] == "手术记录"]
                or list(evidence)
            ),
            (
                "；".join(
                    f"操作 {item['code']} {item['text']} 证据引用 {len(item['evidence_refs'])} 条"
                    for item in procedure_gap
                )
                or "无缺证操作"
            ),
            focus=[focus_review],
        )
        if procedure_gap
        else None,
        candidate(
            "PROCEDURE_LINK_GAP",
            "手术操作未关联有效诊断序号",
            "procedure",
            "R-PROC-01",
            ["S3", "S4"],
            [ref for item in link_gap for ref in item["evidence_refs"]] or list(evidence)[-1:],
            (
                "；".join(
                    f"操作 {item['code']} 关联诊断序号 {_linked_label(item)}；"
                    f"有效诊断序号 {', '.join(str(d['seq']) for d in record['diagnoses'])}"
                    for item in link_gap
                )
                or "无失联操作"
            ),
            focus=[focus_review],
        )
        if link_gap
        else None,
        candidate(
            "LOS_RECONCILIATION",
            "住院天数与出入院日期不一致",
            "reconciliation",
            "R-LOS-01",
            ["S1", "S4"],
            home_ev,
            (
                f"按日期核算 {facts['derived']['computed_los_days']} 天；"
                f"病案填报 {facts['derived']['reported_los_days']} 天；"
                f"首页填报 {facts['derived']['home_page_los_days']} 天"
            ),
            focus=[focus_review],
        )
        if facts["derived"]["los_delta"] != 0 or facts["derived"]["home_los_delta"] != 0
        else None,
        candidate(
            "RULE_EFFECTIVE_GAP",
            "部分编码规则晚于出院日生效，适用版本待核实",
            "rule_version",
            "R-LOS-01",
            ["S2", "S4"],
            [key for key, item in evidence.items() if item["section"] == "规则版本"][:1]
            or list(evidence)[-1:],
            f"晚于出院日生效规则 {', '.join(after_discharge)}；出院日 {record['discharge_date']}",
            focus=[focus_review],
        )
        if after_discharge
        else None,
        candidate(
            "EVIDENCE_SECTION_GAP",
            "必需病案文书不完整，编码依据无法闭环",
            "evidence",
            "R-SECTION-01",
            ["S1"],
            [
                key
                for key, item in evidence.items()
                if item["section"] in set(record["required_sections"])
            ][:4]
            or list(evidence),
            f"必需文书 {len(record['required_sections'])} 类；缺失 {', '.join(needed_sections)}",
            focus=[focus_code],
        )
        if needed_sections
        else None,
    ]


def build_draft(case: dict[str, Any]) -> dict[str, Any]:
    facts = build_hard_facts(case)
    evidence_items = build_evidence(
        case, facts, {item["id"]: item for item in case["record"]["evidence"]}
    )
    candidates_all = build_candidates(
        case, facts, {item["id"]: item for item in case["record"]["evidence"]}
    )
    candidates = [item for item in candidates_all if item]
    return {
        "schema_version": "0.2",
        "status": "facts_ready",
        "stage": "phase_b",
        "artifact_kind": ARTIFACT_KIND,
        "model_task": MODEL_TASK,
        "case_id": facts["case_id"],
        "input_sha256": facts["input_sha256"],
        "hard_facts": facts,
        "hard_facts_sha256": sha256_value(facts),
        "evidence": evidence_items,
        "evidence_count": len(evidence_items),
        "candidates": candidates,
        "candidate_count": len(candidates),
        "code_catalog": {item["code"]: item["text"] for item in case["code_catalog"]},
        "critical_diff_ids": [item["diff_id"] for item in candidates if item["critical"]],
        "all_diff_ids": [item["diff_id"] for item in candidates_all if item],
        "notice": (
            "规则已逐条核对编码目录、病案证据、首页勾稽、主诊断顺序、操作关联、住院天数和规则版本；"
            "模型只能从给定差异候选中选择、判断、排序并提出可核对修订候选，"
            "不得改写编码、日期、天数或自行新增差异。所有结果均须病案编码专业人员在授权范围内复核。"
        ),
    }
