# ExchangePilot 团队分工与贡献记录

> 以真实 Git 提交记录、PR 审查记录与文档成果为准；每位成员同时担任另一模块的交叉审查人。

| 角色 | 成员姓名/GitHub ID | 主要职责 | 核心归属路径 | 交叉审查模块 | 阶段性交付记录 |
| --- | --- | --- | --- | --- | --- |
| **A 项目负责人** | _待填_ | 固定管线、契约统筹、系统集成、非组员盲测与复测 | `backend/main.py`、`backend/api/`、`backend/schemas/`、`docs/user_testing/` | B / E | P0 工程脚手架初始化（`6e634cb`）；统筹 C/D/E/B（PR #4）主干合并与三端契约评审；补充 `/api/health` 运行时模型头透传与 `seed` 校验/重建 CLI（`351eb78`）；统筹 P1/P2 冻结收口（`POST /api/agent/chat`、`POST /api/notify/feishu` SSRF 防护、20 条真库端到端集成套件与文档对齐，`cbb5d35`–`356dfa8`）；U01/U02 盲测复测、会话留痕与异机断网验收待开展 |
| **B 数据负责人** | _待填_ | 资料收集、人工核验建库、证据表维护 | `data/`、`backend/database/`、`docs/data_dictionary.md` | C | 搜集 8 份官方通知网页与 7 份附件原件（15 项原始登记），整理并逐条人工交叉核验 20 条真实交换项目（岭南 12 + 旅游 8，2024 秋–2027 春，`31626dd` / `dbbc095` / PR #4）；20/20 通过 `ProjectRecord` Pydantic 复验，7 字段证据覆盖 140/140、硬字段 `UNVERIFIED=0`，全部状态为“已人工核验”，详见 `docs/data_handoff_b.md` |
| **C AI 模块负责人** | _待填_ | PDF/Word 解析、Prompt 调优、结构化抽取与证据检查 | `backend/ai/`、`backend/prompts/` | B | 完善 PDF/Word/Excel（`.xlsx` 合并单元格、`.xls` 拦截）及图片/扫描件云端视觉解析与防幻觉证据回查（`ce71acd`、`2cdcb18`）；修复 `deepseek-flash` 思维链占满 `max_tokens` 截断并完成 13 份真通知实机抽取评测（复测准确率 99.2%、无依据泄漏 0、反例拦截 3/3）及双档案 9.2 节四维对照实验（`1bc5a7c`）；落地原生 OpenAI `tools`/`tool_calls` 5 工具受控主 Agent、意向地区无重叠个性化规划与抽取时间字段纯 Python 确定性校准（`451302b`、`cbaa6cd`） |
| **D 业务逻辑负责人** | _待填_ | 四态规则引擎、排期冲突、What-if 模拟与单元测试 | `backend/rules/`、`backend/timeline/`、`backend/simulation/`、`backend/tests/` | A / E | 扩充规则与排期引擎支持 CET-6/TEM-4/Duolingo/JLPT/TOPIK 别名与等级制（N1–N5 / 1级–6级）、双专业/大类分流匹配、`enrollment_year ↔ 20XX级` 届别映射、特殊限制条款（含 `language_requirements.raw_text` 扫描）、成绩有效期校验、交换时段合法性与多志愿重叠/截止过近检测（`b529d7c`、`a866e89`、`9ac77ef`、`fc5b8b8`）；`test_rules.py` 扩充至 57 项边界测试全部通过 |
| **E 前端负责人** | 黄皓聪 / _GitHub ID 待补_ | 三视图工作台、静态预构建托管、一键样例与脚本 | `frontend/`、`backend/static/`、`scripts/`、`README.md` | D | 2026-12-05：基线验证（build / pytest / 冒烟全绿）；修复 `run.py` cp1252 编码启动崩溃（`ce14912`）；对齐 RuntimeConfigModal 占位、WorkbenchView 多语种/入学年份/关键词搜索/What-if 语种切换与表单提示、EvidenceCard 语种映射与高亮搜索、Markdown 一键复制导出及通知复核表单（`d395c3c`–`2e4e13d`）；2026-12-06 协同完成多项目横向对比矩阵、离线 PDF 打印与 `.ics` 日历导出、AI 助手工具轨迹抽屉、飞书推送弹窗、自定义 Logo 集成及全局 UI 交互抛光与静态产物构建（`cbb5d35`–`356dfa8`） |
