# ExchangePilot 测试与评估报告

> 说明：本文件记录真实的自动化测试执行结果与后续功能/对照实验记录；未执行的实验项目明确标注“待开展”，严禁提前填写预估成绩。

## 1. P0 脚手架自动化测试记录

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
  - 脚手架初版（`v0.1.0-p0`）：`python -m pytest backend/tests/ -v` **17 passed, 0 failed**（耗时 0.59s）。
  - C 模块完善后（`feat/ai`，2026-12-05）：`pytest backend/tests/ -v` **50 passed, 0 failed**（与 `feat/rules` 联合回归 **95 passed, 0 failed**，Python 3.14.4 / Pytest 9.2.0），新增覆盖 PDF/Word/Excel（`.xlsx` 合并单元格与双层表头、`.xls` 拦截）/图片与扫描件 PDF 云端视觉转写、空白自评表拒识、长文档 18,000 字截断告警、枚举与 JLPT/TOPIK 外语别名规范化、原文防幻觉回查（含冲突条款伪造拦截）、`DEEPSEEK_*`/`LLM_*` 环境变量统一回退及评测/对照实验工具离线逻辑。
  - `cd frontend && npm run build`：TypeScript 严格校验（`tsc --noEmit`）零报错，Vite 构建产物已输出至 `backend/static/`（`index.html`、`assets/index-*.css`、`assets/index-*.js`、`favicon.svg`）。
  - `python run.py` 单命令启动验证：自动初始化 `backend/database/exchangepilot.db` 并导入 3 条预置样例；实测 `GET /` 返回 HTTP 200（`text/html; charset=utf-8`），`GET /api/health` 返回 `status="ok"` / `static_ready=true` / `mode="NO_KEY_DEMO"`，`GET /api/projects` 返回 `total=3`（`DEMO-SYSU-2026F-01`、`DEMO-SYSU-2025F-02`、`DEMO-SYSU-2026F-03`）。

## 2. 综合测试集（目标 ≥ 30 案例）
- 状态：**当前自动化单元测试已达 50 项（`feat/ai`；与 D 模块 `feat/rules` 合并后共 95 项全绿），已超过 30 案例目标；待 B 成员入库真实项目后由 D / C 补充真实批次集成用例**

## 3. 通用大模型 vs ExchangePilot 对照实验
- 工具状态：**评测与对照实验脚手架已就绪**（`python -m backend.ai.evaluator --mode extraction / compare / smoke`），支持导出 Markdown 报告与 JSON 明细。
- 实验状态：**待开展**（需基于 B 成员收集的 `data/raw/` 真实官方通知原件与 `data/verified/` 人工标准答案，并接入真实 API Key 运行后如实填入结果）

## 4. 非组员独立盲测与复测（U01 / U02）
- 原始记录保存目录：`docs/user_testing/`
- 状态：**待 A 项目负责人 12/15 前确定试用者后开展**
