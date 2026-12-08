# ExchangePilot 系统架构说明

## 1. 架构总览

ExchangePilot 采用 **单端口前后端一体托管 + FastAPI 确定性管线编排 + SQLite 证据知识库** 架构，面向中山大学本科生提供可溯源、可复现的国际交换资格核验与排期决策支持。

```mermaid
flowchart TD
    UI["Web 前端三视图工作台<br/>React + TypeScript + Tailwind (构建至 backend/static)"]
    API["FastAPI 单端口网关与固定管线<br/>backend/main.py & backend/api/*"]
    RULES["确定性规则引擎<br/>backend/rules/engine.py"]
    TIMELINE["确定性排期与冲突引擎<br/>backend/timeline/scheduler.py"]
    SIM["What-if 情景模拟器<br/>backend/simulation/simulator.py"]
    AI["受约束 AI 模块（可选运行时 Key）<br/>backend/ai/* + backend/prompts/*"]
    EVID["字段级证据一致性校验<br/>backend/ai/evidence.py"]
    DB["SQLite 知识库与证据层<br/>backend/database/ + data/"]

    UI --> API
    API --> RULES
    API --> TIMELINE
    API --> SIM
    API --> AI
    API --> EVID
    SIM --> RULES
    SIM --> TIMELINE
    AI --> EVID
    RULES --> DB
    TIMELINE --> DB
    API --> DB
```

## 2. 核心设计约束

1. **确定性优先（禁止复杂自主 Agent 框架）**
   - 严禁引入 LangChain、CrewAI、AutoGen 等重型自治编排框架；所有核心 API 路由按固定管线调用对应确定性模块。
   - **硬性条件判定、数值边界比较、分制保护、日期计算与学期重叠** 全部在 Python 确定性代码中完成。
2. **开发期 AI 与运行时 AI 严格区分**
   - 运行时 AI 仅在 `POST /api/parse-notice`（新通知结构化抽取）、`POST /api/generate-plan`（个性化行动建议栏）与可选的 `POST /api/agent/chat`（原生 Function Calling 5 工具受控抽屉）介入；
   - AI 不得覆盖规则引擎输出的四态核验结论或日期冲突结果，不得输出录取概率保证。
3. **无 Key / 断网优雅降级**
   - 默认无 `LLM_API_KEY` 时，`GET /api/health` 返回 `NO_KEY_DEMO`。
   - 核验、排期、What-if、证据校验完全正常可用；实时解析返回 `UNAVAILABLE_NO_KEY` 提示并提供显式开关加载明确标注的预存样例；规划报告回退为明确标注的规则模板（`RULE_BASED_NO_KEY`）。
4. **会话隔离与公共库保护**
   - 视图 2 解析并经人工复核的新项目仅保存在前端会话状态中，以 `session_projects` 随请求传入后端比对（`is_session_only=true`），不写入 SQLite 公共库。
5. **单端口交付（非开发者无需 Node.js）**
   - 前端 `vite.config.ts` 将构建产物输出至 `backend/static/`；`python run.py` 单命令初始化数据库并托管静态页面与 `/api/*`。
