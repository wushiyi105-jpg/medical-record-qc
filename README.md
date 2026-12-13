# 病案质控

病案编码专岗工具（对标 record-coding-evidence）。面向已去标识病案的编码差异核对：程序先算可复算硬事实和候选，运行时模型在候选中给出优先级、严重度与可核对修订建议，最后由病案编码专业人员确认。

## 当前阶段

阶段 C 已完成：运行时模型通过只读工具先查编码证据，再按 tool-or-final 协议写出 `summary`、`stance`、`focus_refs` 与 3–5 项修订候选；规划轨迹逐步记录工具、参数、观测 SHA 与理由。输出经候选、关键差异、来源、证据、编码与数字门禁后由病案编码专业人员确认，生成不可改写的正式“编码差异修订单”，支持 JSON/Markdown 导出。工作台为 7 页（落地、工作台、修订单库、详情、模型对照、AI 设置、帮助），模型地址与 Key 由用户在本机设置。

本仓仅使用合成样例，不包含真实病案、真实 ICD 目录或官方规则；样例与模型输出不代表临床、编码、报销或法律结论。

## 核心模型任务

> 识别主诊断与编码证据不一致处并提出可核对修订候选

正式产物：编码差异修订单

模型只能做语义判断和候选内选择，不能新增候选、改写硬事实、编造编码或来源。金额、比率、阈值、资格、住院天数等硬条件由程序先算；无模型、超时、非法输出、未知引用或确认篡改时显式失败，不伪造成功。

## 处理流程

1. `intake`：校验去标识与隐私字段、日期、文书、编码目录、证据引用和首页字段，计算硬事实与差异候选。
2. `agent`：运行时模型逐轮只做两件事——调用一个只读工具（`case_profile`/`diagnosis_detail`/`code_lookup`/`home_page_detail`/`metric_lookup`/`candidate_detail`/`evidence_lookup`/`rule_lookup`），或给出最终修订单；最多 5 步，final 前必须成功调用工具。轨迹与观测 SHA 一并写入 bundle。
3. `review`（旧一步式对照）：单轮调用模型，从候选中选择并给出修订候选；保留用于前后对照。
4. `confirm`：重新核算输入、硬事实、模型输出与规划轨迹 SHA，写入 SQLite，返回 `status=confirmed` 的正式对象。
5. `show` / `export`：回读或导出 JSON / Markdown；Web 工作台可完成同一闭环。

## 快速开始

```bash
python -m venv .venv
. .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
cp .env.example .env        # 填入合成或自备模型端点，不要提交真实 Key
python -m medical_record_qc intake --input examples/medical-record-qc-case.json --out draft.json
python -m medical_record_qc agent --input examples/medical-record-qc-case.json --out review.json
python -m medical_record_qc confirm --bundle review.json
python -m medical_record_qc show --review-id <id>
uvicorn medical_record_qc.iface.web:app --reload
```

- CLI 退出码：输入错误 `2`；无模型 `3`；模型调用/规划/输出失败 `5`；确认失败 `4`。
- Web：`/` 落地、`/app` 工作台、`/records` 修订单库、`/assistant` 模型对照、`/settings/ai` BYOK、`/help`；接口 `POST /api/intake`、`POST /api/agent`、`POST /api/review`（旧对照）、`POST /api/confirm`、`GET /api/reviews/{id}`、`GET /api/stats`、`GET/POST /api/settings`、`POST /api/settings/probe|clear`、`GET /download/{id}.json|md`、`GET /healthz`。
- Web 失败语义：无模型 `503`，模型传输失败 `502`，非法规划/输出或确认失败 `422`。

## 输入样例

`examples/medical-record-qc-case.json` 为合成病案，包含来源 S1–S4、编码目录、规则版本和证据。`examples/synthetic-model-output.json` 是仅用于契约测试的合成模型输出，不代表真实模型效果。

## 目录

```text
medical_record_qc/
  domain/       输入校验、硬事实、候选、模型门禁、存储、确认与导出
  iface/        Typer CLI / FastAPI Web
  templates/    单页工作台
examples/       合成病案与合成模型输出
docs/           商用标准、AI 能力边界、构建状态
tests/          契约、模型门禁与 CLI/Web 流程测试
```

## 开发边界

- Python 3.10+；依赖用途与运行/开发区分见 `pyproject.toml`。
- 不在仓库内提交真实 Key；`.env.example` 仅列变量名。
- 合成 OpenAI 兼容 HTTP 端点只验证传输与门禁，不证明真实模型效果。
- 商用标准全文见 `docs/PRODUCT_STANDARD.md`，能力边界见 `docs/AI_CAPABILITIES.md`。

## 作者

Alistair Monroe · GitHub @wuAlistair Monroe105-jpg · ValterRandy@outlook.com
