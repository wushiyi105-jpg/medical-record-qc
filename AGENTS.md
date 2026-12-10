# AGENTS.md

本仓属于 `next40-20261210`，任务 ID `next40-05-medical-record-qc-20261210`。

## 必读

1. `docs/PRODUCT_STANDARD.md`：立项与商用交付标准。
2. `docs/AI_CAPABILITIES.md`：本仓模型任务、规则边界与当前阶段。
3. `docs/BUILD_STATUS.md`：当前构建事实，不得把骨架写成完成。

## 工程入口

- CLI：`python -m medical_record_qc intake --input examples/medical-record-qc-case.json --out draft.json`
- 模型复核：`python -m medical_record_qc review --input examples/medical-record-qc-case.json --out review.json`
- 人工确认：`python -m medical_record_qc confirm --bundle review.json`
- Web：`uvicorn medical_record_qc.iface.web:app`
- 测试：`pytest -q`
- 静态检查：`ruff check .`

## 当前状态

阶段 B 基础闭环已实现：规则产出硬事实与候选，模型在候选内选择并给出修订候选，经门禁后人工确认并写入 SQLite，支持 JSON/Markdown 导出。样例与合成模型输出仅为合成数据，不代表真实病案、ICD 目录或真实模型效果。

## 硬约束

- 模型必须参与正式核心结果；规则只能完成可复算硬事实，不能假装模型成功。
- 模型不得新增候选、改写硬事实、编造编码或来源；数字必须逐字回溯硬事实、候选或目录。
- 无 Key、超时、非法输出、未知引用或确认篡改时保留失败状态和输入草稿。
- 不使用真实 Key 提交或截图；合成端点与真实模型效果分开记录。
- 不 fork、不导入第三方仓库历史、不复制成品改标。
