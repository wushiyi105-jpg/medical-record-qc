# 构建状态

- 阶段：C 自检完成（本地实现 + 合成 HTTP 通过，远端同 SHA CI 待跑）
- 建仓时间：2026-12-10T01:10:55+08:00
- 版本：`0.4.0`
- 阶段 B 基线：`6701c7e`，CI `48502521760`，3.10/3.12 各 64 tests
- 阶段 C 模型闭环：8 只读工具 + tool-or-final 规划 + 四能力 + 人工确认 + JSON/Markdown
- 当前可运行：CLI `intake/agent/review/confirm/show/export/doctor`；Web 7 页与 API；BYOK
- 本地验证：`ruff check` 全绿；`compileall` 通过；合成 HTTP 冒烟 7 路由 200、agent 4 步 3 工具、确认入库、JSON 29537B / MD 8575B、BYOK 掩码与 502
- 未在本机运行：项目 pytest/E2E；测试数量为静态计数，正式结果以远端 CI 为准
- 下一步：提交并推送，获取同 SHA 的 3.10/3.12 CI、JUnit 与合成证据，再写正式报告
- 限制：仅合成病案与合成模型输出，无真实病案、真实 ICD 目录或真实模型效果；截图见报告
