# ExchangePilot 迭代与问题修复记录

| 日期 | 版本/分支 | 场景或问题 | 原因分析 | 修改方式 | 复测结果 |
| --- | --- | --- | --- | --- | --- |
| 2026-12-04 | `v0.1.0-p0`（脚手架初始化） | 完成五人并行开发 P0 最小可运行工程搭建 | 需先统一 20 字段契约、7 个接口、单命令启动与无 Key 样例闭环 | 创建完整目录、`backend/schemas/`、SQLite 种子、确定性三引擎、AI 降级管线、三视图前端预构建及自动化测试；并修复 `DEMO-SYSU-2025F-02` 缺失 `exchange_period` 证据项与 PyMuPDF 2.2 导入警告 | `npm run build` 通过；`pytest` 17/17 全绿；`python run.py` 单命令启动与接口实测通过 |
| 2026-12-04 | `feat/ai`（C 模块增强） | 补齐复杂附件解析、防幻觉证据回查、环境变量一致性与评测工具 | 真实通知常含 `.xlsx` 汇总表与扫描件/图片；`DEEPSEEK_*` 与 `LLM_*` 配置项此前未互通；长文档截断、模型枚举微漂移及带冲突标记的伪造摘录存在联调风险 | 在 `backend/ai/` 补齐 `.xlsx`/云端视觉解析、空白表拦截、`DEEPSEEK_* -> LLM_*` 双向兼容（同步 `backend/config.py`）、18,000 字截断显式告警、枚举与数值字符串保守规整、冲突摘录回查防护，并新增 `backend/ai/evaluator.py` 支持实机冒烟、抽取准确率评测与“通用大模型 vs ExchangePilot”对照实验 | `pytest backend/tests/ -v` 49/49 全绿；`python -m backend.ai.evaluator --help` 无警告通过 |
| 2026-12-05 | `feat/e-frontend-polish`（基线验证） | `python run.py` 在 cp1252 控制台/输出重定向场景下启动即崩溃，`UnicodeEncodeError`（横幅中文无法编码，position 26-41） | Windows 终端代码页为 cp1252（英文系统、CI 或输出被管道捕获）时，`sys.stdout` 默认编码无法表示横幅中的中文字符 | 在 `run.py` 新增 `_ensure_utf8_console()`：对 stdout/stderr 执行 `reconfigure(encoding="utf-8", errors="replace")` 并容错，所有横幅字符原样保留（未删 emoji/中文） | 不设 `PYTHONIOENCODING` 直接 `python run.py` 启动成功，横幅中文正常输出，`/api/health`、首页与业务接口实测通过 |
