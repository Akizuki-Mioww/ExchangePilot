# ExchangePilot API 接口契约（P0 + P1）

> 契约源码：`backend/schemas/` 与 `frontend/src/types/index.ts`。任何字段变动必须三端同步更新。

## 0. 通用约定

- **Base URL**：本地单命令启动后为 `http://127.0.0.1:8000`
- **编码与格式**：UTF-8 JSON（`/api/parse-notice` 同时支持 `multipart/form-data` 文件上传与 `application/json`）
- **运行时 API Key 透传（可选）**：支持通过请求头 `X-LLM-API-Key`、`X-LLM-Base-Url`、`X-LLM-Model` 传入，仅在当次请求内存中使用，绝不落盘、绝不记录日志。
- **四态核验枚举（`EligibilityStatus`）**：
  - `ELIGIBLE`：满足已知条件
  - `NOT_ELIGIBLE`：暂不满足
  - `NEEDS_VERIFICATION`：待核实
  - `NOT_APPLICABLE`：不适用

---

## 1. 系统与样例辅助接口

### `GET /api/health`
检查后端、SQLite 项目数量、静态资源与当前 AI 运行模式（`ONLINE_AI` / `NO_KEY_DEMO`）。

### `GET /api/fixtures/default-profile`
返回默认个人申请档案样例（岭南学院金融学大二，GPA 3.2/4.0，雅思 6.0 / 写作 5.5）。

### `GET /api/fixtures/sample-notice`
返回视图 2 一键演示用的样例通知原文文本与元信息。

---

## 2. 七大核心业务接口

### 2.1 `GET /api/projects`（对应 `search_projects`）
按条件筛选 SQLite 项目库。

- **Query 参数（均可选）**：
  - `region`：国家/地区模糊匹配（如 `新加坡`、`欧洲`）
  - `college`：适用学院筛选（如 `岭南学院`）
  - `project_type`：`校级` | `院级`
  - `application_status`：`开放` | `截止` | `尚未开放` | `状态待核实`
  - `is_historical_batch`：`是` | `否` | `未知`
  - `academic_term`：学期关键字（如 `2026秋`）
  - `keyword`：院校/项目名/备注关键词
- **响应（`ProjectListResponse`）**：
  ```json
  {
    "total": 3,
    "items": ["<ProjectRecord 20字段完整对象>"],
    "contains_demo_fixtures": true,
    "note": "当前包含演示样例项目（非最终核验库）..."
  }
  ```

### 2.2 `POST /api/parse-notice`（对应 `parse_notice`）
解析用户上传的 PDF/Word/Excel/图片/纯文本通知，或在无 Key 模式下按需加载明确标注的预存样例解析结果。

- **请求方式 A（`multipart/form-data`）**：
  - `file`：上传文件（放行白名单：`.pdf` / `.docx` / `.xlsx` / `.txt` / `.png` / `.jpg` / `.jpeg` / `.webp`）
  - `raw_text`：可选纯文本
  - `source_url`、`notice_version`：可选来源元数据
  - `use_cached_sample`：`"true"` / `"false"`
- **请求方式 B（`application/json`，`ParseNoticeRequest`）**：
  ```json
  {
    "raw_text": "关于选拔 2026 年秋季学期赴某大学交换生的通知...",
    "source_url": "https://...",
    "notice_version": "2026秋 v1.0",
    "use_cached_sample": false
  }
  ```
- **响应（`ParseNoticeResponse`）**：
  - `mode`：`"LIVE_AI"` | `"CACHED_SAMPLE"` | `"UNAVAILABLE_NO_KEY"` | `"DOCUMENT_ERROR"`
  - `is_live_ai`、`is_cached_sample`、`source_label`、`message`
  - `draft_project`：`ProjectRecord | null`（无 Key 实时解析时固定为 `null`，绝不伪造）
  - `needs_manual_review`：`boolean`（图片/扫描件视觉识别、解析异常或硬性条件未命中原文证据时强制为 `true`）
  - `uncertain_fields`：`UncertainFieldItem[]`（高亮不确定项与冲突条款）
  - `warnings`：`string[]`（透传文档解析与证据回查预警提示）

### 2.3 `POST /api/check-eligibility`（对应 `check_eligibility`）
执行确定性硬性条件核验，返回四态结果、逐维度缺口和关联字段级原文证据。

- **请求（`CheckEligibilityRequest`）**：
  ```json
  {
    "profile": "<StudentProfile>",
    "project_ids": ["DEMO-SYSU-2026F-01"],
    "session_projects": ["<可选：会话内人工复核后的临时 ProjectRecord>"]
  }
  ```
- **响应（`CheckEligibilityResponse`）**：
  - `results`：`ProjectEligibilityResult[]`（含 `overall_status`、`summary`、`gaps`、`verification_notes`、`checks`、`evidence`、`missing_reasons`）
  - `summary_counts`：`{ "ELIGIBLE": 0, "NOT_ELIGIBLE": 1, "NEEDS_VERIFICATION": 1, "NOT_APPLICABLE": 1 }`
  - `evaluated_at`、`disclaimer`

### 2.4 `POST /api/check-timeline`（对应 `check_timeline`）
基于截止日、语言补交截止日、预计出分日、是否允许补交及交换起止年月，生成合并时间轴并检测冲突与学期重叠。

- **请求（`CheckTimelineRequest`）**：`{ "profile": ..., "project_ids": null, "session_projects": [] }`
- **响应（`CheckTimelineResponse`）**：
  - `events`：`TimelineEvent[]`（按日期升序）
  - `conflicts`：`TimelineConflict[]`（`SCORE_AFTER_DEADLINE`、`LATE_LANGUAGE_UNKNOWN`、`SCORE_EXPIRED`、`TERM_OVERLAP`、`MISSING_DATE`、`TIGHT_DEADLINE`）
  - `project_timelines`：`ProjectTimelineSummary[]`

### 2.5 `POST /api/simulate`（对应 `simulate_conditions`）
接收 What-if 假设调整后的 GPA、语言成绩或预计出分日期，确定性重跑核验与排期逻辑，并高亮“新增满足条件”项目。

- **请求（`SimulateRequest`）**：
  ```json
  {
    "base_profile": "<StudentProfile>",
    "overrides": {
      "gpa": 3.5,
      "language_test_type": "IELTS",
      "language_total_score": 6.5,
      "language_level": null,
      "language_subscores": { "writing": 6.0 },
      "expected_score_release_date": "2026-03-28"
    },
    "project_ids": null,
    "session_projects": []
  }
  ```
- **响应（`SimulateResponse`）**：
  - `simulated_profile`、`diffs`（含 `before_status`、`after_status`、`newly_eligible`、`resolved_gaps`、`remaining_gaps`、`after_result`）
  - `newly_eligible_ids`、`before_summary_counts`、`after_summary_counts`、`timeline_after`

### 2.6 `POST /api/generate-plan`（对应 `generate_plan`）
输出严格按 **原文事实 / AI 推断 / 待核实项** 三栏划分的申请行动清单。

- **请求（`GeneratePlanRequest`）**：`{ "profile": ..., "project_ids": null, "session_projects": [] }`
- **响应（`GeneratePlanResponse`）**：
  - `mode`：`"LIVE_AI"` | `"RULE_BASED_NO_KEY"`
  - `mode_label`、`overview`
  - `source_facts`：`PlanItem[]`（始终由确定性规则与排期引擎生成）
  - `ai_inferences`：`PlanItem[]`（无 Key 时使用明确标注的规则模板推导）
  - `items_to_verify`：`PlanItem[]`（始终由确定性缺失/历史/冲突检测生成）
  - `disclaimer`、`generated_at`

### 2.7 `POST /api/verify-evidence`（对应 `verify_evidence`）
校验项目关键核验字段是否均有关联原文摘录（`quote`）或明确缺失标注（`missing_reasons` / `is_missing=true`）。

- **请求（`VerifyEvidenceRequest`）**：`{ "project_id": "DEMO-SYSU-2026F-01" }` 或 `{ "project": { ... } }`
- **响应（`VerifyEvidenceResponse`）**：
  - `project_id`、`passed`、`coverage_ratio`、`total_checked`、`verified_count`、`missing_annotated_count`、`unverified_count`、`conflict_count`、`items`、`summary`

---

## 3. P1 可选增强接口

### 3.1 `POST /api/agent/chat`（轻量原生 Function Calling 助手抽屉）
作为 P0 固定确定性管线的可选对话式增强入口，仅使用原生 OpenAI SDK `tools` / `tool_calls` 协议编排 **5 个后端确定性工具**（`search_projects`、`check_eligibility`、`check_timeline`、`simulate_what_if`、`get_project_evidence`），不修改或绕过规则引擎与排期引擎，内置 `max_steps=5` 防死循环上限与录取承诺词过滤。

- **请求头（可选）**：`X-LLM-API-Key`、`X-LLM-Base-Url`、`X-LLM-Model`（仅内存透传）
- **请求（`AgentChatRequest`）**：
  ```json
  {
    "profile": "<StudentProfile>",
    "messages": [
      { "role": "user", "content": "如果雅思写作提到 6.0 会多出哪些机会？" }
    ],
    "session_projects": ["<可选：会话内临时 ProjectRecord，不写库>"],
    "project_ids": null
  }
  ```
- **响应（`AgentChatResponse`）**：
  - `mode`：`"LIVE_AI"` | `"UNAVAILABLE_NO_KEY"` | `"ERROR"`（无 API Key 时固定返回 `UNAVAILABLE_NO_KEY`，绝不伪造对话或工具轨迹）
  - `mode_label`、`reply`（已自动过滤“稳录/必过/保录/保证录取”等绝对承诺）
  - `tool_trace`：`ToolCallTraceItem[]`（按执行顺序记录 `step`、`tool_name`、`arguments_summary`、`result_summary`、`elapsed_ms`、`ok`）
  - `steps_used`、`max_steps_reached`、`model`、`disclaimer`、`generated_at`

### 3.2 `POST /api/notify/feishu`（P2 可选飞书自定义机器人高风险预警推送）
将当前排期引擎产出的高风险预警与关键截止日摘要封装为飞书交互卡片并推送到用户提供的自定义机器人 Webhook。

- **安全与隐私红线**：
  - 严格 SSRF 白名单：仅允许 `https://open.feishu.cn/open-apis/bot/v2/hook/<token>` 或 `https://open.larksuite.com/open-apis/bot/v2/hook/<token>` 前缀，禁止 HTTP、内网/任意域名、用户信息段、非标准端口、查询参数与重定向跟随；非法地址直接返回 `HTTP 400`。
  - Webhook URL 仅在当次请求内存中使用，**严禁落盘、严禁写日志、严禁在响应中回显**。
- **请求（`FeishuNotifyRequest`）**：
  ```json
  {
    "webhook_url": "https://open.feishu.cn/open-apis/bot/v2/hook/<token>",
    "title": "ExchangePilot 交换排期高风险预警",
    "profile_summary": "岭南学院 · 金融学 · 2024级（大二）· 目标 2026秋",
    "conflicts": ["<TimelineConflict>"],
    "project_timelines": ["<ProjectTimelineSummary>"],
    "only_high_risk": true,
    "what_if_enabled": false
  }
  ```
- **响应（`FeishuNotifyResponse`）**：
  - `ok`、`status_code`、`sent_alerts_count`、`sent_projects_count`、`message`、`sent_at`
