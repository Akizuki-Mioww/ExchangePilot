# ExchangePilot 分阶段任务清单（P0 / P1 / P2）

## 阶段一：P0 工程脚手架与端到端样例闭环（已完成基础骨架）

- [x] 建立统一目录结构、`requirements.txt`、`.env.example`、`.gitignore`、`AGENTS.md`
- [x] 定义前后端对齐的数据契约（`backend/schemas/`、`backend/database/`、`frontend/src/types/`）
- [x] 预置 3 条典型边界演示样例、默认个人档案与 1 份预存样例解析结果（`data/fixtures/`）
- [x] 跑通 7 个核心后端接口、单命令启动（`run.py`）与预构建静态托管（`backend/static/`）
- [x] 完成三视图前端工作台闭环与 Pytest 自动化边界测试

## 阶段二：五人并行完善 P0 正式验收版本

### A 项目负责人（固定管线、集成与非组员试用）
- [ ] 统筹各成员分支合并与 `backend/schemas/` 契约评审
- [ ] 12/15 前确定两位非本组中大本科生试用者（U01、U02）
- [ ] 12/16–12/23 组织独立盲测，原样留存三问表至 `docs/user_testing/`，跟踪修改并复测
- [ ] 汇总 3–5 份完整 AI 开发会话记录至 `docs/sessions/`
- [ ] 组织异机干净环境（无 Node、无 Key、断网）单命令启动实测

### B 数据负责人（真实官方项目库与证据核验）
- [ ] 从中山大学教务部与岭南学院官网搜集真实交换通知原件保存至 `data/raw/`
- [ ] 人工核验并结构化录入 20–30 条真实项目批次记录至 `data/verified/`（完整 20 字段 + 字段级证据）
- [ ] 区分历史批次与冲突条款，补充 `conflict_note` 与 `missing_reasons`
- [ ] 与 A/C 交叉核验数据准确率与原文一致性

### C AI 模块负责人（解析准确率、Prompt 调优与对照实验）
- [ ] 完善 `backend/ai/document_parser.py` 对复杂多表 PDF/Word 附件的段落与表格行定位
- [ ] 调优 `backend/prompts/extraction.txt` 与 `planning.txt`，建立真实通知抽取评测集（目标关键字段准确率 ≥ 90%）
- [ ] 完善 `backend/ai/evidence.py` 原文摘录子串/位置一致性校核
- [ ] 完成“通用大模型 vs ExchangePilot”对照实验并记录至 `docs/test_report.md`

### D 业务逻辑负责人（规则引擎、排期与模拟深度完善）
- [ ] 扩充 `backend/rules/engine.py`：支持更多外语考试（CET-6、TEM-4、Duolingo）、双专业/大类分流匹配与特殊限制条款
- [ ] 扩充 `backend/timeline/scheduler.py`：补充成绩有效期与派出结束日校验、多志愿时间线对比
- [ ] 扩充 `backend/tests/` 至 ≥ 30 个综合测试案例（覆盖 9.1 节全部场景与边界组合）

### E 前端负责人（交互打磨、非组员卡点修复与打包交付）
- [ ] 优化移动端小屏展示、表单校验提示、证据高亮搜索与导出体验
- [ ] 响应非组员 U01/U02 盲测卡点并保留修改前后截图与 commit
- [ ] 每次合入 `main` 前执行 `npm run build` 更新 `backend/static/` 预构建产物

## 阶段三：P1 / P2 扩展方向（P0 稳定后再推进）
- [ ] P1：多项目横向对比表、可选受控工具调用规划增强
- [ ] P2：公开官网更新监测待审队列、PDF/Markdown 个人报告导出
