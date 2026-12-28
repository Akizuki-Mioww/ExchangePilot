# ExchangePilot 测试与评估报告

> 说明：本文件记录真实的自动化测试执行结果与后续功能/对照实验记录；未执行的实验项目明确标注“待开展”，严禁提前填写预估成绩。

## 1. 自动化测试演进记录

- **执行日期**：2026-12-04
- **测试命令**：`pytest backend/tests/ -v`
- **覆盖场景清单**：
  1. 健康检查与无 Key 降级状态识别（`GET /api/health`）
  2. 项目库查询与地区/历史批次筛选（`GET /api/projects`）
  3. GPA 恰好达到最低要求（`3.3 == 3.3` 边界判定通过）
  4. 雅思总分满足（6.5）但写作小分不足（5.5 < 6.0）准确报错并指出写作缺口
  5. 多语种替代关系（托福达标可替代雅思）
  6. GPA 分制不一致保护（5.0 分制 vs 4.0 分制不直接比较，返回 `NEEDS_VERIFICATION`）
  7. 历史批次 + 原文缺失语言要求返回 `NEEDS_VERIFICATION` 并保留 `missing_reason`
  8. 不属于适用学院（岭南学院核验限计算机学院项目）返回 `NOT_APPLICABLE`
  9. What-if 情景模拟（GPA 3.5 + 雅思 6.5/写作 6.0）准确标出新增满足项目
  10. 排期引擎识别“预计出分晚于截止且补交规则未知”及“交换学期重叠”
  11. 证据覆盖率校验（完整证据通过，缺证据且无缺失标注报错）
  12. `POST /api/parse-notice`：无 Key 拒绝伪造实时结果、显式开关加载预存样例、上传无关文件报错
  13. `POST /api/generate-plan`：无 Key 降级返回三栏规则模板且明确标注来源
- **实测结果**：
  - 脚手架初版：`python -m pytest backend/tests/ -v` **17 passed, 0 failed**（耗时 0.59s）。
  - C 模块完善后（`feat/ai`，2026-12-05）：`pytest backend/tests/ -v` **50 passed, 0 failed**（与 `feat/rules` 联合回归 **95 passed, 0 failed**，Python 3.14.4 / Pytest 9.2.0），新增覆盖 PDF/Word/Excel（`.xlsx` 合并单元格与双层表头、`.xls` 拦截）/图片与扫描件 PDF 云端视觉转写、空白自评表拒识、长文档 18,000 字截断告警、枚举与 JLPT/TOPIK 外语别名规范化、原文防幻觉回查（含冲突条款伪造拦截）、`DEEPSEEK_*`/`LLM_*` 环境变量统一回退及评测/对照实验工具离线逻辑。
  - `cd frontend && npm run build`：TypeScript 严格校验（`tsc --noEmit`）零报错，Vite 构建产物已输出至 `backend/static/`（`index.html`、`assets/index-*.css`、`assets/index-*.js`、`favicon.svg`）。
  - `python run.py` 单命令启动验证：自动初始化 `backend/database/exchangepilot.db` 并导入 3 条预置样例；实测 `GET /` 返回 HTTP 200（`text/html; charset=utf-8`），`GET /api/health` 返回 `status="ok"` / `static_ready=true` / `mode="NO_KEY_DEMO"`，`GET /api/projects` 返回 `total=3`（`DEMO-SYSU-2026F-01`、`DEMO-SYSU-2025F-02`、`DEMO-SYSU-2026F-03`）。
  - **盲测前冻结全量回归（`main` `356dfa8`，2026-12-06 实测）**：
    - `python -m backend.database.seed --validate-only`：**20/20 `[PASS]`**（扫描 20 份 `data/verified/*.json`、通过 20 / 失败 0，字段级原文证据覆盖率 100.0%，硬字段未核实 0）。
    - `python -m pytest backend/tests/ -v`：**133 passed, 0 failed**（耗时 `6.14s`，Python 3.14.4 / Pytest 9.2.0）。
    - `cd frontend && npm run build`：`tsc --noEmit && vite build` 零报错，最新静态产物已输出至 `backend/static/`（含 `index.html`、`assets/index-*.css`、`assets/index-*.js`、`logo.png`、`favicon.png`、`favicon.ico`）。
  - **首轮盲测 10 项改进 + Windows 便携版合入 `main` 全量回归（`main` `16ca81d` / `57e7c79`，2026-12-11 实测）**：
    - `python -m backend.database.seed --validate-only`：**20/20 `[PASS]`**（100.0% 证据覆盖，失败 0）。
    - `python -m pytest backend/tests/ -v`：**147 passed, 0 failed**（耗时 `8.13s`，Python 3.14.4 / Pytest 9.2.0；新增 5 项中大院系别名归一/跨学院隔离与四项小分 What-if 单测 + 9 项端口探测/自动开浏览器/冻结路径解析单测）。
    - `cd frontend && npm run build`：`tsc --noEmit && vite build` 零报错，已同步至 `backend/static/`。
    - `.\scripts\build_exe.ps1` + 脱离源码目录实机 `.exe` 冒烟：安全校验 0 `.env` / 0 `.db` / 0 `eval_manifest.json`；独立临时目录启动 `ExchangePilot.exe --no-browser --port 8025` 验证 `GET /` HTTP 200、`GET /api/health`（`status="ok", static_ready=true, mode="NO_KEY_DEMO", db_projects_count=20`）、`GET /api/projects`（20/20 `已人工核验`）、`POST /api/check-eligibility`（`college="旅游管理学院"` 准确匹配 8/8「旅游学院」项目）全部通过，本地库正常生成于临时目录 `runtime_data/exchangepilot.db`。
  - **合规网页抓取（教务弹窗连续拉取 + 公开官网备选提取）与终版冗余清理全量回归（`main`，2026-12-28 实测）**：
    - `python -m backend.database.seed --validate-only`：**20/20 `[PASS]`**（100.0% 证据覆盖，失败 0）。
    - `python -m pytest backend/tests/ -q`：**182 passed, 0 failed**（耗时 `6.94s`，Python 3.14.4 / Pytest 9.2.0；新增 35 项合规网页抓取与教务交互弹窗单测 `test_notice_fetch.py`）。
    - 前端 TypeScript 严格校验（`tsc --noEmit --noUnusedLocals --noUnusedParameters`）与 `vite build` 零报错，最新预构建产物已同步至 `backend/static/`。

## 2. 综合测试集与最新自动化测试矩阵（目标 ≥ 30 案例）
- **状态**：当前自动化单元与集成测试已扩充至 **182 项全部通过（0 failed）**，并已基于 B 成员搜集的 8 份官方通知原件、7 份官方附件与 20 条人工核验真实项目构建 13 份真实评测集（`data/verified/eval_manifest.json`）及 20 条真库端到端集成测试套件：

| 测试文件 | 用例数 | 最新实测结果（2026-12-28） | 核心覆盖范围 |
| --- | ---: | --- | --- |
| `backend/tests/test_rules.py` | 62 | **62 passed** | GPA 边界与分制保护、IELTS/TOEFL/CET-6/TEM-4/Duolingo/JLPT（N1–N5）/TOPIK（1级–6级）、中大院系别名归一与跨学院严格隔离、双专业/大类分流、届别↔入学年份映射、特殊限制条款、排期与多志愿冲突、What-if 听说读写四项小分跃迁模拟 |
| `backend/tests/test_ai_module.py` | 36 | **36 passed** | PDF/Word/Excel/图片/扫描件解析、空白自评表拒识、长文档截断告警、枚举/语种规范化、原文防幻觉回查、三栏规划降级与承诺词过滤、评测工具离线验证 |
| `backend/tests/test_notice_fetch.py` | 35 | **35 passed** | 公开官网合规单条抓取（域名白名单、私网/环回 SSRF 拦截、重定向校验、HTML 正文/日期/附件清洗、CAS 登录页识别返回 `AUTH_REQUIRED`）、教务系统弹窗自登录连续拉取会话生命周期（启动/状态/多条抓取/完成/取消、密码与 Cookie 零落盘、Playwright 缺失降级 `DEPENDENCY_MISSING`） |
| `backend/tests/test_p1_polish.py` | 15 | **15 passed** | 固定参考日期下 `is_historical_batch` 与 `application_status` 确定性校准（2026 秋边缘批次/冲突置空/防幻觉复位）、12 类 SSRF 恶意地址拦截（`POST /api/notify/feishu` `HTTP 400`）、合法飞书/Lark 卡片推送、重定向拦截及日志/响应零 Webhook 泄漏 |
| `backend/tests/test_api_smoke.py` | 9 | **9 passed** | `/api/health`（含运行时模型头脱敏）、`/api/projects`、四态核验、What-if、排期与规划无 Key 降级、通知解析、证据校验、静态首页托管 |
| `backend/tests/test_launcher.py` | 9 | **9 passed** | `run.py` 空闲端口自动探测与占用回退、范围耗尽报错、通配地址 URL 规范化、服务就绪自动打开浏览器触发逻辑，以及 `backend/config.py` 源码/PyInstaller 冻结模式 `BUNDLE_ROOT` / `RUNTIME_ROOT` / 相对与绝对数据库路径解析 |
| `backend/tests/test_agent.py` | 7 | **7 passed** | 原生 OpenAI `tools`/`tool_calls` 主 Agent（`POST /api/agent/chat`）：无 Key 返回 `UNAVAILABLE_NO_KEY`、5 工具多步调用有序轨迹、`max_steps` 安全截断与兜底、录取承诺过滤、会话临时项目不写 SQLite、thinking 400 回退、意向地区优先无重叠多志愿规划 |
| `backend/tests/test_seed_cli.py` | 5 | **5 passed** | `backend.database.seed` `--validate-only` / `--reset`、非法 Schema/证据/重复 ID 拦截、跳过 `eval_manifest.json` |
| `backend/tests/test_verified_integration.py` | 4 | **4 passed** | 直接加载 `data/verified/` 全部 20 条人工核验真实项目：20/20 Schema 与 100% 证据校验、岭南/旅游双档案全库核验与届别映射、春田 2025 秋跨通知冲突保留、哥本哈根商学院 2024 秋定性成绩待核实、立教/MCI/UTM 多语种与多阶段说明、真库排期冲突、What-if 提分模拟与离线三栏规划 |
| **合计** | **182** | **182 passed, 0 failed** | 覆盖计划书 9.1 节全部场景、盲测修复回归、合规网页抓取与便携打包启动器验证 |

## 3. C 模块真机评测与「通用大模型 vs ExchangePilot」四维对照实验（计划书 9.2 / 9.3 节）

> 说明：以下所有指标、耗时与逐样本明细均来自本地真实 API Key 实机运行输出（严禁任何数据伪造或密钥明文记录）；评测底座模型统一为 `deepseek-flash`（`https://api.deepseek.com`），完整报告与逐样本 JSON 审计明细见 [eval_extraction_report.md](eval_extraction_report.md)、[eval_extraction_detail.json](eval_extraction_detail.json)、[eval_compare_report.md](eval_compare_report.md)、[eval_compare_detail.json](eval_compare_detail.json)、[eval_compare_tourism_report.md](eval_compare_tourism_report.md) 与 [eval_compare_tourism_detail.json](eval_compare_tourism_detail.json)。

### 3.1 真机连通冒烟测试（`--mode smoke --test-vision`）

- **测试命令**：`python -m backend.ai.evaluator --mode smoke --test-vision`
- **实机排障记录**：首次冒烟实测发现 `deepseek-flash` 默认开启思维链（`reasoning_tokens`）并计入 `max_tokens=4096`，导致严格 JSON 抽取 3 次重试均触发 `finish_reason=length`（`TRUNCATED_OUTPUT`，耗时 ~54s）。随后在 `backend/ai/client.py` 中为非 reasoner 系列 DeepSeek 模型在 JSON 模式下显式传入 `extra_body={"thinking": {"type": "disabled"}}`（附带 HTTP 400/422 自动回退与截断重试 `max_tokens` 阶梯扩容），未改动任何 Schema 或规则契约。
- **修复后实测结果**：
  - 文本结构化抽取冒烟：`text_smoke.ok = true`，`mode = "LIVE_AI"`，关键字段 **12/12（100.0%）**，原文精确命中 **7 条**、未命中 **0 条**，耗时 **`4.81s`**。
  - 云端视觉转写冒烟：`vision_smoke.ok = true`，成功逐字转写合成 PNG 交换通知图片，耗时 **`1.284s`**。

### 3.2 真实官方通知关键字段抽取评测（`--mode extraction`）

- **真实评测集构建**：[eval_manifest.json](../data/verified/eval_manifest.json) 共 **13 份样本**（**10 份正例 + 3 份反例**）：
  - **10 份正例**完整覆盖 `data/raw/` 全部 8 份官方 HTML 通知原件（岭南学院 4 份 + 旅游学院 6 份），单校通知整篇评测、多校合集保留公共头尾/选派条款与目标院校段并逐字保留 HTML 表格，严禁修改原文中任何数字、日期、GPA 或语言门槛；覆盖定性 GPA/缺失字段（如哥本哈根商学院 2024 秋）、6–9 语种 OR 替代与小分注释表（澳门旅游大学 2026 春/秋、奥地利 MCI 2027 春）、双官方通知报名截止日冲突（春田学院 2025 秋：3 月 14 日 vs 4 月 3 日）、院内截止 vs 外方网申截止区分，以及 2024 秋–2027 春跨批次样本。
  - **3 份反例**（`expect_valid_notice = false`）：空白中大交换申请/自评表（`NEG-BLANK-APP-FORM`）、教务部本科生选课退补选通知（`NEG-IRRELEVANT-COURSE-NOTICE`）、岭南学术论坛讲座预告（`NEG-IRRELEVANT-LECTURE-NOTICE`）。
  - **对照原件复核发现**（仅修正评测清单 `gold_project`，不改动 B 成员目录文件）：原件复核发现 `SYSU-TOURISM-2026F-RIKKYO` 与 `SYSU-TOURISM-2026F-UTM` 正文明确列出了 `选派专业：旅游管理、酒店管理、会展经济与管理`（B 草稿 JSON 漏填 `majors`）；同时将仅含定性语言表述（无考试与分数）的 `2026F-RIKKYO` / `2027S-UTM` 规范为 `language_requirements: null`（避免触发下游规则引擎误判 `NOT_ELIGIBLE`）。
- **初测 vs 通用调优后复测对比**：
  - 初测（`2026-12-05T14:40:13Z`）关键字段准确率 **89.2%（107/120）**，距 90.0% 目标差 0.8%。逐样本定位出 5 类通用系统性误差：① `extractor.py` 未传递当前系统日期，导致模型无法客观判断 `2026春` 是否为历史批次；② 通知仅写“秋季学期”未写月份时，模型自行脑补 `YYYY-09`；③ 表格中并列 `TOEFL IBT/CBT/PBT` 时合并丢弃 CBT/PBT，且未将表格全局小分注释映射至 `min_subscores`；④ 纯定性语言生成 `"其他"`/`"未知"` 空壳项，且学历层次（`"本科生"`/`"研究生"`）误入 `eligible_students.grades`；⑤ 双通知截止日冲突已检出双证据，但仍填入了较晚单值而非置空 `null`。
  - 针对上述通用模式，仅在 `backend/prompts/extraction.txt` 与 `backend/ai/extractor.py` 中补充通用约束与保守清洗逻辑（**零针对评测集硬编码**），重跑复测（`2026-12-05T14:44:09Z`）：

| 评测核心指标 | 验收目标 | 初测（调优前） | 复测（通用调优后） | 变化 |
| --- | --- | ---: | ---: | ---: |
| 关键字段提取准确率（120 项） | ≥ 90.0% | 89.2%（107/120） | **99.2%（119/120）** | **+10.0%** |
| 原文证据覆盖率 | 100% / 高覆盖 | 98.3%（68 精确 / 1 模糊 / 0 未命中） | **98.3%（79 精确 / 1 模糊 / 0 未命中）** | 精确摘录 +11 条 |
| 无依据硬性条件泄漏数 | 0 | **0**（原始 0） | **0**（原始 1 项已被回查拦截降级） | 保持 0 泄漏 |
| 无关/空白表拦截准确率 | 100% | **100.0%（3/3）** | **100.0%（3/3）** | 稳定 100% |
| 平均单份耗时（含反例） | - | `3.58s` | `4.00s` | +0.42s |

| 12 个评测关键字段 | 初测准确率 | 复测准确率 | 误差定位与说明 |
| --- | ---: | ---: | --- |
| `university` / `country_region` / `project_type` / `academic_term` | 100.0% | **100.0%** | 全部准确 |
| `gpa_requirement` / `language_deadline` / `allow_late_language` | 100.0% | **100.0%** | 定性 GPA 与缺失字段零编造 |
| `eligible_students` | 90.0% | **100.0%** | 过滤学历层次误入 `grades` 后全对 |
| `language_requirements` | 50.0% | **100.0%** | 含 6/7/9 语种表（MCI 9 项 + 4 小分）及定性置空全部通过 |
| `application_deadline` | 90.0% | **100.0%** | 双通知冲突（春田 2025 秋）正确置 `null` 并保留双冲突证据 |
| `exchange_period` | 70.0% | **100.0%** | 消除“秋季学期→`YYYY-09`”脑补后全对 |
| `is_historical_batch` | 70.0% | **90.0%** | 仅剩 1 例边缘分歧（`2026F-UTM` 报名已截止 8 个月但学期至 2027-01，模型偏保守判“是”） |

- **对照 B 交接文档（`docs/data_handoff_b.md`）三个代表案例的实测观察**：
  1. **春田学院 2025 秋跨通知截止日冲突（`SYSU-LN-2025F-SPRINGFIELD` / `REAL-LN-2025F-SPRINGFIELD-CONFLICT`）**：合并 3 月 7 日与 3 月 27 日两份官方通知原件评测。初测已检出冲突并保留双证据但仍填入较晚单值 `2025-04-03`（10/12）；调优后复测达成 **12/12（100.0%）**，成功识别两份来源指向同一项目，将 `application_deadline` 保守置 `null`，并列保留 3 月 14 日 17:00 与 4 月 3 日 12:00 两条冲突证据（7 条摘录全部精确命中、0 未命中，`needs_manual_review=true`），未静默覆盖。
  2. **立教大学 2026 春及多阶段流程日期区分（`SYSU-TOURISM-2026S-RIKKYO` / `REAL-TOURISM-2026S-RIKKYO`，辅以 `REAL-TOURISM-2027S-MCI`）**：在旅游学院 HTML 官方正文评测中，`REAL-TOURISM-2026S-RIKKYO` 复测达成 **12/12（100.0%）**，准确保存中大院内报名截止 `2025-10-10` 与交换期 `2026-03~2026-07`，对缺失的 GPA/语言门槛零编造；同时针对正文中同时出现中大院内截止与接收校网申截止的场景，同批 `REAL-TOURISM-2027S-MCI` 复测亦达成 **12/12（100.0%）**，准确将中大院内截止 `2026-10-07` 填入 `application_deadline`，将接收校 MCI 在线申请截止 `2026-11-01` 仅作阶段说明记入 `conflict_note`，未混淆覆盖。（注：立教 2026 春的接收校提名/申请日期位于官方 RAR 附件内，未纳入本次纯 HTML 文本输入。）
  3. **哥本哈根商学院 2024 秋定性成绩与缺失语言/月份（`SYSU-LN-2024F-CBS` / `REAL-LN-2024F-CBS`）**：初测准确区分了“学习成绩优良”定性描述（`gpa_requirement: None/None`）与原文未提及的语言条件（`language_requirements: []`），但在 `exchange_period` 误按常识推测 `2024-09~None`（11/12）；调优后复测达成 **12/12（100.0%）**，严格保留 `exchange_period: None~None` 不再按“秋季学期”补猜月份；复测中该样本出现 1 条硬性字段摘录为模糊命中（精确命中 9 条 / 模糊命中 1 条 / 未命中 0 条），已由确定性回查拦截并自动标为 `needs_manual_review=true`，无依据泄漏为 0。

### 3.3 计划书 9.2 节「通用大模型 vs ExchangePilot」四维对照实验（`--mode compare`）

在同一底座模型（`deepseek-flash`）与同一 10 份真实正例清单下，分别使用 **默认岭南学院档案**（`data/fixtures/default_profile.json`）与 **脱敏旅游学院档案**（`data/fixtures/tourism_eval_profile.json`：旅游管理 · 2024 级大三 · GPA 3.4/4.0 · IELTS 6.0 写作 5.0 + CET-6 450 · 目标学期 2027 春）开展两组对照实验：

#### A 组：默认岭南学院本科生档案（岭南学院 · 金融学 · 2024 级/大二 · GPA 3.2/4.0 · IELTS 6.0 写作 5.5）

| 评估维度（计划书 9.2 节） | 通用大模型（单次直出） | ExchangePilot（确定性管线） |
| --- | ---: | ---: |
| 资格四态判断正确率 | 0.0%（0/10） | **100.0%（10/10）** |
| 关键字段提取准确率 | 78.3%（94/120） | **99.2%（119/120）** |
| 无依据结论比例 | 12.5%（3/24） | **0.0%（0/28）** |
| 平均任务完成时间（秒/份） | `1.62s` | `5.21s` |

#### B 组：脱敏旅游学院本科生档案（旅游学院 · 旅游管理 · 2024 级/大三 · GPA 3.4/4.0 · IELTS 6.0 写作 5.0 + CET-6 450）

| 评估维度（计划书 9.2 节） | 通用大模型（单次直出） | ExchangePilot（确定性管线） |
| --- | ---: | ---: |
| 资格四态判断正确率 | 30.0%（3/10） | **80.0%（8/10）** |
| 关键字段提取准确率 | 79.2%（95/120） | **98.3%（118/120）** |
| 无依据结论比例 | 12.5%（3/24） | **0.0%（0/28）** |
| 平均任务完成时间（秒/份） | `1.84s` | `4.96s` |

#### 误差分析与关键发现

1. **通用大模型系统性缺陷（四态混淆 + 过度自信 + 缺证编造）**：
   - **四态概念严重混淆**：在学院或届别不适用时，通用大模型在 A 组 9/10、B 组 4/4 的跨学院样本上均把 `NOT_APPLICABLE`（适用对象不适用）误判为 `NOT_ELIGIBLE`（硬性条件不达标），导致无法区分“不能报（非本院/非本级）”与“可冲刺提升（绩点/语言差值）”。
   - **危险的过度乐观误判（假阳性 `ELIGIBLE`）**：在 A 组 `REAL-LN-2026F-KPS`（缺失 GPA 数值与语言门槛且已过报名截止日）与 B 组 `REAL-TOURISM-2026F-UTM`（报名截止日 `2026-04-10` 早于当前日期 8 个月且无 GPA 数值线）中，通用大模型均直接输出 **`ELIGIBLE`**，给学生带来误导风险。
   - **字段漏抽与无依据结论（12.5%）**：通用大模型在多语种表格通知（`2026S-UTM`、`2026F-UTM`、`2027S-MCI`）中反复丢失多形态考试条目或未附逐字原文证据，无依据硬性条件比例达 **12.5%（3/24）**；而 ExchangePilot 经确定性回查拦截，两组实验无依据泄漏均为 **0.0%**。
2. **ExchangePilot 实测边界与保守降级分析（及后续确定性校准闭环）**：
   - **安全侧降级（B 组 2 例 `NEEDS_VERIFICATION` vs `NOT_ELIGIBLE`）**：在 B 组 `REAL-TOURISM-2026F-RIKKYO` 与 `REAL-TOURISM-2026F-UTM` 上，抽取模块因报名已截止 8 个月将 `is_historical_batch` 判为 `"是"`，触发 D 模块规则引擎“历史批次待核实”优先级先于“已截止”，输出保守的 **`NEEDS_VERIFICATION`**（绝不误报 `ELIGIBLE`）。该项已在冻结收口（`cbaa6cd`）落地：`backend/ai/extractor.py` 新增 `reconcile_temporal_fields()`，当 `exchange_period.end_ym` 或 `application_deadline` 合法存在时由 Python 确定性校准 `is_historical_batch` 与 `application_status`，并通过 `test_p1_polish.py` 固定参考日期单测验证。
   - **D 模块届别映射观察**：A 组 2026-12-05 对照实验时，`REAL-LN-2026F-KPS` 的 `grades=["2024级"]` 与默认档案 `grade="大二"`（`enrollment_year=2024`）尚未按入学年份交叉映射；该项已在 `fc5b8b8` 完成修复（同步支持 `20XX级 ↔ enrollment_year` 映射及 JLPT/TOPIK 等级制），并通过 `test_rules.py` 与 `test_verified_integration.py` 全量回归验证。
   - **耗时权衡**：ExchangePilot 单份耗时（`4.96s–5.21s`）高于通用大模型单次直出（`1.62s–1.84s`），主要源于输出完整的 19 字段结构与字段级逐字原文摘录，并叠加本地证据回查与确定性规则/排期计算；以约 3 秒的延迟代价换取了 **+50% 至 +100% 的四态判定准确率提升**、**+19–21 个百分点的字段抽取准确率提升**与 **0.0% 无依据结论保障**。

## 4. 非组员两轮盲测与复测（U01 / U02）
- 原始记录保存目录：`docs/user_testing/`（[U01_blind_test.md](user_testing/U01_blind_test.md)、[U02_blind_test.md](user_testing/U02_blind_test.md)）
- 状态：**U01（2026-12-08）与 U02（2026-12-09）首轮独立盲测已完成并原样留痕；针对 10 项卡点（`U01-01`~`U01-05`、`U02-01`~`U02-05`）的代码修复与对比截图已于 2026-12-11 完成并合入 `main`；两位原试用者（U01、U02）均已于 2026-12-17（`main @ 2e170d7`）完成第二轮独立复测，首轮 10/10 项高优先级卡点全部确认解决、主流程无新增阻塞项（U01 建议的个别提示文案顺口度微调纳入 12/21–12/23 尾项收口）**
