# 构建状态

- 阶段：C 自检完成 + wheel 外部安装全链（CI 覆盖；同 SHA 结果以 GitHub Actions run 为准）
- 建仓时间：2026-12-10T01:10:55+08:00
- 版本：`0.4.1`
- 阶段 B 基线：`6701c7e`，CI `48502521760`，3.10/3.12 各 64 tests
- 阶段 C 模型闭环：8 只读工具 + tool-or-final 规划 + 四能力 + 人工确认 + JSON/Markdown
- 当前可运行：CLI `intake/agent/review/confirm/show/export/doctor`；Web 7 页与 API；BYOK
- 本地验证：`ruff check` 全绿；`compileall` 通过；合成 HTTP 冒烟双合法 final 5/4 项各自确认、失败恢复与下载通过
- 远端验证：3.10/3.12 matrix 跑 pytest、JUnit 与合成证据；wheel 外部安装；从非源码工作目录经正式入口跑 `agent/confirm/show/export`；Web `/healthz` 与 `/api/intake` smoke
- 未在本机运行：项目 pytest/E2E；测试数量与业务链以远端 CI 为准
- 当前 L3：G2 工程范围有证据；G4 安装子项由 wheel full-chain job 提供证据，是否通过以该 job 结果和 Codex 独立复核为准；G1/G3/G5 仍需授权真实模型与真实采用材料
- 下一步：等待 Codex 复核样板；G1–G5 未独立全 PASS 前批量门槛保持关闭
- 限制：仅合成病案与合成模型输出，无真实病案、真实 ICD 目录或真实模型效果；截图见报告
