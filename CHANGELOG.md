# Changelog

## 0.3.0 - 2026-12-10

- 命名规范化：仓库 `bingli` 改为 `medical-record-qc`，Python 包改为 `medical_record_qc`，命令行入口、环境变量前缀与样例文件名同步更新。
- 仅重命名与版本号变更，业务规则、模型门禁与导出格式未改。

## 0.2.0 - 2026-12-10

- 阶段 B：实现去标识病案输入校验、硬事实、10 个差异候选与证据链。
- 接入 OpenAI 兼容运行时模型，增加候选/关注点/关键差异/来源/证据/编码/数字门禁。
- 增加 SQLite 幂等持久化、人工确认、输入/硬事实/模型输出 SHA 校验、JSON/Markdown 导出。
- 增加 CLI `intake/review/confirm/show/export/doctor` 与 FastAPI 工作台/API，补齐 503/502/422 失败语义。
- 增加合成模型输出 fixture、模型门禁测试与 CLI/Web 流程测试。

## 0.1.0 - 2026-12-10

- 阶段 A 原创骨架、输入样例、契约测试与基础 CI。
