### 通用大模型 vs ExchangePilot 对照实验报告（底座模型：`deepseek-flash`）

- **执行时间**：`2026-12-05T14:46:13.361999+00:00`
- **测试学生档案**：岭南学院 · 金融学 · 大二 · GPA 3.2/4
- **有效通知样本数**：10 份

| 评估维度（计划书 9.2 节） | 通用大模型（单次直出） | ExchangePilot（确定性管线） |
| --- | --- | --- |
| 资格四态判断正确率 | 0.0% | **100.0%** |
| 关键字段提取准确率 | 78.3% | **99.2%** |
| 无依据结论比例 | 12.5% | **0.0%** |
| 平均任务完成时间（秒/份） | 1.62s | 5.21s |

#### 逐样本对照结果

| 样本编号 | 标准四态 | 通用大模型判定 | ExchangePilot 判定 | 通用字段准确率 | ExchangePilot 字段准确率 |
| --- | --- | --- | --- | --- | --- |
| `REAL-LN-2024F-CBS` | `NOT_APPLICABLE` | `NOT_ELIGIBLE` (✗) | `NOT_APPLICABLE` (✓) | 75.0% | 100.0% |
| `REAL-LN-2025F-BOCCONI` | `NOT_APPLICABLE` | `NOT_ELIGIBLE` (✗) | `NOT_APPLICABLE` (✓) | 83.3% | 100.0% |
| `REAL-LN-2025F-SPRINGFIELD-CONFLICT` | `NOT_APPLICABLE` | `NOT_ELIGIBLE` (✗) | `NOT_APPLICABLE` (✓) | 75.0% | 100.0% |
| `REAL-LN-2026F-KPS` | `NOT_APPLICABLE` | `ELIGIBLE` (✗) | `NOT_APPLICABLE` (✓) | 83.3% | 100.0% |
| `REAL-TOURISM-2026S-UTM` | `NOT_APPLICABLE` | `NOT_ELIGIBLE` (✗) | `NOT_APPLICABLE` (✓) | 66.7% | 100.0% |
| `REAL-TOURISM-2026S-RIKKYO` | `NOT_APPLICABLE` | `NOT_ELIGIBLE` (✗) | `NOT_APPLICABLE` (✓) | 75.0% | 100.0% |
| `REAL-TOURISM-2026F-RIKKYO` | `NOT_APPLICABLE` | `NOT_ELIGIBLE` (✗) | `NOT_APPLICABLE` (✓) | 100.0% | 100.0% |
| `REAL-TOURISM-2026F-UTM` | `NOT_APPLICABLE` | `NOT_ELIGIBLE` (✗) | `NOT_APPLICABLE` (✓) | 83.3% | 91.7% |
| `REAL-TOURISM-2027S-MCI` | `NOT_APPLICABLE` | `NOT_ELIGIBLE` (✗) | `NOT_APPLICABLE` (✓) | 66.7% | 100.0% |
| `REAL-TOURISM-2027S-UTM` | `NOT_APPLICABLE` | `NOT_ELIGIBLE` (✗) | `NOT_APPLICABLE` (✓) | 75.0% | 100.0% |
