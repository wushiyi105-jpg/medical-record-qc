# 构建状态

- 阶段：B 基础闭环（本地实现完成，远端同 SHA CI 待跑）
- 建仓时间：2026-12-10T01:10:55+08:00
- 版本：`0.2.0`
- 基础模型闭环：已实现，本地合成 smoke 通过
- 最终自检：未开始（阶段 C 未开展）
- 当前可运行：CLI `intake/review/confirm/show/export/doctor`、Web 工作台与 API、JSON/Markdown 导出
- 本地验证：`ruff check` 全绿；`compileall` 通过；合成样例产出 `facts_ready` 8 候选 / 3 关键差异；合成 HTTP 模型输出 `validated`；确认后 `confirmed`，输入/硬事实/模型输出 SHA 可复算
- 未在本机运行：项目 pytest/E2E；测试数量为静态计数，正式结果以远端 CI 为准
- 下一步：提交并推送，获取同 SHA 的 3.10/3.12 CI、JUnit 与合成证据，再写正式报告
- 限制：仅合成病案与合成模型输出，无真实病案、真实 ICD 目录或真实模型效果；无浏览器截图/手机视口证据
