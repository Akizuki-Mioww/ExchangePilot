# AGENTS.md — ExchangePilot 团队与 AI 编程助手协作开发规范

本文件是 **ExchangePilot（中山大学本科国际交换项目条件核验与排期工作台）** 仓库的强制性协作规则，适用于所有五位组员及任何 AI 编程助手（Claude Code / Codex / Cursor / Antigravity 等）。

---

## 一、架构底线（不可违背）

1. **P0 固定确定性管线原则**
   - 后端使用 **FastAPI 确定性管线** 编排，**严禁引入 LangChain、CrewAI、AutoGen 等复杂自主 Agent 框架**，严禁将产品做成自由对话聊天机器人。
   - **人机分工红线**：
     - 数值比较（GPA 边界、分制保护、语言总分/小分、多语种替代）、日期计算（出分晚于截止、补交规则、学期重叠）、四态状态聚合与 What-if 对比 **必须 100% 由确定性 Python 代码执行**，零模型介入。
     - 运行时 AI 仅用于「新通知结构化抽取」与「个性化规划建议」，且绝不可篡改规则引擎结论，绝不可将主观建议表述为“稳录/必过”等录取承诺。
2. **字段级证据与禁止幻觉**
   - 所有项目硬性条件（适用对象、GPA、语言要求、截止日、补交规则、交换起止年月）必须保留字段级 `evidence`（包含 `quote`、`location`、`source_url`、`notice_version`）。
   - 原文缺失字段必须存为 `null` 并在 `missing_reasons` 与 `evidence` 中写明缺失原因（如 `"原文未提及"`），**严禁虚构原文摘录或猜测门槛**。
   - 正文与附件或不同版本存在冲突时，必须并列保留多条证据（`conflict_flag=true`）并填写 `conflict_note`，未人工确认前不得静默覆盖。
   - 用户上传并人工复核的新通知 **仅加入本次会话比对（`is_session_only=true`）**，严禁直接写入公共 SQLite 项目库。
3. **隐私最小化与密钥安全**
   - 个人档案严禁收集真实姓名、学号、NetID 密码或完整成绩单。
   - API Key **仅通过本地 `.env` 或前端运行时内存弹窗透传**，**严禁提交 `.env` 文件**，严禁将任何 Key 写入源码、日志、测试用例或前端构建产物（`backend/static/`）。
4. **无 Key / 断网优雅降级**
   - 无 API Key 时，必须确保预置样例与已核验项目的资格核验、排期冲突检测、What-if 模拟、证据校验可完整运行。
   - 实时 AI 解析在无 Key 时必须返回 `mode="UNAVAILABLE_NO_KEY"` 与清晰提示，**绝不得伪造实时 AI 抽取结果**；预存样例解析结果必须通过显式开关加载并清晰标注“演示样例（非实时 AI 抽取）”。

---

## 二、五人模块边界与目录归属

每位成员原则上只在自己负责的目录与分支内修改代码；跨模块改动须提交 PR 并由对应负责人交叉评审（Cross-Review）。

| 角色 | 职责定位 | 归属目录与核心文件 | 交叉审查人 |
| --- | --- | --- | --- |
| **组长（系统集成与 AI 负责人）** | 项目统筹、固定管线整合、契约评审、分支合并、异机验收；多格式文档解析、Prompt 调优、防幻觉证据回查、原生 Function Calling 对话主 Agent 与真机评测/对照实验 | `backend/main.py`、`backend/config.py`、`backend/api/`、`backend/schemas/`、`backend/ai/`、`backend/prompts/`、`run.py`、`AGENTS.md`、`docs/architecture.md`、`docs/api_contract.md`、`docs/task_list.md`、`docs/sessions/` | 前端工作台负责人 / 规则与排期引擎负责人 |
| **盲测与报告负责人** | 非组员盲测（U01/U02）招募、独立带测、原始三问表留痕、复测组织及中期/终版项目报告撰写 | `docs/user_testing/`、中期与终版项目报告文档 | 组长（系统集成与 AI 负责人） / 前端工作台负责人 |
| **官方数据与证据库负责人** | 官方通知原件收集、人工核验建库、字段级证据表维护与 SQLite 刷库校验 | `data/raw/`、`data/verified/`、`data/fixtures/`、`backend/database/`、`docs/data_dictionary.md`、`docs/data_handoff_b.md` | 组长（系统集成与 AI 负责人） / 规则与排期引擎负责人 |
| **规则与排期引擎负责人** | 四态硬性规则引擎、排期与学期重叠检测、What-if 情景模拟与单元/集成测试 | `backend/rules/`、`backend/timeline/`、`backend/simulation/`、`backend/tests/test_rules.py`、`backend/tests/test_verified_integration.py` | 组长（系统集成与 AI 负责人） / 前端工作台负责人 |
| **前端工作台负责人** | 三视图工作台与 P1 交互组件（对比表、AI 抽屉、PDF/.ics 导出等）、静态预构建托管、盲测卡点修复与启动脚本 | `frontend/`、`backend/static/`（通过 `npm run build` 生成）、`scripts/`、`README.md` | 组长（系统集成与 AI 负责人） / 规则与排期引擎负责人 |

---

## 三、公共数据契约同步红线

**严禁任何成员或 AI 助手单独修改 `backend/schemas/` 下的模型字段而不同步下游！**

修改 `backend/schemas/` 时，必须在同一个 PR 中同步完成以下四项：
1. 更新 `backend/schemas/*.py`（Pydantic v2 契约）；
2. 更新 `docs/api_contract.md` 与（如涉及项目表字段）`docs/data_dictionary.md` 及 `backend/database/db.py`；
3. 更新 `frontend/src/types/index.ts` 并通过 `cd frontend && npm run build` 校验 TypeScript 编译零报错；
4. 运行 `pytest backend/tests/` 验证所有接口与边界单元测试 100% 通过。

---

## 四、Git 分支与提交规范

1. **分支命名**
   - `main`：始终保持可单命令运行、测试全绿、包含最新预构建 `backend/static/` 的稳定分支，禁止直接 push 大改动。
   - 功能分支按角色与主题命名：
     - `feat/a-pipeline-<topic>`
     - `feat/b-data-<topic>`
     - `feat/c-ai-<topic>`
     - `feat/d-rules-<topic>`
     - `feat/e-frontend-<topic>`
   - 修复分支：`fix/<module>-<issue>`
   - 文档/测试分支：`docs/<topic>`、`test/<topic>`

2. **Commit Message 规范（Conventional Commits）**
   - 格式：`<type>(<scope>): <简明中文或英文说明>`
   - 常用 type：`feat`、`fix`、`docs`、`test`、`refactor`、`chore`
   - 示例：
     - `feat(rules): add TOEFL reading subscore boundary check`
     - `feat(data): add 10 verified Lingnan 2026F exchange projects`
     - `fix(frontend): highlight GPA scale mismatch warning on card`

3. **合并前自检清单（PR Checklist）**
   - [ ] `git status` 确认未暂存 `.env`、临时 `.db` 文件或 `node_modules/`
   - [ ] `pytest backend/tests/` 全部通过
   - [ ] 若改动前端，已执行 `cd frontend && npm run build` 并确认产物同步输出到 `backend/static/`
   - [ ] 若改动 `backend/schemas/`，已同步更新 `docs/api_contract.md` 与 `frontend/src/types/index.ts`
   - [ ] 关键 AI 开发会话已按课程要求留痕至 `docs/sessions/`
