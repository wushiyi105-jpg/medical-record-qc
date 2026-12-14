# 阶段 C 自检（2026-12-12）

- 批次：`next40-20261210`
- 任务：`next40-05-medical-record-qc-20261210`；第3轮修复 `next40-05-medical-record-qc-fix-9bcd4b5-20261214`
- 版本：`0.4.1`
- 自评：**85 / 100**

## 0.4.1 MRQ-R1/R2/R3 修复自检（2026-12-14）

- `ruff check .` 全绿；`compileall` 通过。
- 合成 HTTP 冒烟（`TestClient` + 本地脚本化模型端点，不用真实 Key）：固定输入 A/B 两份合法 final 分别 5/4 项确认，review_id、输出 SHA 和下载 JSON/Markdown 均不同；失败工具 `metric_lookup` 后改查 `case_profile` 可恢复确认；设置页保存 A→业务走 A，保存 B→业务走 B，清应用 Key 后业务不再发送 Bearer。
- 未在本机运行项目 pytest/E2E；正式用例、JUnit 与 `test-evidence/` 以远端同 SHA CI 为准。

| 维度 | 分 | 依据 |
| --- | --- | --- |
| 业务闭环 | 25 / 30 | 规则硬事实 8 项指标、8 个候选（3 关键）、证据链、确认入库、JSON/Markdown 导出；无真实病案与真实 ICD 目录，扣 5 |
| 四能力 | 20 / 20 | 判断（候选内 3–5 项、关键覆盖、关注点）、解释（逐步轨迹 + reason）、生成（摘要与条目、编码受目录约束）、规划（tool-or-final 5 步、final 前成功工具） |
| UI | 14 / 15 | 7 页真实路由、1280/390 无横向溢出、44px 控件、堆叠表格；无 dark mode 与键盘全流程，扣 1 |
| 可靠性 | 13 / 15 | 未知工具/缺参多参/步数超限/漏关键/篡改/坏端点/坏输入均有显式失败；模型传输仅重试一次；未有并发压测，扣 2 |
| 文档 | 13 / 15 | README、CHANGELOG、PAGES、SELF_CHECK、AI_CAPABILITIES、BUILD_STATUS、报告；无真实模型效果对比数据，扣 2 |

## 本地验证（掉线前已完成，恢复后复核）

- `ruff check medical_record_qc tests` 全绿；`compileall` 通过。
- 合成 HTTP 冒烟（`TestClient` + 本地脚本化模型端点，不用真实 Key）：
  - `/`、`/app`、`/records`、`/assistant`、`/settings/ai`、`/help`、`/healthz` 全 200；`/static/app.css` 200。
  - 硬事实候选 8、关键 3；agent 4 步、3 次工具（case_profile → diagnosis_detail → home_page_detail → final）。
  - 四能力齐备；确认后 `stage=agent`，`plan.summary.output_sha256 == model_output_sha256`。
  - 详情页含“规划轨迹”；JSON 29537B、Markdown 8575B；`/api/stats` records=1。
  - BYOK：掩码 `••••9999`、坏端点探测 502、清除后无 Key；坏输入 422。
  - 旧 `/api/review` → `/api/confirm` 流程仍 `confirmed`，且首页同时含“编码差异修订单”与 `/api/review`。

## 未做

- 未在本机运行项目 pytest/E2E；测试数量与结果以远端同 SHA CI 为准。
- 未使用真实病案、真实 ICD 目录、真实模型；截图与 CI 证据见后续报告。
