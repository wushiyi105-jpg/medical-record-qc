"""Markdown rendering for confirmed medical_record_qc coding-review records."""

from __future__ import annotations

from typing import Any

STANCE_LABELS = {
    "revise_candidates": "提出修订候选",
    "query_evidence": "需补充证据后复核",
    "mixed": "修订与补证并行",
    "insufficient_evidence": "证据不足，暂不修订",
}
SEVERITY_LABELS = {"low": "低", "medium": "中", "high": "高"}


def _cell(value: Any) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ")


def render_markdown(record: dict[str, Any]) -> str:
    facts = record["hard_facts"]
    metrics = facts["metrics"]
    review = record["review"]
    candidates = {item["diff_id"]: item for item in record["candidates"]}
    evidence = {item["ref"]: item for item in record["evidence"]}
    selected = set(record["selected_diff_ids"])

    lines = [
        f"# {record['title']} · 编码差异修订单",
        "",
        f"- 正式对象 ID：`{record['review_id']}`",
        f"- 状态：`{record['status']}`",
        f"- 病案号：{facts['record']['record_id']}",
        f"- 入院 / 出院：{facts['record']['admission_date']} / {facts['record']['discharge_date']}",
        f"- 适用地区 / 数据基准日：{record['jurisdiction']} / {record['data_as_of']}",
        f"- 合成数据：{'是' if record['synthetic'] else '否'}",
        f"- 输入 SHA-256：`{record['input_sha256']}`",
        f"- 硬事实 SHA-256：`{record['hard_facts_sha256']}`",
        f"- 模型输出 SHA-256：`{record['model_output_sha256']}`",
        "",
        "## 1. 硬事实",
        "",
        "| 指标 | 数值 | 来源 |",
        "| --- | --- | --- |",
    ]
    for key in (
        "main_diagnosis",
        "secondary_diagnoses",
        "home_page",
        "computed_los",
        "documented_los",
        "home_page_los",
        "procedures",
        "required_sections",
        "rule_versions",
        "specificity_options",
    ):
        metric = metrics[key]
        lines.append(
            f"| {_cell(metric['label'])} | {_cell(metric['display'])} | "
            f"{_cell(metric['source_id'])} / {_cell(metric['source_version'])} |"
        )
    lines.extend(
        [
            "",
            "## 2. 模型判断",
            "",
            f"- 处理立场：**{STANCE_LABELS.get(review['stance'], review['stance'])}**",
            f"- 摘要：{review['summary']}",
            f"- 关注点覆盖：{'；'.join(review['focus_refs'])}",
            "",
            "## 3. 差异与修订候选（按模型优先级）",
            "",
        ]
    )
    for item in review["items"]:
        candidate = candidates[item["diff_id"]]
        lines.extend(
            [
                f"### {item['priority']} · {candidate['title']}",
                "",
                f"- 差异 ID：`{item['diff_id']}`；严重度："
                f"{SEVERITY_LABELS.get(item['severity'], item['severity'])}",
                f"- 适用规则：`{candidate['rule_id']}` {candidate['rule_title']}；"
                f"来源 {candidate['rule_source_id']}，生效 {candidate['rule_effective_date']}",
                f"- 规则事实：{candidate['metric_display']}",
                f"- 模型发现：{item['finding']}",
                f"- 修订候选：{item['proposed_action']}",
                f"- 修订后代码：{item['proposed_code'] or '不涉及代码变更'}",
                f"- 修订后名称：{item['proposed_text'] or '不涉及名称变更'}",
                f"- 判断依据：{item['rationale']}",
                f"- 来源：{', '.join(item['source_refs'])}",
                "- 病案证据：",
            ]
        )
        for ref in item["evidence_refs"]:
            evidence_item = evidence[ref]
            lines.append(f"  - `{ref}` {evidence_item['label']}：{evidence_item['display']}")
        lines.append("")

    deferred = [item for item in record["candidates"] if item["diff_id"] not in selected]
    lines.extend(["## 4. 未纳入候选", ""])
    if deferred:
        for item in deferred:
            lines.append(
                f"- `{item['diff_id']}` {item['title']}："
                f"{item['metric_display']}（保留在原始候选表中待复核）"
            )
    else:
        lines.append("- 无，全部候选均已纳入。")
    lines.extend(
        [
            "",
            "## 5. 来源登记",
            "",
            "| 来源 | 版本 | 类型 | 备注 |",
            "| --- | --- | --- | --- |",
        ]
    )
    for source in record["sources"]:
        lines.append(
            f"| {_cell(source['id'])} {_cell(source['name'])} | {_cell(source['version'])} | "
            f"{_cell(source['kind'])} | {_cell(source.get('note', ''))} |"
        )
    lines.extend(
        [
            "",
            "## 6. 模型运行与边界",
            "",
            f"- 运行 ID：`{record['model_run']['run_id']}`",
            f"- 模型：{record['model_run']['model']}；provider={record['model_run']['provider']}",
            f"- 请求 SHA-256：`{record['model_run']['request_sha256']}`",
            f"- 输出 SHA-256：`{record['model_run']['output_sha256']}`",
            "",
            record["boundary"],
            "",
            "> 本修订单记录规则核对与运行时模型候选，不替代病案编码专业人员复核，"
            "也不代表 Codex 审核通过。",
        ]
    )
    return "\n".join(lines) + "\n"
