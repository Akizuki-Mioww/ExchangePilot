<p align="left">
  <img src="frontend/public/logo.png" alt="ExchangePilot Logo" width="72" />
</p>

# ExchangePilot · 中山大学本科国际交换项目条件核验与排期工作台

> **产品定位**：具有字段级原文证据溯源能力的校园国际交换申请决策支持工作台（经济金融智能体设计期末小组项目）。
>
> **免责声明**：系统只提供资格核验与决策辅助，不代表学校官方审核结果，不预测最终录取概率。

---

## 一、核心特性

- **20 条人工核验真实中大交换项目库**：单命令启动默认自动加载岭南学院（12 条）与旅游学院（8 条）2024 秋–2027 春共 **20 条** 真实交换项目记录（来源 8 份官网通知与 7 份附件原件，20/20 通过 Schema 校验与人工复核，字段级原文证据覆盖率 100%）。
- **单端口预构建托管**：前端基于 React + TypeScript + Vite + Tailwind CSS 预构建至 `backend/static/`，由 FastAPI 统一托管，**非开发者盲测试用无需安装 Node.js**，执行一条命令即可打开完整页面。
- **100% 确定性硬核验与排期管线**：GPA 边界与分制保护、多语种替代与小分/等级制（IELTS / TOEFL / CET-6 / TEM-4 / DUOLINGO / JLPT N1–N5 / TOPIK 1级–6级）、届别与入学年份自动映射、双专业/大类分流匹配、特殊条款提示、出分晚于截止、成绩有效期、同批学期重叠检测及 What-if 情景模拟全部由 Python 确定性代码执行，零模型幻觉。
- **字段级原文证据与防幻觉护栏**：所有核心条件保留 `quote`、`location`、`source_url`、`notice_version`；原文缺失字段显式存 `null` 并写明原因，跨通知冲突条款（如春田学院 2025 秋双截止日）并列保留不静默覆盖；新上传通知经人工复核后仅加入本次会话比对（`is_session_only=true`），绝不污染公共项目库。
- **对比、导出与交互增强能力**：
  - **多项目横向对比矩阵（视图 1）**：支持在项目卡片勾选 **2–4 个**项目并排对比 9 大确定性维度（批次状态、四态结论与缺口、适用对象、GPA/外语门槛、截止日、是否允许补交、交换起止、缺失项与冲突标注），并支持一键跳转卡片展开原文证据。
  - **离线 PDF 打印 & RFC 5545 `.ics` 排期日历导出（视图 3）**：原生 `window.print()` 离线 A4 排版打印（自动隐藏导航与交互按钮，保留脱敏档案摘要、四态统计、冲突预警、时间表、三栏行动清单与底部免责声明）；`.ics` 日历导出自动为网申截止与语言截止添加提前 7 天 / 提前 3 天提醒闹钟（`VALARM`），兼容 Apple 日历、Outlook 与飞书日历。
  - **可选原生 Function Calling 对话式 AI 助手抽屉**：顶栏点击 **「AI 助手（工具调用）」** 从右侧滑出，仅基于 OpenAI SDK 原生 `tools` / `tool_calls` 协议编排 5 个后端确定性工具（`search_projects` / `check_eligibility` / `check_timeline` / `simulate_what_if` / `get_project_evidence`），每条 AI 回复下方可折叠/展开 **工具调用轨迹（Tool Call Trace）**，内置 `max_steps=5` 防死循环上限与录取承诺词过滤；无 Key 时清晰提示离线状态。
  - **个性化多志愿无重叠规划（视图 3）**：结合档案中的 `preferred_regions`（意向地区）与确定性排期引擎的 `TERM_OVERLAP` 冲突结果，在「原文事实 / AI 推断 / 待核实项」三栏清单中给出意向地区优先且无学期重叠的多志愿推荐组合（无 Key 规则模板与在线 AI 模式均支持）。
  - **可选飞书自定义机器人高风险预警推送（视图 3）**：仅内存透传 Webhook URL（绝不落盘、不写日志），开启严格 SSRF 白名单（仅允许 `https://open.feishu.cn/open-apis/bot/v2/hook/` 或 `https://open.larksuite.com/open-apis/bot/v2/hook/` 前缀）；不配置完全不影响任何其他功能。

---

## 二、快速开始（双击一键启动，试用者无需 Node.js）

### 方式一：Windows 绿色免安装便携版 / 一键双击启动（推荐非开发者使用）

- **零依赖绿色便携版（无需 Python / Node.js）**：前往 [GitHub Releases（v1.0.0）](https://github.com/Akizuki-Mioww/ExchangePilot/releases/tag/v1.0.0) 或 [直链下载 `ExchangePilot-Windows-Portable.zip`（54.96 MB）](https://github.com/Akizuki-Mioww/ExchangePilot/releases/download/v1.0.0/ExchangePilot-Windows-Portable.zip)，完整解压后直接双击目录内的 **`ExchangePilot.exe`** 即可自动初始化 20 条真实项目库、自动探测空闲端口并弹出系统默认浏览器（开发者可在本地执行 `.\scripts\build_exe.ps1` 一键复现打包，产物严格不含 `.env` 与 `.db`）。
- **源码目录一键双击启动（需 Python 3.10+）**：在项目根目录直接双击 **`启动ExchangePilot.bat`**，自动优先使用 `.venv\Scripts\python.exe`、检测核心依赖、自动探测空闲端口（首选 `8000`，被占用时递增探测 `8001–8020`），就绪后**自动弹出系统默认浏览器**打开工作台。

### 方式二：命令行启动（Windows / macOS / Linux 通用）

```powershell
# 克隆仓库并进入根目录
cd ExchangePilot

# 首次使用安装 Python 依赖
pip install -r requirements.txt

# 单命令启动（自动探测空闲端口并打开默认浏览器）
python run.py

# 如脚本或自动化环境不希望自动弹窗，可追加 --no-browser
python run.py --no-browser
```

或在 Windows PowerShell 中运行：

```powershell
.\scripts\start.ps1
```

启动后浏览器默认访问：**http://127.0.0.1:8000**（若端口被占用则按终端打印的实际端口访问；接口文档：`/docs`）。

`run.py` 启动时会自动完成：
1. 检查首选端口（默认 `8000`），若被占用自动递增探测 `8001–8020` 空闲端口；
2. 检查并初始化本地 SQLite 数据库（`backend/database/exchangepilot.db`），自动导入 `data/verified/` 中全部 **20 条人工核验真实项目**（若不存在核验目录则回退至 `data/fixtures/sample_projects.json`）；
3. 启动 FastAPI 并托管 `backend/static/` 中的预构建前端页面，就绪后自动打开默认浏览器（可通过 `--no-browser` 关闭）。

---

## 三、无 API Key / 断网开箱试用指南

无 API Key 或完全断网环境下，系统所有确定性能力均 **100% 可用**（包括 20 条真实项目四态核验、What-if 模拟、多项目横向对比、证据高亮搜索与覆盖率校验、排期冲突检测、离线 PDF 打印、`.ics` 日历与 Markdown 导出、三栏规则模板规划，以及视图 2 的预存样例解析复核）：

1. **视图 1（核验与模拟工作台）**：
   - 打开 **http://127.0.0.1:8000**，左侧脱敏档案默认载入 **岭南学院 · 金融学（2025 级大二，GPA 3.2/4.0，雅思 6.0 / 各单项 6.0）**，可直接自由手填学院（后台自动识别中大院系别称）、专业、年级、GPA/分制、多条外语成绩及目标交换学期；档案与会话临时项目会自动缓存在当前浏览器 `localStorage`（刷新不丢失，绝不存储密钥或 NetID），并支持一键「**重置**」档案或「**清空全部**」临时项目；
   - 修改任意档案字段后按钮上方会实时提示改动，支持点击 **「档案已改动 · 点击重新核验」** 或在输入框内直接按回车键刷新四态结果；
   - 查看顶部四态统计（`满足已知条件` / `暂不满足` / `待核实` / `不适用`，均可点击筛选）及每张项目卡片的逐维度核验结果；
   - 展开任意卡片的 **「逐字段原文证据」**（可搜索关键词高亮，或查看如 **美国春田学院 2025 秋** 跨通知双截止日冲突证据、**丹麦哥本哈根商学院 2024 秋** 定性成绩待核实依据）并点击 **「校验关键证据覆盖」**；
   - 在项目卡片右上角勾选 **2–4 个**项目的 **「加入对比」**，通过底部悬浮对比栏打开 **多项目横向对比矩阵**，支持一键跳转回卡片展开原文证据；
   - 在左侧 **What-if 情景模拟** 面板调整假设 GPA、外语成绩/四项小分/等级或出分日期，实时对比模拟前后的四态变化与已消除缺口；也可切换分制验证「分制不一致保护」。
2. **视图 2（新通知 AI 解析与复核）**：
   - 支持点击选择、**拖拽上传** `.pdf` / `.docx` / `.xlsx` / `.txt` / `.png` / `.jpg` / `.jpeg` / `.webp`，支持在页面内直接 **`Ctrl+V` 粘贴剪贴板截图**（附缩略图预览），也支持直接粘贴通知正文；
   - **教务系统弹窗自登录连续拉取（可选，仅本机）**：展开「**教务系统弹窗自登录拉取**」卡片，由用户在本机弹出的官方无痕窗口中手动完成 NetID 登录（绝不收集密码或保存 Cookie）；登录一次后可不限次数切换并点击 **「读取当前已打开页面」** 连续抓取多条公告正文与官方附件清单（自动识别标题，且绝不自动批量下载附件），结束后点 **「完成并关闭窗口」** 销毁内存态；切换已读取的多条公告时提供过期草稿提醒与「**加入会话并载入下一条**」快捷衔接；
   - 无 Key 时点击 **「执行实时 AI 结构化解析」** 会明确提示 `UNAVAILABLE_NO_KEY`（绝不伪造实时抽取）；
   - 点击 **「加载预存样例解析结果」** 可加载明确标注的「香港大学 2027 秋」演示样例，核对正文与附件并列保留的冲突证据并编辑字段，点击 **「确认人工复核并加入本次会话比对」**（仅在本次会话生效，顶部工作台 Tab 显示 `+N` 角标，绝不写入公共 SQLite 库）。
3. **视图 3（排期时间轴与 AI 规划报告）**：
   - 查看按 4 类风险分组折叠的排期冲突预警（出分晚于截止、补交规则未知、成绩过期、同批学期重叠），顶部支持按学校搜索多选联动过滤，网申/语言截止日旁自动展示 **「今日截止 / 剩 X 天 / 已截止」** 确定性倒计时徽章，并查看严格按 **「原文事实 / AI 推断 / 待核实项」** 三栏组织的行动清单（含意向地区优先的无重叠多志愿组合建议）；
   - 一键使用 **「复制 Markdown」**、**「下载 .md」**、**「导出排期日历（.ics）」**（截止日自带提前 7 天/3 天提醒）与 **「打印 / 导出 PDF」**（离线原生 A4 排版）；如需群内提醒，可点击可选入口 **「推送高风险预警到飞书」**。
4. **右上角可选「AI 助手（工具调用）」侧边抽屉**：
   - 无 Key 时抽屉顶部明确提示当前为离线模式、左侧确定性工作台全量可用；配置 Key 后可直接使用内置示例提问（如“帮我找欧洲且无冲突的项目”“查一下春田学院 2025 秋为什么有冲突？”），并在每条回复下方展开 **工具调用轨迹** 查看每步确定性工具的入参、返回与耗时。

### 开启在线 AI 能力（可选）

系统支持两种安全方式配置 DeepSeek / OpenAI 兼容 API Key（绝不写入源码、日志或 Git）：
1. **本地 `.env` 文件**：复制 `.env.example` 为本地 `.env`，填写 `DEEPSEEK_API_KEY`、`DEEPSEEK_BASE_URL`、`DEEPSEEK_MODEL`（亦兼容 `LLM_API_KEY` / `LLM_BASE_URL` / `LLM_MODEL`；如需图片/扫描件视觉识别可按需配置 `VISION_*`）后重启 `python run.py`；
2. **前端内存弹窗**：点击页面右上角运行模式按钮，在弹窗中填写运行时 Key、Base URL 与模型名（仅保存在当前页面内存，随请求头透传，不写入 `localStorage`）。

### 开启教务系统弹窗自登录拉取（可选依赖 Playwright）

如希望在源码运行模式下启用视图 2 的「教务系统弹窗自登录拉取」，安装可选依赖 `playwright` 即可（默认优先启动系统自带 **Edge** 或 **Chrome** 临时无痕窗口，仅在无系统浏览器时才回退至 Playwright 自带 Chromium，无需强制下载第二行）：

```powershell
pip install playwright
python -m playwright install chromium
```

> **优雅降级说明**：Playwright 完全为**可选依赖**（绿色便携版 `.exe` 亦不捆绑浏览器内核以保持轻量化）。即使未安装 Playwright 或处于完全离线/断网环境，`python run.py` 单命令启动与全部核心功能（20 条核验、What-if 模拟、横向对比、排期冲突检测、PDF/.ics 导出、拖拽文件上传与 `Ctrl+V` 截图粘贴解析）均 **100% 正常可用**，点击教务弹窗入口时会返回清晰的 `DEPENDENCY_MISSING` 提示与安装指引。

---

## 四、开发者构建、数据校验与自动化测试

```powershell
# 一键安装前后端依赖并预构建前端至 backend/static/
.\scripts\setup.ps1

# 校验 20 条已人工核验真实数据（Schema + 7 字段原文证据 100% 覆盖）
python -m backend.database.seed --validate-only

# 从 data/verified/ 重建本地 SQLite 项目库
python -m backend.database.seed --reset

# 运行全量自动化单元与集成测试（当前 182 passed, 0 failed）
python -m pytest backend/tests/ -v

# 一键运行 Pytest 与前端 TypeScript 严格校验
.\scripts\test.ps1

# 前端热重载联调（后端 :8000 + Vite :5173）
.\scripts\dev.ps1

# 前端改动后务必重新构建静态产物再提交
cd frontend
npm run build
```

---

## 五、五人团队开发入口

请先阅读根目录 [AGENTS.md](AGENTS.md) 了解模块归属、契约同步红线与分支规范：

- **组长（系统集成与 AI 负责人）**：`backend/main.py`、`backend/config.py`、`backend/api/`、`backend/schemas/`、`backend/ai/`、`backend/prompts/`、`run.py`、`AGENTS.md`、`docs/architecture.md`、`docs/api_contract.md`、`docs/task_list.md`、`docs/sessions/`
- **盲测与报告负责人**：`docs/user_testing/`、中期与终版项目报告文档
- **官方数据与证据库负责人**：`data/raw/`、`data/verified/`、`data/fixtures/`、`backend/database/`、`docs/data_dictionary.md`、`docs/data_handoff_b.md`
- **规则与排期引擎负责人**：`backend/rules/`、`backend/timeline/`、`backend/simulation/`、`backend/tests/test_rules.py`、`backend/tests/test_verified_integration.py`
- **前端工作台负责人**：`frontend/`、`backend/static/`、`scripts/`、`README.md`

---

## 六、项目文档索引

- **项目开发计划书**：[`docs/ExchangePilot_项目开发计划书.pdf`](docs/ExchangePilot_项目开发计划书.pdf) / [`Word 版`](docs/ExchangePilot_项目开发计划书.docx)
- **中期进度报告**：[`docs/ExchangePilot_中期进度报告.docx`](docs/ExchangePilot_中期进度报告.docx) / [`Markdown 版`](docs/midterm_report.md)
- **非组员两轮盲测与复测模板**：[`docs/user_testing/`](docs/user_testing/)
- **团队与 AI 协作开发规范**：[`AGENTS.md`](AGENTS.md)
- **系统架构设计**：[`docs/architecture.md`](docs/architecture.md)
- **API 接口契约**：[`docs/api_contract.md`](docs/api_contract.md)
- **数据字典（20 核心字段与证据规范）**：[`docs/data_dictionary.md`](docs/data_dictionary.md)
- **官方数据核验交接说明**：[`docs/data_handoff_b.md`](docs/data_handoff_b.md)
- **分阶段任务清单**：[`docs/task_list.md`](docs/task_list.md)
- **测试与评估报告**：[`docs/test_report.md`](docs/test_report.md)
- **迭代与问题修复记录**：[`docs/iteration_log.md`](docs/iteration_log.md)
- **团队贡献记录**：[`docs/contribution_log.md`](docs/contribution_log.md)
