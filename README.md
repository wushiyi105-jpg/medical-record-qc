# 病案质控

病案编码专岗工具（对标 record-coding-evidence）。面向已去标识病案的编码差异核对：程序先算可复算硬事实和候选，运行时模型在候选中给出优先级、严重度与可核对修订建议，最后由病案编码专业人员确认。

## 当前阶段

阶段 B 基础闭环已实现：规则产出 `facts_ready` 草稿；模型从候选中选择并给出修订候选，输出经候选、来源、证据、编码和数字门禁；人工确认后生成不可改写的正式“编码差异修订单”，支持 JSON/Markdown 导出。

本仓仅使用合成样例，不包含真实病案、真实 ICD 目录或官方规则；样例与模型输出不代表临床、编码、报销或法律结论。

## 核心模型任务

> 识别主诊断与编码证据不一致处并提出可核对修订候选

正式产物：编码差异修订单

模型只能做语义判断和候选内选择，不能新增候选、改写硬事实、编造编码或来源。金额、比率、阈值、资格、住院天数等硬条件由程序先算；无模型、超时、非法输出、未知引用或确认篡改时显式失败，不伪造成功。

## 处理流程

1. `intake`：校验去标识与隐私字段、日期、文书、编码目录、证据引用和首页字段，计算硬事实与差异候选。
2. `review`：调用运行时模型，模型从候选中选择并给出 `summary`、`stance`、`focus_refs` 与 3–5 项修订候选，经门禁校验后生成待确认 bundle。
3. `confirm`：重新核算输入、硬事实和模型输出 SHA，写入 SQLite，返回 `status=confirmed` 的正式对象。
4. `show` / `export`：回读或导出 JSON / Markdown；Web 工作台可完成同一闭环。

## 快速开始

```bash
python -m venv .venv
. .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
cp .env.example .env        # 填入合成或自备模型端点，不要提交真实 Key
python -m medical_record_qc intake --input examples/medical-record-qc-case.json --out draft.json
python -m medical_record_qc review --input examples/medical-record-qc-case.json --out review.json
python -m medical_record_qc confirm --bundle review.json
python -m medical_record_qc show --review-id <id>
uvicorn medical_record_qc.iface.web:app --reload
```

- CLI 退出码：输入错误 `2`；无模型 `3`；模型调用/输出失败 `5`；确认失败 `4`。
- Web：`GET /` 工作台；`POST /api/intake`、`POST /api/review`、`POST /api/confirm`；`GET /api/reviews/{id}`；`GET /download/{id}.json|md`；`GET /healthz`。
- Web 失败语义：无模型 `503`，模型传输失败 `502`，非法模型输出或确认失败 `422`。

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

Xiaomi · GitHub @wushiyi105-jpg · 17612850106
