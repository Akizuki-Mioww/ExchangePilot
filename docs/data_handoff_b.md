# B 数据交接

统计对象为当前分支 `feat/b-data-verified-projects` 中的 `data/verified/*.json` 和 `data/raw/source_register.csv`；批次状态按记录现值统计（数据记录日期为 2026-12-05）。本文件只汇总现有数据，不代表已完成人工核验或正式 Schema 校验。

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
| 核验状态“AI待复核” | 20 |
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

- 校验使用项目虚拟环境 `.venv\Scripts\python.exe`（Python 3.13.12，Pydantic 2.14.4），没有安装或升级依赖。实际在 PowerShell 中将校验循环经 `@' ... '@ | .\.venv\Scripts\python.exe -` 送入虚拟环境 Python。
- 循环对每个文件执行 `ProjectRecord.model_validate_json(path.read_text(encoding="utf-8"))`；20/20 条 Pydantic Schema 校验通过。
- 循环对每个模型执行项目函数 `verify_project_evidence(project, required_fields=[*HARD_REQUIREMENT_FIELDS, "exchange_period"], source_text=source_for(project))`。`source_for` 按证据 URL 查找 `source_register.csv` 对应的 `data/raw/` 官方 HTML/PDF 原件；RAR 只在临时目录中读取其 PDF 文本，不运行附件。
- 覆盖率按函数实现计算：`(verified_count + missing_annotated_count) / total_checked`。为覆盖 `HARD_REQUIREMENT_FIELDS` 中的 6 个硬字段，并同时检查交换期，每条记录检查 7 个字段，共 140 项；140 项均有命中证据、明确缺失标注或冲突保留，覆盖率 **140/140（100%）**，硬字段 `UNVERIFIED` **0 项**。缺失字段以 `MISSING_ANNOTATED` 计入覆盖，100% 不代表所有条件都有原文数值；春田学院冲突字段以 `CONFLICT_PRESERVED` 计入覆盖，仍需人工裁定。
- 首轮校验发现澳门旅游大学 2026 春的接收校语言附件长引文为 `UNVERIFIED`。依据接收校信息表 PDF 第 2 页，将对应附件引文拆为逐行原文并保留接收校条件属性后，复跑全部 20 条通过。仅修复了该项目 JSON；其他项目 JSON 未改。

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

- 20 条当前仍全部为 **AI待复核**；没有记录标为“已人工核验”。
- 本次没有运行数据库导入。C/A 后续仍应按对应原件人工复核内容；机器校验结果不能替代人工确认。
