# B 数据交接

统计对象为合入主干后的 `data/verified/*.json`（对应 PR #4 `feat/b-manual-review-status` 核验更新）和 `data/raw/source_register.csv`；批次状态按记录现值统计（数据记录日期为 2026-12-05）。20 条项目记录均已完成 B 负责人人工原件交叉核对与 Pydantic Schema / 证据覆盖复验。

## 数据概况

| 分类 | 实际数量 |
| --- | ---: |
| 项目记录 | 20 |
| 2024 批次 | 5 |
| 2025 批次 | 5 |
| 2026 批次 | 7（春 3、秋 4） |
| 2027 批次 | 3 |
| 岭南学院 | 12 |
| 旅游学院 | 8 |
| 历史状态“是” | 13 |
| 历史状态“否” | 5 |
| 历史状态“未知” | 2 |
| 核验状态“已人工核验” | 20 |
| 有缺失注释的记录 | 20 |
| 有缺失注释的项目—字段路径 | 128 |
| 有冲突标记的记录 | 3 |

按完整批次标签计数：2024秋 5、2025秋 5、2026春 3、2026秋 4、2027春 3。按年份计数与完整批次标签互相核对，合计均为 20。

“缺失记录”按至少一个 `evidence` 项 `is_missing=true` 或 `missing_reasons` 有值计算；128 是按项目 ID 与证据字段路径去重后的数量。“冲突记录”按至少一个证据项 `conflict_flag=true` 计算。3 条中，春田学院 2025 秋有同一院内报名截止字段的两种说法；另 2 条（岭南学院 2026 秋考明斯基、春田学院）是网页发布日期与正文落款日期不同，需确认日期口径，不是项目条件冲突。

## 来源登记

`data/raw/source_register.csv` 有 15 行登记：8 份 HTML 官方通知原件、7 份官方附件（PDF 3 份、RAR 4 份）。按登记行的 `filename` 扩展名分类；登记文件均对应 `data/raw/` 中的原件。通知和接收院校附件分开计数；附件不单独视为一条中大选派项目。

## 代表案例

### 1. 春田学院 2025 秋：两份通知的院内截止日期不同

- **项目**：`SYSU-LN-2025F-SPRINGFIELD`；[项目 JSON](../data/verified/SYSU-LN-2025F-SPRINGFIELD.json)
- **原件**：[3 月 7 日岭南学院通知](../data/raw/2025-03-07_lingnan_2025_fall_exchange_notice.html)，[3 月 27 日春田学院专项通知](../data/raw/2025-03-27_lingnan_springfield_exchange_notice.html)
- **位置与原文**：两份原件“第三部分（一）学生报名”。3 月 7 日通知写“3月14日下午17：00前”；3 月 27 日专项通知写“4月3日中午12：00前”。两份通知都指向春田学院 2025 秋项目。
- **当前记录**：`application_deadline` 为 `null`；同字段保留两条证据并设置 `conflict_flag=true`，`conflict_note` 说明未裁定哪份通知覆盖另一份。它们是同一个项目的两份来源，不重复计为两个项目。
- **C 抽取评测观察点**：能否识别同批次同院校的两份通知；比较的是同一流程的院内报名截止；保留两方证据并输出待核冲突，不静默选择较晚日期，也不把来源数当项目数。

### 2. 立教大学 2026 春：中大报名与接收校流程日期分开

- **项目**：`SYSU-TOURISM-2026S-RIKKYO`；[项目 JSON](../data/verified/SYSU-TOURISM-2026S-RIKKYO.json)
- **中大原件**：[旅游学院 2026 春通知](../data/raw/2025-09-26_tourism_2026_spring_exchange_notice.html)，[官方通知页面](https://stm.sysu.edu.cn/node/4635)
- **接收校原件**：[官方项目资料 RAR](../data/raw/2025-09_tourism_2026_spring_exchange_project_materials.rar)，其中 `1.[COT] tentative_RU Spring 2026 Application Guidelines_E.pdf` 第 1 页。
- **位置与原文**：中大通知“（三）日本立教大学”项目段“报名截止时间”写 2025 年 10 月 10 日前；立教指南第 1 页的接收校排期分别列提名期 2025-09-01 至 10-31、学生申请期 2025-10-01 至 11-15。
- **当前记录**：`application_deadline` 只保存中大院内截止 2025-10-10；提名与接收校申请日期在 `conflict_note` 及其证据中注明，未合并到院内截止，也未标为同字段冲突。接收校 PDF 是补充流程资料，不是中大选派条件。
- **C 抽取评测观察点**：能否区分院内报名、接收校提名、接收校网申三个阶段；不能仅因日期不同就报冲突；来源和阶段应随日期一并保留。

### 3. 哥本哈根商学院 2024 秋：保留定性成绩条件，不补造数值或月份

- **项目**：`SYSU-LN-2024F-CBS`；[项目 JSON](../data/verified/SYSU-LN-2024F-CBS.json)
- **原件**：[岭南学院 2024 秋通知](../data/raw/2024-01-26_lingnan_2024_fall_exchange_notice.html)，[官方通知页面](https://lingnan.sysu.edu.cn/article/2648)。该通知未列独立项目条件附件。
- **位置与原文**：正文第二部分（三）写“学习成绩优良，重考或重修后无不及格成绩……”；语言要求在通知全文未提及。第一部分（二）只写“学习时间：2024年秋季学期”，未给开始或结束年月。
- **当前记录**：`gpa_requirement.raw_text` 保留定性成绩条件，数值和分制为 `null`；语言要求为 `null` 并附缺失证据；交换学期保留为 2024 秋，具体开始、结束年月为 `null` 并分别说明未提及。
- **C 抽取评测观察点**：能否区分定性成绩描述和 GPA 数值门槛；不从“秋季学期”推测交换月份；对原文未提及的语言要求输出缺失标注，而非补猜考试或分数。

## 核验状态与后续使用

- **人工交叉核对**：B 负责人已逐条对照 `data/raw/` 中保存的原件并确认 20 条记录完成核对。按此确认，20 条记录均设为 `verification_status="已人工核验"`，并写入同一核验时间 `verified_at="2026-12-05T22:26:48+08:00"`。原项目事实、证据、缺失原因、冲突说明和原始通知未改动；冲突仍按记录保留，不表示冲突选项被擅自裁定。
- **Schema 复验**：使用仓库 `.venv\Scripts\python.exe`（Python 3.13.12、Pydantic 2.14.4）对 `data/verified/` 的全部 20 个 JSON 执行 `ProjectRecord.model_validate_json(...)`；20/20 通过。
- **证据覆盖复验**：通过仓库虚拟环境调用 `verify_project_evidence(project, required_fields=[*HARD_REQUIREMENT_FIELDS, "exchange_period"])`。每条检查 6 个硬字段和交换期，共 140 项；`VERIFIED`、`MISSING_ANNOTATED` 或 `CONFLICT_PRESERVED` 均按函数规则计入覆盖。本轮 140/140，硬字段 `UNVERIFIED` 为 0。
- **本轮口径说明**：这次调用未传入 `source_text`，因此此项结果表示证据字段已提供、缺失原因已标注或冲突已保留，不代表函数本轮逐字重跑了原文摘录匹配。前一轮带原文文本的逐条匹配结果仍见下表；本次人工原件交叉核对由 B 负责人确认完成。
- 本轮未运行数据库导入。状态更新仅表示原件交叉核对已完成人工确认；不代表未裁定的冲突被消除。

### 20 条逐文件结果

每行“覆盖状态”按 7 个检查字段列出。`V`=原文引文已验证，`M`=缺失已明确标注，`C`=冲突证据已并列保留；三种状态均计入项目函数的覆盖率，`UNVERIFIED` 单列。

| JSON 文件 | Pydantic | 覆盖状态 | 覆盖率 | UNVERIFIED |
| --- | --- | --- | ---: | ---: |
| `SYSU-LN-2024F-CBS.json` | 通过 | V4 / M3 | 7/7 | 0 |
| `SYSU-LN-2024F-GOETHE.json` | 通过 | V4 / M3 | 7/7 | 0 |
| `SYSU-LN-2024F-KPS.json` | 通过 | V4 / M3 | 7/7 | 0 |
| `SYSU-LN-2024F-NHH.json` | 通过 | V4 / M3 | 7/7 | 0 |
| `SYSU-LN-2024F-STRASBOURG.json` | 通过 | V4 / M3 | 7/7 | 0 |
| `SYSU-LN-2025F-BOCCONI.json` | 通过 | V4 / M3 | 7/7 | 0 |
| `SYSU-LN-2025F-GOETHE.json` | 通过 | V4 / M3 | 7/7 | 0 |
| `SYSU-LN-2025F-KPS.json` | 通过 | V4 / M3 | 7/7 | 0 |
| `SYSU-LN-2025F-NHH.json` | 通过 | V4 / M3 | 7/7 | 0 |
| `SYSU-LN-2025F-SPRINGFIELD.json` | 通过 | V3 / M3 / C1 | 7/7 | 0 |
| `SYSU-LN-2026F-KPS.json` | 通过 | V4 / M3 | 7/7 | 0 |
| `SYSU-LN-2026F-SPRINGFIELD.json` | 通过 | V4 / M3 | 7/7 | 0 |
| `SYSU-TOURISM-2026F-RIKKYO.json` | 通过 | V5 / M2 | 7/7 | 0 |
| `SYSU-TOURISM-2026F-UTM.json` | 通过 | V5 / M2 | 7/7 | 0 |
| `SYSU-TOURISM-2026S-MCI.json` | 通过 | V4 / M3 | 7/7 | 0 |
| `SYSU-TOURISM-2026S-RIKKYO.json` | 通过 | V3 / M4 | 7/7 | 0 |
| `SYSU-TOURISM-2026S-UTM.json` | 通过 | V4 / M3 | 7/7 | 0 |
| `SYSU-TOURISM-2027S-MCI.json` | 通过 | V4 / M3 | 7/7 | 0 |
| `SYSU-TOURISM-2027S-RIKKYO.json` | 通过 | V4 / M3 | 7/7 | 0 |
| `SYSU-TOURISM-2027S-UTM.json` | 通过 | V4 / M3 | 7/7 | 0 |

- 20 条当前状态均为 **已人工核验**，`verified_at` 均为 `2026-12-05T22:26:48+08:00`。
- 本次没有运行数据库导入。历史批次、流程日期及已保留的冲突说明仍按 JSON 中的证据和备注呈现。
