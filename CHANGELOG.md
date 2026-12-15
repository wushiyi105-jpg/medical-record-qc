# Changelog

## Unreleased

- CI 补 G4 安装子项：wheel 装进独立 venv 后，从非源码工作目录经正式入口跑 `agent/confirm/show/export`，使用 loopback 合成端点与合成病案，并上传请求/回复、产物、哈希、环境与日志。
- 更新 `docs/BUILD_STATUS.md`：移除旧“远端同 SHA CI 待跑”，写明 wheel 全链与 L3 仍待真实模型/G5 材料。
- 仅 CI 与文档变更，产品入口和行为不变，版本仍为 `0.4.1`。

## 0.4.1 - 2026-12-14

- 修复 MRQ-R1：确认阶段重算 draft 并逐工具重放成功/失败轨迹，重算观测 SHA、summary、explanation 与 capabilities；stage/version 与 base/agent 结构绑定，base 拒绝携带 plan/capabilities/explanation，agent 必须带 plan 并核 request SHA、decisions。
- 修复 MRQ-R2：每次业务、设置页和探测实时解析有效配置；外部非空 `LLM_*` 优先，否则应用数据库。保存/清除应用 Key 不再写入进程环境，页面同时展示应用保存值、生效值和来源。
- 修复 MRQ-R3：store 唯一键改为 `(case_id, input_sha256, output_sha256)` 并迁移旧表；新增固定输入双合法 final 实际 JSON/Markdown/plan/模型交换/manifest 证据、工具失败恢复证据和两合成端点设置即时生效测试；CI 上传 `test-evidence/`。
- 版本 0.4.1；0.4.0 不移动、不重推。

## 0.4.0 - 2026-12-12

- 阶段 C：新增 8 个只读工具与 tool-or-final 规划协议（最多 5 步，final 前必须成功查工具），规划轨迹记录工具、参数、理由、观测 SHA 与错误。
- 运行时模型改为真实参与核心任务：先查病案/诊断/首页/编码/证据/规则，再在已触发差异中选 3–5 项，输出判断、解释、生成与规划四能力产物；旧 `/api/review` 一步式接口保留用于对照。
- 新增 BYOK 设置（SQLite 单行存储、密封 Key、尾四位掩码、连通性探测后恢复环境变量）。
- 工作台扩为 7 页（落地、工作台、修订单库、详情、模型对照、AI 设置、帮助），新增静态样式与前端脚本，1280/390 两档视口。
- 确认阶段复算规划轨迹与观测 SHA；agent 记录保存 stage/plan/capabilities/explanation。
- 新增阶段 C 测试（工具契约、规划门禁、确认篡改、页面与设置）与 `docs/PAGES.md`、`docs/SELF_CHECK.md`。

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
