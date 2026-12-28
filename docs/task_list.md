# ExchangePilot 分阶段任务清单

## 阶段一：基础工程脚手架与端到端样例闭环（已完成）

- [x] 建立统一目录结构、`requirements.txt`、`.env.example`、`.gitignore`、`AGENTS.md`
- [x] 定义前后端对齐的数据契约（`backend/schemas/`、`backend/database/`、`frontend/src/types/`）
- [x] 预置 3 条典型边界演示样例、默认个人档案与 1 份预存样例解析结果（`data/fixtures/`）
- [x] 跑通 7 个核心后端接口、单命令启动（`run.py`）与预构建静态托管（`backend/static/`）
- [x] 完成三视图前端工作台闭环与 Pytest 自动化边界测试

## 阶段二：五人并行完善正式验收版本

### 组长（系统集成与 AI 负责人）
- [x] 统筹各成员分支合并与 `backend/schemas/` 三端契约评审
- [x] 完善 `backend/ai/document_parser.py` 对复杂多表 PDF/Word/Excel/图片附件的段落与表格行定位
- [x] 调优 `backend/prompts/extraction.txt` 与 `planning.txt`，建立真实通知抽取评测集（实测复测准确率 99.2% ≥ 90%、无依据泄漏 0）
- [x] 完善 `backend/ai/evidence.py` 原文摘录子串/位置一致性校核
- [x] 完成“通用大模型 vs ExchangePilot”四维对照实验并记录至 `docs/test_report.md`
- [ ] 汇总 3–5 份完整 AI 开发会话记录至 `docs/sessions/`
- [ ] 组织异机干净环境（无 Node、无 Key、断网）单命令启动实测

### 盲测与报告负责人
- [x] 12/14 前（中期报告提交前）完成两位非本组中大本科生（U01、U02）第一轮独立盲测，原样留存三问表至 `docs/user_testing/` 并回填中期进度报告
- [x] 12/17–12/20 组织原 U01/U02 完成第二轮复测闭环（U01、U02 均已于 2026-12-17 复用原任务单完成复测，首轮 10/10 项卡点全部确认解决，无新增阻塞项）
- [x] 12/21–12/23 消化复测尾项（含 U01 建议的个别提示文案顺口度微调）与教师咨询意见并锁定终版
- [ ] 统筹中期与终版项目报告撰写、实测指标对齐及期末 Pre 准备

### 官方数据与证据库负责人
- [x] 从中山大学教务部与岭南学院/旅游学院官网搜集真实交换通知原件保存至 `data/raw/`（8 份通知 + 7 份附件）
- [x] 人工核验并结构化录入 20–30 条真实项目批次记录至 `data/verified/`（20 条完整 20 字段 + 字段级证据，全部 `已人工核验`）
- [x] 区分历史批次与冲突条款，补充 `conflict_note` 与 `missing_reasons`
- [x] 与组长交叉核验数据准确率与原文一致性（Pydantic 20/20、7 字段证据覆盖 140/140）

### 规则与排期引擎负责人
- [x] 扩充 `backend/rules/engine.py`：支持更多外语考试（CET-6、TEM-4、Duolingo、JLPT 等级制 N1–N5、TOPIK 等级制 1级–6级）、双专业/大类分流匹配、届别↔入学年份匹配与特殊限制条款
- [x] 扩充 `backend/timeline/scheduler.py`：补充成绩有效期与派出结束日校验、多志愿时间线对比
- [x] 扩充 `backend/tests/` 至 ≥ 30 个综合测试案例（全量单元与集成测试已达 **182 passed**，含 20 条真库端到端集成套件与 35 项合规抓取单测，覆盖 9.1 节全部场景与各项扩展边界）

### 前端工作台负责人
- [x] 优化表单校验提示、多语种与等级制（JLPT/TOPIK）录入、证据高亮搜索与 Markdown 导出体验
- [x] 完成前端扩展交互落地、自定义 Logo/Favicon 集成、视觉微交互打磨及目标学期/入学年份/默认考试日体验优化
- [x] 响应非组员 U01/U02 盲测卡点并保留修改前后截图与 commit（10 项卡点已于 12/11 完成修复并归档前后对比图）
- [x] 每次合入 `main` 前执行 `npm run build` 更新 `backend/static/` 预构建产物

## 阶段三：实用功能扩展与盲测前冻结收口
- [x] 多项目横向对比表（勾选 2–4 个项目并排对比 9 项确定性维度 + 一键跳转卡片展开原文证据，`cbb5d35`）
- [x] 可选原生 OpenAI Function Calling 对话式主 Agent 侧边抽屉（编排 5 个确定性后端工具、可视化工具调用轨迹、`max_steps=5` 防死循环上限、录取承诺词过滤与无 Key 降级，`451302b`）
- [x] 个性化多志愿无重叠规划增强（结合 `preferred_regions` 意向地区与 `TERM_OVERLAP` 排期结果输出推荐组合，无 Key 模板与在线 AI 均支持，`451302b`）
- [x] 抽取结果 `is_historical_batch` 与 `application_status` 纯 Python 确定性日期校准 + 20 条人工核验真库端到端集成测试（`cbaa6cd`）
- [x] 离线原生 A4 PDF 打印导出（`@media print` 排版）、RFC 5545 `.ics` 排期日历导出（含网申/语言截止提前 7 天与 3 天 `VALARM` 提醒）及可选飞书自定义机器人高风险预警推送（仅内存透传 Webhook、严格 SSRF 白名单防护，`cbb5d35`、`cbaa6cd`）
- [ ] 明确不纳入本学期范围：公开官网更新定时监测待审队列（持续外网抓取与后台定时轮询）
