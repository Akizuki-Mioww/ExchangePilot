# ExchangePilot 团队分工与贡献记录

> 以真实 Git 提交记录、PR 审查记录与文档成果为准；每位成员同时担任另一模块的交叉审查人。

| 角色 | 成员姓名/GitHub ID | 主要职责 | 核心归属路径 | 交叉审查模块 | 阶段性交付记录 |
| --- | --- | --- | --- | --- | --- |
| **A 项目负责人** | _待填_ | 固定管线、契约统筹、系统集成、非组员盲测与复测 | `backend/main.py`、`backend/api/`、`backend/schemas/`、`docs/user_testing/` | B / E | P0 工程脚手架初始化 |
| **B 数据负责人** | _待填_ | 资料收集、人工核验建库、证据表维护 | `data/`、`backend/database/`、`docs/data_dictionary.md` | C | 整理20条真实项目记录及15项官方原件登记；20/20通过ProjectRecord Pydantic校验，140/140证据字段覆盖、UNVERIFIED为0；记录仍为AI待复核，详见 `docs/data_handoff_b.md` |
| **C AI 模块负责人** | _待填_ | PDF/Word 解析、Prompt 调优、结构化抽取与证据检查 | `backend/ai/`、`backend/prompts/` | B | 待认领并完善复杂附件解析与对照实验 |
| **D 业务逻辑负责人** | _待填_ | 四态规则引擎、排期冲突、What-if 模拟与单元测试 | `backend/rules/`、`backend/timeline/`、`backend/simulation/`、`backend/tests/` | A / E | 待认领并扩充至 30+ 边界测试用例 |
| **E 前端负责人** | _待填_ | 三视图工作台、静态预构建托管、一键样例与脚本 | `frontend/`、`backend/static/`、`scripts/`、`README.md` | D | 待认领并优化交互与响应试用反馈 |
