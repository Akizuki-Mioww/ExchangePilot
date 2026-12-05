# ExchangePilot 团队分工与贡献记录

> 以真实 Git 提交记录、PR 审查记录与文档成果为准；每位成员同时担任另一模块的交叉审查人。

| 角色 | 成员姓名/GitHub ID | 主要职责 | 核心归属路径 | 交叉审查模块 | 阶段性交付记录 |
| --- | --- | --- | --- | --- | --- |
| **A 项目负责人** | _待填_ | 固定管线、契约统筹、系统集成、非组员盲测与复测 | `backend/main.py`、`backend/api/`、`backend/schemas/`、`docs/user_testing/` | B / E | P0 工程脚手架初始化 |
| **B 数据负责人** | _待填_ | 资料收集、人工核验建库、证据表维护 | `data/`、`backend/database/`、`docs/data_dictionary.md` | C | 整理20条真实项目记录及15项官方原件登记；B负责人逐条对照原件并确认人工交叉核对完成；20/20通过ProjectRecord Pydantic复验，140/140证据覆盖、硬字段UNVERIFIED为0；全部记录状态为“已人工核验”，详见 `docs/data_handoff_b.md` |
| **C AI 模块负责人** | _待填_ | PDF/Word 解析、Prompt 调优、结构化抽取与证据检查 | `backend/ai/`、`backend/prompts/` | B | 待认领并完善复杂附件解析与对照实验 |
| **D 业务逻辑负责人** | _待填_ | 四态规则引擎、排期冲突、What-if 模拟与单元测试 | `backend/rules/`、`backend/timeline/`、`backend/simulation/`、`backend/tests/` | A / E | 待认领并扩充至 30+ 边界测试用例 |
| **E 前端负责人** | 黄皓聪 / _GitHub ID 待补_ | 三视图工作台、静态预构建托管、一键样例与脚本 | `frontend/`、`backend/static/`、`scripts/`、`README.md` | D | 2026-12-05：基线验证（build / pytest / 冒烟全绿）；修复 `run.py` cp1252 编码启动崩溃；RuntimeConfigModal 占位对齐 DeepSeek；WorkbenchView 补入学年份、TEM-4/DUOLINGO/JLPT/TOPIK、多条外语成绩增删与有效期、关键词搜索、What-if 语种切换与表单合法性提示；EvidenceCard 补语种字段映射与证据关键词高亮；排期与三栏清单一键复制/导出 Markdown；通知复核表单补外语要求编辑与 needs_manual_review 指引 |
