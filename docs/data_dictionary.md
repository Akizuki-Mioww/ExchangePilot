# ExchangePilot 数据字典（Data Dictionary）

## 1. 交换项目表（SQLite `projects` / Pydantic `ProjectRecord`）

完整覆盖规划书要求的全部核心字段（共 20 个业务核心字段 + 少量运行元字段）：

| 字段名 | 类型（Schema / SQLite） | 必填 | 说明与取值约定 |
| --- | --- | --- | --- |
| `project_id` | `str` / `TEXT PK` | 是 | 项目唯一编号，如 `DEMO-SYSU-2026F-01`、`SYSU-LN-2026F-01` |
| `university` | `str` / `TEXT` | 是 | 交换院校名称 |
| `country_region` | `str` / `TEXT` | 是 | 国家或地区，如 `新加坡`、`英国`、`德国（欧洲）` |
| `project_type` | `ProjectType` / `TEXT` | 是 | `校级` 或 `院级` |
| `academic_term` | `str` / `TEXT` | 是 | 交换年度及学期，如 `2026秋`（每批次独立保存） |
| `eligible_students` | `EligibleStudentsRule \| null` / `TEXT(JSON)` | 否 | 含 `all_colleges`、`colleges[]`、`majors[]`、`grades[]`、`raw_text` |
| `gpa_requirement` | `GpaRequirement \| null` / `TEXT(JSON)` | 否 | 含 `min_gpa`、`scale`（4.0/5.0/100.0）、`scale_label`、`raw_text` |
| `language_requirements` | `LanguageOption[] \| null` / `TEXT(JSON)` | 否 | 支持多语种 OR 替代；每项含 `test_type`、`min_total`、`min_level`（等级制如 `N1–N5`/`1级–6级`）、`min_subscores` |
| `application_deadline` | `str \| null` / `TEXT` | 否 | 校内/院内网申截止日期 `YYYY-MM-DD`；未知存 `null` |
| `language_deadline` | `str \| null` / `TEXT` | 否 | 语言成绩提交/补交截止日 `YYYY-MM-DD`；未知存 `null` |
| `required_documents` | `str[] \| null` / `TEXT(JSON)` | 否 | 申请材料清单 |
| `source_url` | `str \| null` / `TEXT` | 否 | 官方原始通知链接 |
| `application_status` | `ApplicationStatus` / `TEXT` | 是 | `开放` / `截止` / `尚未开放` / `状态待核实` |
| `allow_late_language` | `TriState` / `TEXT` | 是 | 是否允许补交语言成绩：`是` / `否` / `未知` |
| `exchange_period` | `ExchangePeriod \| null` / `TEXT(JSON)` | 否 | 含 `start_ym`（`YYYY-MM`）、`end_ym`（`YYYY-MM`）、`raw_text` |
| `is_historical_batch` | `TriState` / `TEXT` | 是 | 是否历史批次：`是` / `否` / `未知` |
| `conflict_note` | `str \| null` / `TEXT` | 否 | 冲突版本、正文与附件差异及待复核说明 |
| `evidence` | `dict[str, EvidenceItem[]]` / `TEXT(JSON)` | 是 | 字段级原文证据映射 |
| `verification_status` | `VerificationStatus` / `TEXT` | 是 | `已人工核验` / `演示样例（非最终核验库）` / `AI待复核` / `存在冲突待核实` |
| `verified_at` | `str \| null` / `TEXT` | 否 | 最近人工核验时间（ISO-8601） |
| `missing_reasons`（辅助） | `dict[str, str]` / `TEXT(JSON)` | 否 | 缺失字段的明确原因（如 `"原文未提及"`） |
| `is_demo_fixture`（辅助） | `bool` / `INTEGER` | 否 | 是否为预置演示样例 |
| `is_session_only`（辅助） | `bool`（仅内存） | 否 | 是否为会话内用户复核加入的临时项目 |

---

## 2. 字段级证据结构（`EvidenceItem`）

```json
{
  "evidence": {
    "gpa_requirement": [
      {
        "quote": "学习成绩优良，累计平均学分绩点（GPA）不低于 3.3/4.0。",
        "location": "正文第2段第1条",
        "source_url": "https://...",
        "notice_version": "2026秋通知 v1.0",
        "is_missing": false,
        "missing_reason": null,
        "conflict_flag": false
      }
    ],
    "language_requirements": [
      {
        "quote": null,
        "location": "全文未提及",
        "source_url": "https://...",
        "notice_version": "2025秋通知 v1.0",
        "is_missing": true,
        "missing_reason": "原文未提及具体语言考试类型与最低分要求",
        "conflict_flag": false
      }
    ]
  }
}
```

- 每个字段路径对应数组，允许保留多条或冲突证据（`conflict_flag: true`），严禁自动覆盖。
- 缺失字段必须 `quote: null` + `is_missing: true` + `missing_reason`，严禁虚构摘录。

---

## 3. 个人申请档案（`StudentProfile`，隐私最小化）

原则上 **不收集** 真实姓名、学号、NetID 密码或完整成绩单。

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `college` | `str` | 所属学院，如 `岭南学院` |
| `major` | `str` | 专业，如 `金融学` |
| `enrollment_year` | `int` | 入学年份，如 `2024` |
| `grade` | `str` | 当前年级：`大一` / `大二` / `大三` / `大四` |
| `gpa` | `float \| null` | 当前 GPA |
| `gpa_scale` | `float` | 评分分制（`4.0` / `5.0` / `100.0`），跨分制不直接比较 |
| `language_scores` | `LanguageScore[]` | 外语考试类型、总分、四项小分（`listening/reading/writing/speaking`）、有效期 `score_valid_until` |
| `expected_exam_date` | `str \| null` | 预计考试日期 `YYYY-MM-DD` |
| `expected_score_release_date` | `str \| null` | 预计出分日期 `YYYY-MM-DD` |
| `target_term` | `str` | 目标交换学期，如 `2026秋` |
| `preferred_regions` | `str[]` | 意向国家或地区偏好 |
