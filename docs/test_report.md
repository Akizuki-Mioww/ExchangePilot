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
  - `python -m pytest backend/tests/ -v`：**17 passed, 0 failed**（耗时 0.59s，Python 3.14.4 / Pytest 9.2.0）。
  - `cd frontend && npm run build`：TypeScript 严格校验（`tsc --noEmit`）零报错，Vite 2.71s 构建产物已输出至 `backend/static/`（`index.html`、`assets/index-*.css`、`assets/index-*.js`、`favicon.svg`）。
  - `python run.py` 单命令启动验证：自动初始化 `backend/database/exchangepilot.db` 并导入 3 条预置样例；实测 `GET /` 返回 HTTP 200（`text/html; charset=utf-8`），`GET /api/health` 返回 `status="ok"` / `static_ready=true` / `mode="NO_KEY_DEMO"`，`GET /api/projects` 返回 `total=3`（`DEMO-SYSU-2026F-01`、`DEMO-SYSU-2025F-02`、`DEMO-SYSU-2026F-03`）。

## 2. 综合测试集（目标 ≥ 30 案例）
- 状态：**待 D / C 成员在真实项目入库后补充执行**

## 3. 通用大模型 vs ExchangePilot 对照实验
- 状态：**待开展**（需基于真实官方通知集与人工标准答案开展）

## 4. 非组员独立盲测与复测（U01 / U02）
- 原始记录保存目录：`docs/user_testing/`
- 状态：**待 A 项目负责人 12/15 前确定试用者后开展**
