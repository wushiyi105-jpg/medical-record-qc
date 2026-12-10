# AI 能力边界

- 批次：`next40-20261210`
- 任务 ID：`next40-05-medical-record-qc-20261210`
- 当前阶段：B（基础闭环）
- 核心模型任务：识别主诊断与编码证据不一致处并提出可核对修订候选
- 正式产物：编码差异修订单

## 模型职责

运行时模型接收程序生成的硬事实、10 个固定候选、来源、编码目录、证据和 `user_focus`，输出：

- `summary`：不超过 500 字的复核摘要；
- `stance`：`revise_candidates` / `query_evidence` / `mixed` / `insufficient_evidence`；
- `focus_refs`：逐字覆盖用户关注点；
- `items`：3–5 项，每项含 `diff_id`、`priority`、`severity`、`finding`、`proposed_action`、`proposed_code`、`proposed_text`、`rationale`、`source_refs`、`evidence_refs`。

模型只能从候选中选择，不能新增候选、改写硬事实或编造编码/来源。正式对象必须经过人工确认；确认时重新核算输入、硬事实和模型输出 SHA。

## 门禁

- 候选子集：`diff_id` 必须来自程序候选。
- 关键覆盖：`critical_diff_ids` 必须全部出现在 `items`。
- 关注点：`focus_refs` 必须精确覆盖 `user_focus`。
- 优先级：降序排列，1–5。
- 来源与证据：必须是候选 `source_ids` / `evidence_ids` 的子集，且证据来源必须同时列入 `source_refs`。
- 编码：`proposed_code` 必须是候选 `allowed_codes`；`proposed_text` 必须与目录文本逐字一致；无代码时不得给名称。
- 数字：输出中的阿拉伯数字和百分数必须能在硬事实、候选或目录文本中逐字回溯。

## 规则职责与硬事实

编码规则、首页勾稽、主诊断一致性和住院天数由程序先算，包括：

- 按入院/出院日期核算天数与首页填报差异；
- 主诊断目录文本与证据命中、证据支持的更具体编码；
- 主诊断资源强度与其他诊断最高资源强度；
- 首页诊断/操作勾稽、操作缺证、操作关联诊断序号；
- 必需文书缺失、晚于出院日生效的规则。

## 失败语义

- 无模型配置：CLI 退出 3；Web `503`。
- 模型传输失败：CLI 退出 5；Web `502`。
- 非法模型输出：CLI 退出 5；Web `422`。
- 确认失败或篡改：CLI 退出 4；Web `422`。
- 输入校验失败：CLI 退出 2；Web `422`。

## 当前证据与限制

- 已实现：去标识/隐私校验、硬事实、10 个候选、合成 OpenAI 兼容 HTTP 调用、模型门禁、SQLite 持久化、人工确认、JSON/Markdown 导出、CLI/Web 工作台、契约/流程测试。
- 已有本地 smoke：合成样例 `facts_ready`、8 个候选、3 个关键差异；合成 HTTP 模型输出 `validated`；确认后 `confirmed`，三项 SHA 可复算。
- 未有：真实病案、真实 ICD 目录/官方规则、真实模型效果证明、浏览器截图或手机视口证据。
- 本页及产物不构成临床诊断、治疗、报销、编码或法律结论。
