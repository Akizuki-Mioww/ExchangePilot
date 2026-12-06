<p align="left">
  <img src="frontend/public/logo.png" alt="ExchangePilot Logo" width="72" />
</p>

# ExchangePilot · 中山大学本科国际交换项目条件核验与排期工作台

> **产品定位**：具有字段级原文证据溯源能力的校园国际交换申请决策支持工作台（经济金融智能体设计期末小组项目 · P0 工程脚手架）。
>
> **免责声明**：系统只提供资格核验与决策辅助，不代表学校官方审核结果，不预测最终录取概率。

---

## 一、核心特性（P0 最小闭环）

- **单端口预构建托管**：前端使用 React + TypeScript + Vite + Tailwind CSS 构建至 `backend/static/`，由 FastAPI 统一托管，**非开发者试用时无需安装 Node.js**，执行一条命令即可打开完整页面。
- **确定性核心管线**：GPA 边界判定、分制不一致保护、多语种替代及单项小分核验、出分晚于截止检测、学期重叠预警与 What-if 情景模拟全部由 Python 确定性逻辑执行，零模型幻觉。
- **字段级证据溯源**：每项核验结论关联原文摘录（`quote`）、定位（`location`）、来源链接与版本；缺失字段明确存 `null` 并标注原因，冲突条款并列保留不覆盖。
- **无 Key / 断网完整可演示**：无需配置大模型 API Key，即可使用预置样例档案、3 条典型边界样例项目与 1 份明确标注的预存样例通知解析结果跑通全部三视图闭环。

---

## 二、快速开始（单命令启动，试用者无需 Node.js）

### 1. 环境准备（仅需 Python 3.10+）

```powershell
# 克隆仓库并进入根目录
cd ExchangePilot

# 安装 Python 依赖
pip install -r requirements.txt
```

### 2. 单命令启动

```powershell
python run.py
```

或在 Windows PowerShell 中运行：

```powershell
.\scripts\start.ps1
```

启动后在浏览器访问：**http://127.0.0.1:8000**（接口文档：http://127.0.0.1:8000/docs）。

`run.py` 会自动完成：
1. 检查并初始化本地 SQLite 数据库（`backend/database/exchangepilot.db`）；
2. 若数据库为空且未放置正式核验库，自动导入 `data/fixtures/sample_projects.json`（3 条演示样例）；
3. 启动 FastAPI 并托管 `backend/static/` 中的预构建前端页面。

---

## 三、无 API Key 演示指南

系统默认开箱即处于 **「无 Key 样例模式」**：

1. 打开 **http://127.0.0.1:8000**，点击顶部 **「一键填入样例档案 & 样例通知」**；
2. **视图 1（核验与模拟工作台）**：
   - 默认档案（岭南学院金融学大二，GPA 3.2/4.0，雅思 6.0 / 写作 5.5）下，直观看到三类状态：
     - 新加坡国立大学（样例）：`暂不满足`（GPA 与雅思总分/写作缺口）
     - 慕尼黑大学（历史批次样例）：`待核实`（历史批次 + 语言要求“原文未提及”）
     - 苏黎世联邦理工学院（样例）：`不适用`（仅限计算机学院大三）
   - 在左侧 What-if 面板点击 **「GPA 3.5 + 雅思 6.5/写作 6.0」**，可见新加坡国立大学（样例）状态跃迁为 **「新增满足条件」**；点击 **「总分 6.5 但写作 5.5」** 可验证单项小分拦截；将分制切为 `5.0 分制` 可验证分制不一致保护。
   - 展开任意卡片的 **「逐字段原文证据」** 并点击 **「校验关键证据覆盖」**。
3. **视图 2（新通知 AI 解析与复核）**：
   - 点击 **「执行实时 AI 结构化解析」** 可验证无 Key 时明确提示不可用（绝不伪造实时结果）；
   - 点击 **「加载预存样例解析结果」** 加载明确标注的爱丁堡大学演示样例，查看正文与附件并列保留的冲突证据，人工复核后点击 **「确认人工复核并加入本次会话比对」**（仅本次会话生效，不写入公共库）。
4. **视图 3（排期时间轴与 AI 规划报告）**：
   - 查看预计出分晚于截止且补交未知预警、同批学期重叠预警，以及严格按 **「原文事实 / AI 推断 / 待核实项」** 三栏组织的行动清单（无 Key 模式下明确标注为规则模板建议）。

### 启用实时 AI 解析（可选）

有两种安全方式传入 OpenAI 兼容 API Key（绝不写入源码或提交 Git）：
1. 复制 `.env.example` 为本地 `.env` 并填写 `LLM_API_KEY`、`LLM_BASE_URL`、`LLM_MODEL` 后重启 `python run.py`；
2. 或点击页面右上角状态徽章，在弹窗中填入仅内存生效的运行时 API Key。

---

## 四、开发者构建与测试

```powershell
# 一键安装前后端依赖并预构建前端至 backend/static/
.\scripts\setup.ps1

# 仅运行自动化测试（Pytest）与前端类型检查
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

- **A 项目负责人**：`backend/main.py`、`backend/api/`、`backend/schemas/`、`docs/api_contract.md`、`docs/user_testing/`
- **B 数据负责人**：`data/raw/`、`data/verified/`、`data/fixtures/`、`backend/database/`、`docs/data_dictionary.md`
- **C AI 模块负责人**：`backend/ai/`、`backend/prompts/`
- **D 业务逻辑负责人**：`backend/rules/`、`backend/timeline/`、`backend/simulation/`、`backend/tests/test_rules.py`
- **E 前端负责人**：`frontend/src/`、`scripts/`、预构建产物 `backend/static/`

---

## 六、项目文档索引

- **项目开发计划书（V2.1 正式实施稿）**：[`docs/ExchangePilot_项目开发计划书_V2.1.pdf`](docs/ExchangePilot_项目开发计划书_V2.1.pdf)
- **团队与 AI 协作开发规范**：[`AGENTS.md`](AGENTS.md)
- **系统架构设计**：[`docs/architecture.md`](docs/architecture.md)
- **API 接口契约**：[`docs/api_contract.md`](docs/api_contract.md)
- **数据字典（20 核心字段与证据规范）**：[`docs/data_dictionary.md`](docs/data_dictionary.md)
- **分阶段任务清单**：[`docs/task_list.md`](docs/task_list.md)
- **测试与评估报告**：[`docs/test_report.md`](docs/test_report.md)
- **迭代与问题修复记录**：[`docs/iteration_log.md`](docs/iteration_log.md)
- **团队贡献记录**：[`docs/contribution_log.md`](docs/contribution_log.md)

