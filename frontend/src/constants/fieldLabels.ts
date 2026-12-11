/**
 * Complete Chinese field-path labels and deterministic structured-requirement
 * summaries shared by NoticeParserView and EvidenceCard (U01-03, U02-03).
 */

import type { EvidenceItem, LanguageOption, ProjectRecord } from "../types";

const SUBSCORE_CN: Record<string, string> = {
  listening: "听力",
  reading: "阅读",
  writing: "写作",
  speaking: "口语",
};

const EXAM_CN: Record<string, string> = {
  ielts: "雅思（IELTS）",
  toefl: "托福（TOEFL）",
  "cet-6": "大学英语六级（CET-6）",
  cet6: "大学英语六级（CET-6）",
  "tem-4": "英语专四（TEM-4）",
  tem4: "英语专四（TEM-4）",
  duolingo: "多邻国（DUOLINGO）",
  det: "多邻国（DUOLINGO）",
  jlpt: "日语能力考（JLPT）",
  topik: "韩语能力考（TOPIK）",
};

const FIELD_PATH_LABELS: Record<string, string> = {
  project_id: "项目编号",
  university: "合作院校",
  project_name: "项目名称",
  country_region: "国家/地区",
  project_type: "项目层级",
  academic_term: "交换学期",
  eligible_students: "适用对象（学院/专业/年级）",
  "eligible_students.all_colleges": "适用对象 · 是否全校开放",
  "eligible_students.colleges": "适用对象 · 适用学院",
  "eligible_students.majors": "适用对象 · 适用专业",
  "eligible_students.grades": "适用对象 · 适用年级",
  "eligible_students.raw_text": "适用对象 · 原文说明",
  gpa_requirement: "GPA 要求与分制",
  "gpa_requirement.min_gpa": "最低 GPA 要求",
  "gpa_requirement.scale": "GPA 分制",
  "gpa_requirement.scale_label": "GPA 分制说明",
  "gpa_requirement.raw_text": "GPA 要求 · 原文说明",
  language_requirements: "外语成绩要求",
  "language_requirements.ielts": "雅思（IELTS）要求",
  "language_requirements.ielts.listening": "雅思听力单项要求",
  "language_requirements.ielts.reading": "雅思阅读单项要求",
  "language_requirements.ielts.writing": "雅思写作单项要求",
  "language_requirements.ielts.speaking": "雅思口语单项要求",
  "language_requirements.toefl": "托福（TOEFL）要求",
  "language_requirements.toefl.listening": "托福听力单项要求",
  "language_requirements.toefl.reading": "托福阅读单项要求",
  "language_requirements.toefl.writing": "托福写作单项要求",
  "language_requirements.toefl.speaking": "托福口语单项要求",
  "language_requirements.cet-6": "大学英语六级（CET-6）要求",
  "language_requirements.cet6": "大学英语六级（CET-6）要求",
  "language_requirements.tem-4": "英语专四（TEM-4）要求",
  "language_requirements.tem4": "英语专四（TEM-4）要求",
  "language_requirements.duolingo": "多邻国（DUOLINGO）要求",
  "language_requirements.jlpt": "日语能力考（JLPT）要求",
  "language_requirements.topik": "韩语能力考（TOPIK）要求",
  application_deadline: "网申截止日期",
  language_deadline: "语言成绩截止日期",
  allow_late_language: "是否允许补交语言成绩",
  exchange_period: "交换起止年月",
  "exchange_period.start_ym": "交换开始年月",
  "exchange_period.end_ym": "交换结束年月",
  "exchange_period.raw_text": "交换周期 · 原文说明",
  is_historical_batch: "历史批次判定",
  required_documents: "申请材料要求",
  application_status: "申请开放状态",
  conflict_note: "冲突与待复核说明",
  source_url: "官方通知来源链接",
  verification_status: "人工核验状态",
};

const SEGMENT_CN: Record<string, string> = {
  eligible_students: "适用对象",
  all_colleges: "是否全校开放",
  colleges: "适用学院",
  majors: "适用专业",
  grades: "适用年级",
  gpa_requirement: "GPA 要求",
  min_gpa: "最低 GPA",
  scale: "分制",
  scale_label: "分制说明",
  language_requirements: "外语成绩要求",
  test_type: "考试类型",
  min_total: "总分最低",
  min_level: "最低等级",
  min_subscores: "单项小分",
  application_deadline: "网申截止日期",
  language_deadline: "语言截止日期",
  allow_late_language: "允许补交语言",
  exchange_period: "交换周期",
  start_ym: "开始年月",
  end_ym: "结束年月",
  required_documents: "申请材料",
  application_status: "申请状态",
  is_historical_batch: "历史批次",
  conflict_note: "冲突说明",
  raw_text: "原文说明",
  listening: "听力",
  reading: "阅读",
  writing: "写作",
  speaking: "口语",
};

/**
 * Convert any schema / evidence dot-path into a clear Chinese label so ordinary
 * users never see raw English field paths like `language_requirements.ielts`.
 */
export function fieldPathLabel(fieldPath: string): string {
  const cleaned = (fieldPath || "").trim();
  if (!cleaned) return "其他字段";

  const lower = cleaned.toLowerCase();
  if (FIELD_PATH_LABELS[lower]) return FIELD_PATH_LABELS[lower];
  if (FIELD_PATH_LABELS[cleaned]) return FIELD_PATH_LABELS[cleaned];

  // Handle indexed language_requirements[0].min_total or language_requirements.0.writing
  const langIdxMatch = /^language_requirements(?:\[(\d+)\]|\.(\d+))(?:\.(.+))?$/i.exec(cleaned);
  if (langIdxMatch) {
    const idx = Number(langIdxMatch[1] ?? langIdxMatch[2]) + 1;
    const rest = langIdxMatch[3];
    if (!rest) return `外语成绩要求（第 ${idx} 项）`;
    const restCn = rest
      .split(".")
      .map((seg) => SEGMENT_CN[seg.toLowerCase()] ?? SUBSCORE_CN[seg.toLowerCase()] ?? seg)
      .join(" · ");
    return `外语成绩要求（第 ${idx} 项 · ${restCn}）`;
  }

  // Handle language_requirements.<exam>[.<subscore>]
  const langMatch = /^language_requirements\.([a-z0-9_-]+)(?:\.([a-z_]+))?$/i.exec(cleaned);
  if (langMatch) {
    const examKey = langMatch[1].toLowerCase();
    const examLabel = EXAM_CN[examKey] ?? `${langMatch[1].toUpperCase()} 外语`;
    const subKey = langMatch[2]?.toLowerCase();
    if (subKey) {
      const subLabel = SUBSCORE_CN[subKey] ?? SEGMENT_CN[subKey] ?? subKey;
      return `${examLabel} · ${subLabel}`;
    }
    return `${examLabel}要求`;
  }

  // Generic dot-path fallback translated segment-by-segment
  const parts = cleaned.replace(/\[\d+\]/g, "").split(".").filter(Boolean);
  if (parts.length > 0) {
    const translated = parts.map((seg) => {
      const k = seg.toLowerCase();
      return SEGMENT_CN[k] ?? EXAM_CN[k] ?? SUBSCORE_CN[k] ?? seg;
    });
    if (translated.some((t, idx) => t !== parts[idx])) {
      return translated.join(" · ");
    }
  }

  return cleaned;
}

export type StructuredSummaryKind = "explicit" | "qualitative" | "missing";

export interface StructuredFieldSummary {
  headline: string;
  subline?: string;
  kind: StructuredSummaryKind;
  /** Backward-compatible flag: true only when kind === "missing". */
  isMissing?: boolean;
}

function collectNonMissingQuotes(
  evidenceMap: Record<string, EvidenceItem[]> | undefined | null,
  prefix: string
): string[] {
  if (!evidenceMap) return [];
  const lowerPrefix = prefix.toLowerCase();
  const quotes: string[] = [];
  const seen = new Set<string>();
  for (const [key, items] of Object.entries(evidenceMap)) {
    const lk = key.toLowerCase();
    if (lk !== lowerPrefix && !lk.startsWith(`${lowerPrefix}.`)) continue;
    for (const item of items) {
      const q = (item.quote || "").trim();
      if (!item.is_missing && q && !seen.has(q)) {
        seen.add(q);
        quotes.push(q);
      }
    }
  }
  return quotes;
}

/**
 * Return qualitative notice text when GPA or language requirement has no numeric
 * threshold/options but DOES carry qualitative wording in structured raw_text or evidence.
 */
export function getQualitativeNoticeText(
  project: ProjectRecord | undefined | null,
  evidenceMap: Record<string, EvidenceItem[]> | undefined | null,
  dimension: "gpa_requirement" | "language_requirements"
): string | null {
  const effectiveEvidence = evidenceMap ?? project?.evidence;
  if (dimension === "gpa_requirement") {
    if (project?.gpa_requirement?.min_gpa != null) return null;
    const raw = (project?.gpa_requirement?.raw_text || "").trim();
    if (raw) return raw;
    const quotes = collectNonMissingQuotes(effectiveEvidence, "gpa_requirement");
    return quotes.length > 0 ? quotes.join("；") : null;
  }

  const reqs = project?.language_requirements ?? [];
  const hasExplicitLang = reqs.some(
    (opt) =>
      opt.min_total != null ||
      Boolean(opt.min_level) ||
      Object.values(opt.min_subscores ?? {}).some((v) => v != null && Number.isFinite(v))
  );
  if (hasExplicitLang) return null;
  const reqRaw = reqs
    .map((o) => (o.raw_text || "").trim())
    .filter(Boolean)
    .join("；");
  if (reqRaw) return reqRaw;
  const quotes = collectNonMissingQuotes(effectiveEvidence, "language_requirements");
  return quotes.length > 0 ? quotes.join("；") : null;
}

function normalizeExamKey(raw: string): string {
  const k = (raw || "").trim().toLowerCase().replace(/[\s_-]/g, "");
  if (k.includes("ielts") || k.includes("雅思")) return "ielts";
  if (k.includes("toefl") || k.includes("托福")) return "toefl";
  if (k === "cet6" || k.includes("六级")) return "cet6";
  if (k === "tem4" || k.includes("专四")) return "tem4";
  if (k.includes("duolingo") || k === "det" || k.includes("多邻国")) return "duolingo";
  if (k.includes("jlpt") || k.includes("日语")) return "jlpt";
  if (k.includes("topik") || k.includes("韩语")) return "topik";
  return k;
}

export function formatLanguageOptionSummary(opt: LanguageOption): string {
  const examName = EXAM_CN[normalizeExamKey(opt.test_type)] ?? opt.test_type;
  const parts: string[] = [];
  if (opt.min_level) {
    parts.push(`${opt.min_level} 及以上`);
  }
  if (opt.min_total != null) {
    parts.push(`总分 ≥ ${opt.min_total}`);
  }
  const subEntries = Object.entries(opt.min_subscores ?? {}).filter(
    ([, val]) => val != null && Number.isFinite(val)
  );
  if (subEntries.length > 0) {
    const allFour =
      subEntries.length === 4 &&
      ["listening", "reading", "writing", "speaking"].every((k) => k in (opt.min_subscores ?? {}));
    const uniqueVals = new Set(subEntries.map(([, v]) => v));
    if (allFour && uniqueVals.size === 1) {
      parts.push(`各单项 ≥ ${subEntries[0][1]}`);
    } else {
      const subText = subEntries
        .map(([k, v]) => `${SUBSCORE_CN[k] ?? k} ≥ ${v}`)
        .join("、");
      parts.push(subText);
    }
  }
  if (parts.length === 0) {
    return opt.raw_text ? `${examName}：${opt.raw_text}` : `${examName}（分数线未注明）`;
  }
  return `${examName}：${parts.join("，")}`;
}

/**
 * Derive a deterministic three-state summary (explicit / qualitative / missing)
 * for a given evidence field path so users immediately distinguish:
 * - explicit numeric/structured thresholds
 * - qualitative criteria without a hard numeric cutoff (self-check guidance)
 * - genuinely unmentioned fields
 */
export function getStructuredFieldSummary(
  project: ProjectRecord | undefined | null,
  fieldPath: string,
  evidenceMap?: Record<string, EvidenceItem[]> | null
): StructuredFieldSummary | null {
  const effectiveEvidence = evidenceMap ?? project?.evidence;
  if (!project && !effectiveEvidence) return null;
  const lower = (fieldPath || "").trim().toLowerCase();

  // 1. GPA requirement (explicit -> qualitative -> missing)
  if (lower === "gpa_requirement" || lower.startsWith("gpa_requirement.")) {
    const gpa = project?.gpa_requirement;
    if (gpa && gpa.min_gpa != null) {
      const scaleStr = gpa.scale != null ? ` / ${gpa.scale} 分制` : "（分制未注明）";
      return {
        kind: "explicit",
        headline: `最低 GPA：${gpa.min_gpa}${scaleStr}`,
        subline: gpa.scale_label && gpa.scale == null ? `分制标注：${gpa.scale_label}` : undefined,
        isMissing: false,
      };
    }

    const qualitativeGpa = getQualitativeNoticeText(project, effectiveEvidence, "gpa_requirement");
    if (qualitativeGpa) {
      return {
        kind: "qualitative",
        headline: "无硬性 GPA 数值线 · 按定性条件自查（择优评审）",
        subline: `自查要点：${qualitativeGpa}`,
        isMissing: false,
      };
    }

    return {
      kind: "missing",
      headline: "原文未提及 GPA 要求",
      subline:
        project?.missing_reasons?.gpa_requirement ||
        "建议联系学院外事秘书或查阅合作院校最新官方简章确认。",
      isMissing: true,
    };
  }

  // 2. Eligible students
  if (lower === "eligible_students" || lower.startsWith("eligible_students.")) {
    const rule = project?.eligible_students;
    if (!rule) {
      const quotes = collectNonMissingQuotes(effectiveEvidence, "eligible_students");
      if (quotes.length > 0) {
        return {
          kind: "qualitative",
          headline: "适用对象需结合原文条件自查",
          subline: `自查要点：${quotes.join("；")}`,
          isMissing: false,
        };
      }
      return {
        kind: "missing",
        headline: "原文未明确说明适用学院、专业或年级",
        subline: "建议向学院外事秘书确认本院/本年级是否可申报。",
        isMissing: true,
      };
    }
    const parts: string[] = [];
    if (rule.all_colleges) {
      parts.push("全校各学院开放");
    } else if (rule.colleges.length > 0) {
      parts.push(`限定学院：${rule.colleges.join("、")}`);
    } else {
      parts.push("学院范围未限定");
    }
    if (rule.majors.length > 0) {
      parts.push(`专业：${rule.majors.join("、")}`);
    }
    if (rule.grades.length > 0) {
      parts.push(`年级/届别：${rule.grades.join("、")}`);
    }
    return {
      kind: "explicit",
      headline: parts.join(" · "),
      isMissing: false,
    };
  }

  // 3. Language requirements (explicit -> qualitative -> missing)
  if (lower === "language_requirements" || lower.startsWith("language_requirements.")) {
    const reqs = project?.language_requirements ?? [];
    const explicitReqs = reqs.filter(
      (opt) =>
        opt.min_total != null ||
        Boolean(opt.min_level) ||
        Object.values(opt.min_subscores ?? {}).some((v) => v != null && Number.isFinite(v))
    );

    if (explicitReqs.length === 0) {
      const qualitativeLang = getQualitativeNoticeText(
        project,
        effectiveEvidence,
        "language_requirements"
      );
      if (qualitativeLang) {
        return {
          kind: "qualitative",
          headline: "无明确考试分数线 · 按定性能力自查",
          subline: `自查要点：${qualitativeLang}`,
          isMissing: false,
        };
      }
      return {
        kind: "missing",
        headline: "原文未提及外语成绩门槛",
        subline:
          project?.missing_reasons?.language_requirements ||
          "建议联系学院外事秘书或查阅合作院校最新官方简章确认。",
        isMissing: true,
      };
    }

    const subMatch = /^language_requirements\.([a-z0-9_-]+)(?:\.([a-z_]+))?$/i.exec(lower);
    if (subMatch) {
      const targetExamKey = normalizeExamKey(subMatch[1]);
      const targetSubKey = subMatch[2];
      const matched = explicitReqs.filter(
        (opt) => normalizeExamKey(opt.test_type) === targetExamKey
      );
      const chosen = matched.length > 0 ? matched : explicitReqs;

      if (targetSubKey && matched.length > 0) {
        const val = matched[0].min_subscores?.[targetSubKey];
        const subCn = SUBSCORE_CN[targetSubKey] ?? targetSubKey;
        const examCn = EXAM_CN[targetExamKey] ?? matched[0].test_type;
        if (val != null) {
          return {
            kind: "explicit",
            headline: `${examCn} ${subCn}单项 ≥ ${val}`,
            subline:
              matched[0].min_total != null ? `对应总分要求：≥ ${matched[0].min_total}` : undefined,
            isMissing: false,
          };
        }
      }

      return {
        kind: "explicit",
        headline: chosen.map(formatLanguageOptionSummary).join(" ｜ 或 "),
        subline:
          matched.length > 0 && explicitReqs.length > matched.length
            ? `同项目另接受：${explicitReqs
                .filter((opt) => normalizeExamKey(opt.test_type) !== targetExamKey)
                .map(formatLanguageOptionSummary)
                .join(" ｜ ")}`
            : undefined,
        isMissing: false,
      };
    }

    return {
      kind: "explicit",
      headline: explicitReqs.map(formatLanguageOptionSummary).join(" ｜ 或 "),
      isMissing: false,
    };
  }

  if (!project) return null;

  // 4. Deadlines
  if (lower === "application_deadline") {
    if (!project.application_deadline) {
      return {
        kind: "missing",
        headline: `网申截止：原文未提及（当前状态：${project.application_status}）`,
        isMissing: true,
      };
    }
    return {
      kind: "explicit",
      headline: `网申截止：${project.application_deadline}`,
      subline: `申请状态：${project.application_status}`,
      isMissing: false,
    };
  }

  if (lower === "language_deadline") {
    if (!project.language_deadline) {
      return {
        kind: "missing",
        headline: "语言截止：原文未单独提及",
        subline: `是否允许补交语言：${project.allow_late_language}`,
        isMissing: true,
      };
    }
    return {
      kind: "explicit",
      headline: `语言成绩截止：${project.language_deadline}`,
      subline: `是否允许补交语言：${project.allow_late_language}`,
      isMissing: false,
    };
  }

  // 5. Late language policy
  if (lower === "allow_late_language") {
    const val = project.allow_late_language;
    return {
      kind: val === "未知" ? "missing" : "explicit",
      headline: `是否允许补交语言成绩：${val}`,
      subline:
        val === "是" && project.language_deadline
          ? `补交截止：${project.language_deadline}`
          : val === "未知"
            ? "通知未写明是否允许补交，建议向教务部/学院确认"
            : undefined,
      isMissing: val === "未知",
    };
  }

  // 6. Exchange period
  if (lower === "exchange_period" || lower.startsWith("exchange_period.")) {
    const ep = project.exchange_period;
    if (!ep || (!ep.start_ym && !ep.end_ym)) {
      const rawPeriod = (ep?.raw_text || "").trim();
      if (rawPeriod) {
        return {
          kind: "qualitative",
          headline: `交换周期：${rawPeriod}（未注明具体起止月份）`,
          subline: `对应学期批次：${project.academic_term}，具体月份请以接收校行前通知为准`,
          isMissing: false,
        };
      }
      return {
        kind: "missing",
        headline: `交换周期：原文未提及起止年月（批次：${project.academic_term}）`,
        isMissing: true,
      };
    }
    return {
      kind: "explicit",
      headline: `交换周期：${ep.start_ym ?? "未知"} 至 ${ep.end_ym ?? "未知"}`,
      subline: `对应学期批次：${project.academic_term}`,
      isMissing: false,
    };
  }

  // 7. Required documents
  if (lower === "required_documents") {
    const docs = project.required_documents ?? [];
    if (docs.length === 0) {
      return {
        kind: "missing",
        headline: "申请材料清单：原文未具体列明",
        isMissing: true,
      };
    }
    return {
      kind: "explicit",
      headline: `需提交 ${docs.length} 项材料：${docs.join("、")}`,
      isMissing: false,
    };
  }

  // 8. Historical batch & application status
  if (lower === "is_historical_batch") {
    return {
      kind: project.is_historical_batch === "未知" ? "missing" : "explicit",
      headline:
        project.is_historical_batch === "是"
          ? `历史批次（${project.academic_term}，仅作参考）`
          : project.is_historical_batch === "否"
            ? `当期批次（${project.academic_term}）`
            : `批次归属未知（${project.academic_term}，待人工核实）`,
      isMissing: project.is_historical_batch === "未知",
    };
  }

  if (lower === "application_status") {
    return {
      kind: "explicit",
      headline: `申请开放状态：${project.application_status}`,
      isMissing: false,
    };
  }

  if (lower === "conflict_note" && project.conflict_note) {
    return {
      kind: "qualitative",
      headline: project.conflict_note,
      isMissing: false,
    };
  }

  return null;
}
