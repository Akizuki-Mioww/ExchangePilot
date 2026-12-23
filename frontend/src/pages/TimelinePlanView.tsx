import { useMemo, useState } from "react";
import {
  AlertTriangle,
  BellRing,
  Building2,
  CalendarClock,
  CalendarPlus,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  ClipboardCheck,
  Copy,
  Download,
  Eye,
  EyeOff,
  HelpCircle,
  Loader2,
  Lock,
  Printer,
  RefreshCw,
  RotateCcw,
  Search,
  Send,
  ShieldCheck,
  Sparkles,
  X,
} from "lucide-react";
import { RiskBadge } from "../components/StatusBadge";
import { langLabel } from "../constants/languages";
import { notifyFeishu } from "../services/api";
import type {
  CheckTimelineResponse,
  EligibilityStatus,
  GeneratePlanResponse,
  LanguageScore,
  PlanItem,
  ProjectEligibilityResult,
  RiskLevel,
  StudentProfile,
  TimelineConflict,
} from "../types";
import {
  countExportableTimelineEvents,
  downloadTimelineIcs,
} from "../utils/icsExport";

interface TimelinePlanViewProps {
  timeline: CheckTimelineResponse | null;
  plan: GeneratePlanResponse | null;
  profile?: StudentProfile | null;
  summaryCounts?: Record<EligibilityStatus, number> | null;
  eligibilityResults?: ProjectEligibilityResult[];
  planLoading: boolean;
  whatIfEnabled: boolean;
  onRefreshPlan: () => Promise<void>;
}

const SUBSCORE_LABELS: Record<string, string> = {
  listening: "听力",
  reading: "阅读",
  writing: "写作",
  speaking: "口语",
};

const SUMMARY_PRINT_META: Array<{
  key: EligibilityStatus;
  label: string;
  classes: string;
}> = [
  { key: "ELIGIBLE", label: "满足已知条件", classes: "border-emerald-200 bg-emerald-50 text-emerald-900" },
  { key: "NOT_ELIGIBLE", label: "暂不满足", classes: "border-rose-200 bg-rose-50 text-rose-900" },
  { key: "NEEDS_VERIFICATION", label: "待核实", classes: "border-amber-200 bg-amber-50 text-amber-900" },
  { key: "NOT_APPLICABLE", label: "不适用", classes: "border-slate-200 bg-slate-100 text-slate-800" },
];

const RISK_PRIORITY: Record<RiskLevel, number> = {
  HIGH: 0,
  MEDIUM: 1,
  UNKNOWN: 2,
  LOW: 3,
};

type ConflictCategoryKey =
  | "DEADLINE_LATE"
  | "SCORE_VALIDITY"
  | "OVERLAP_MULTI"
  | "MISSING_OTHER";

interface ConflictGroupMeta {
  key: ConflictCategoryKey;
  title: string;
  subtitle: string;
}

const CONFLICT_GROUPS: ConflictGroupMeta[] = [
  {
    key: "DEADLINE_LATE",
    title: "出分晚于截止 / 补交风险",
    subtitle: "预计出分日与网申截止、语言补交截止及补交政策之间的冲突",
  },
  {
    key: "SCORE_VALIDITY",
    title: "成绩有效期 / 过期风险",
    subtitle: "现有外语成绩在截止日或派出前过期、临近到期或有效期未填写",
  },
  {
    key: "OVERLAP_MULTI",
    title: "学期重叠 / 多志愿时间冲突",
    subtitle: "同批次合作院校交换时段重叠、多志愿截止日过近或时序冲突",
  },
  {
    key: "MISSING_OTHER",
    title: "日期缺失 / 其他待核实预警",
    subtitle: "通知缺少关键截止或起止日期、历史批次或需人工核对的排期提示",
  },
];

function classifyConflictCategory(c: TimelineConflict): ConflictCategoryKey {
  if (
    c.conflict_type === "SCORE_AFTER_DEADLINE" ||
    c.conflict_type === "LATE_LANGUAGE_UNKNOWN"
  ) {
    return "DEADLINE_LATE";
  }
  if (
    c.conflict_type === "SCORE_EXPIRED" ||
    (c.conflict_type === "TIGHT_DEADLINE" && c.conflict_id.includes("expir")) ||
    (c.conflict_type === "MISSING_DATE" && c.conflict_id.startsWith("missing-score-expiry"))
  ) {
    return "SCORE_VALIDITY";
  }
  if (
    c.conflict_type === "TERM_OVERLAP" ||
    (c.conflict_type === "TIGHT_DEADLINE" && c.project_ids.length >= 2)
  ) {
    return "OVERLAP_MULTI";
  }
  if (c.conflict_type === "TIGHT_DEADLINE" && c.conflict_id.startsWith("deadline-order-")) {
    return "DEADLINE_LATE";
  }
  return "MISSING_OTHER";
}

function highestRiskLevel(items: TimelineConflict[]): RiskLevel {
  let best: RiskLevel = "LOW";
  for (const item of items) {
    if (RISK_PRIORITY[item.severity] < RISK_PRIORITY[best]) {
      best = item.severity;
    }
  }
  return best;
}

function formatStudentLanguageScore(lang: LanguageScore): string {
  const parts: string[] = [];
  if (lang.level) parts.push(`等级 ${lang.level}`);
  if (lang.total_score != null) parts.push(`总分 ${lang.total_score}`);
  const subs = Object.entries(lang.subscores ?? {}).filter(
    ([, val]) => val != null
  );
  if (subs.length > 0) {
    parts.push(
      subs
        .map(([k, v]) => `${SUBSCORE_LABELS[k] ?? k} ${v}`)
        .join(" / ")
    );
  }
  const core = parts.length > 0 ? parts.join("，") : "成绩未填";
  const validNote = lang.score_valid_until ? `（有效至 ${lang.score_valid_until}）` : "";
  return `${langLabel(lang.test_type)}：${core}${validNote}`;
}

const EVENT_TYPE_LABELS: Record<string, string> = {
  APPLICATION_DEADLINE: "网申截止",
  LANGUAGE_DEADLINE: "语言补交截止",
  EXPECTED_EXAM: "预计考试",
  EXPECTED_SCORE_RELEASE: "预计出分",
  SCORE_EXPIRY: "成绩到期",
  EXCHANGE_START: "交换开始",
  EXCHANGE_END: "交换结束",
};

const CONFLICT_TYPE_LABELS: Record<string, string> = {
  SCORE_AFTER_DEADLINE: "出分晚于截止",
  LATE_LANGUAGE_UNKNOWN: "补交政策未知",
  SCORE_EXPIRED: "成绩过期风险",
  TERM_OVERLAP: "学期重叠预警",
  MISSING_DATE: "日期缺失待核实",
  TIGHT_DEADLINE: "时间余量过紧",
};

interface CountdownBadgeInfo {
  label: string;
  classes: string;
}

function getDeadlineCountdown(dateStr: string | null | undefined): CountdownBadgeInfo | null {
  if (!dateStr) return null;
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(dateStr.trim());
  if (!match) return null;
  const target = new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3]));
  if (Number.isNaN(target.getTime())) return null;
  const now = new Date();
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const diffDays = Math.round((target.getTime() - today.getTime()) / 86_400_000);
  if (diffDays < 0) {
    return {
      label: "已截止",
      classes: "bg-slate-100 text-slate-500 ring-1 ring-slate-200/80",
    };
  }
  if (diffDays === 0) {
    return {
      label: "今日截止",
      classes: "bg-rose-600 text-white font-bold",
    };
  }
  if (diffDays <= 7) {
    return {
      label: `剩 ${diffDays} 天`,
      classes: "bg-rose-100 text-rose-800 ring-1 ring-rose-200 font-semibold",
    };
  }
  if (diffDays <= 30) {
    return {
      label: `剩 ${diffDays} 天`,
      classes: "bg-amber-100 text-amber-800 ring-1 ring-amber-200 font-semibold",
    };
  }
  return {
    label: `剩 ${diffDays} 天`,
    classes: "bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200/80 font-medium",
  };
}

function buildMarkdownReport(
  timeline: CheckTimelineResponse | null,
  plan: GeneratePlanResponse | null,
  whatIfEnabled: boolean,
  profile?: StudentProfile | null,
  summaryCounts?: Record<EligibilityStatus, number> | null,
  scopeNote?: string | null
): string {
  const lines: string[] = [];
  lines.push("# ExchangePilot 排期与规划报告");
  lines.push("");
  lines.push(`> 生成时间：${new Date().toLocaleString("zh-CN")}`);
  if (plan) lines.push(`> 规划模式：${plan.mode_label}`);
  if (whatIfEnabled) lines.push("> 说明：本报告基于 What-if 模拟档案计算。");
  if (scopeNote) lines.push(`> 筛选范围：${scopeNote}`);
  lines.push("");

  if (profile) {
    lines.push("## 零、个人脱敏档案与四态核验摘要");
    lines.push(
      `- 学院 / 专业 / 年级：${profile.college} · ${profile.major} · ${profile.enrollment_year} 级（${profile.grade}）`
    );
    lines.push(
      `- GPA：${profile.gpa != null ? `${profile.gpa} / ${profile.gpa_scale}` : "未填写"} · 目标学期：${profile.target_term}`
    );
    if (profile.language_scores.length > 0) {
      lines.push(
        `- 外语成绩：${profile.language_scores.map(formatStudentLanguageScore).join("；")}`
      );
    }
    if (profile.expected_exam_date || profile.expected_score_release_date) {
      lines.push(
        `- 预计考试 / 出分日：${profile.expected_exam_date ?? "未填"} / ${
          profile.expected_score_release_date ?? "未填"
        }`
      );
    }
    if (summaryCounts) {
      lines.push(
        `- 四态统计：满足已知条件 ${summaryCounts.ELIGIBLE ?? 0} · 暂不满足 ${
          summaryCounts.NOT_ELIGIBLE ?? 0
        } · 待核实 ${summaryCounts.NEEDS_VERIFICATION ?? 0} · 不适用 ${
          summaryCounts.NOT_APPLICABLE ?? 0
        }`
      );
    }
    lines.push("");
  }

  lines.push("## 一、出分冲突与学期重叠预警（按风险类别分组）");
  if (timeline && timeline.conflicts.length > 0) {
    for (const group of CONFLICT_GROUPS) {
      const items = timeline.conflicts.filter(
        (c) => classifyConflictCategory(c) === group.key
      );
      if (items.length === 0) continue;
      lines.push("");
      lines.push(`### ${group.title}（${items.length} 条）`);
      for (const c of items) {
        lines.push(
          `- **[${c.severity}] ${c.title}**（${CONFLICT_TYPE_LABELS[c.conflict_type] || c.conflict_type}）`
        );
        lines.push(`  - ${c.detail}`);
        if (c.needs_verification) lines.push("  - 该项需人工进一步核实。");
      }
    }
  } else {
    lines.push("当前筛选范围内暂未检测到出分晚于截止或同批学期重叠冲突。");
  }
  lines.push("");

  lines.push("## 二、各项目关键时间与补交政策一览");
  lines.push("");
  lines.push("| 项目 | 网申截止 | 语言截止 | 允许补交 | 交换起止 | 风险 |");
  lines.push("| --- | --- | --- | --- | --- | --- |");
  for (const pt of timeline?.project_timelines ?? []) {
    const period =
      pt.exchange_period?.start_ym && pt.exchange_period?.end_ym
        ? `${pt.exchange_period.start_ym} ~ ${pt.exchange_period.end_ym}`
        : "未知";
    lines.push(
      `| ${pt.university}（${pt.academic_term}） | ${pt.application_deadline ?? "未知"} | ${
        pt.language_deadline ?? "未知"
      } | ${pt.allow_late_language} | ${period} | ${pt.risk_level} |`
    );
  }
  lines.push("");

  lines.push("## 三、合并排期时间线（按日期排序）");
  lines.push("");
  for (const ev of timeline?.events ?? []) {
    lines.push(
      `- **${ev.date}** [${EVENT_TYPE_LABELS[ev.event_type] || ev.event_type}] ${ev.title}${
        ev.note ? ` — ${ev.note}` : ""
      }`
    );
  }
  lines.push("");

  if (plan?.overview) {
    lines.push("## 四、总体规划摘要");
    lines.push("");
    lines.push(plan.overview);
    lines.push("");
  }

  lines.push("## 五、三栏申请行动清单");
  const columns: Array<{ title: string; items: PlanItem[] }> = [
    { title: "原文事实", items: plan?.source_facts ?? [] },
    { title: "AI 推断", items: plan?.ai_inferences ?? [] },
    { title: "待核实项", items: plan?.items_to_verify ?? [] },
  ];
  for (const col of columns) {
    lines.push("");
    lines.push(`### ${col.title}`);
    if (col.items.length === 0) {
      lines.push("当前筛选范围内无此类条目。");
      continue;
    }
    for (const item of col.items) {
      const due = item.suggested_due_date ? `（关键日期：${item.suggested_due_date}）` : "";
      lines.push(`- [ ] [${item.priority}] ${item.title}${due}`);
      lines.push(`  - ${item.detail}`);
      if (item.evidence_refs.length > 0) {
        lines.push(`  - 证据引用：${item.evidence_refs.join("、")}`);
      }
    }
  }
  lines.push("");
  lines.push("---");
  lines.push(
    plan?.disclaimer ??
      "系统只提供资格核验与决策辅助，不代表学校官方审核结果，不预测最终录取概率。"
  );
  return lines.join("\n");
}

const PRIORITY_LABELS: Record<string, string> = {
  HIGH: "高优先",
  MEDIUM: "中优先",
  LOW: "低优先",
};

function PlanColumn({
  title,
  subtitle,
  items,
  headerClass,
  icon,
}: {
  title: string;
  subtitle: string;
  items: PlanItem[];
  headerClass: string;
  icon: React.ReactNode;
}) {
  return (
    <div className="surface-card print-plan-column flex flex-col overflow-hidden rounded-2xl">
      <div className={`border-b px-4 py-3 ${headerClass}`}>
        <div className="flex items-center justify-between">
          <h3 className="flex items-center gap-1.5 text-sm font-bold">{icon}{title}</h3>
          <span className="rounded-full bg-white/80 px-2 py-0.5 text-xs font-semibold">
            {items.length} 条
          </span>
        </div>
        <p className="mt-0.5 text-[11px] opacity-85">{subtitle}</p>
      </div>

      <div className="flex-1 space-y-2.5 p-3.5 text-xs">
        {items.length === 0 ? (
          <p className="py-4 text-center text-slate-400">当前筛选范围内无此类条目。</p>
        ) : (
          items.map((item) => (
            <div
              key={item.item_id}
              className="print-avoid-break rounded-lg border border-slate-200 bg-slate-50/50 p-3 break-words"
            >
              <div className="flex items-start justify-between gap-2">
                <div className="font-semibold text-slate-900">{item.title}</div>
                <span
                  className={`shrink-0 rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                    item.priority === "HIGH"
                      ? "bg-rose-100 text-rose-800"
                      : item.priority === "MEDIUM"
                        ? "bg-amber-100 text-amber-800"
                        : "bg-slate-200 text-slate-700"
                  }`}
                >
                  {PRIORITY_LABELS[item.priority] ?? item.priority}
                </span>
              </div>
              <p className="mt-1.5 leading-relaxed text-slate-600">{item.detail}</p>
              <div className="mt-2 flex flex-wrap items-center justify-between gap-1 text-[11px] text-slate-500">
                <span className="rounded border border-slate-200 bg-white px-1.5 py-0.5">
                  {item.source_tag}
                </span>
                {item.suggested_due_date && (
                  <span>关键日期：{item.suggested_due_date}</span>
                )}
              </div>
            </div>
          ))
        )}
      </div>
    </div>
  );
}

export function TimelinePlanView({
  timeline,
  plan,
  profile,
  summaryCounts,
  eligibilityResults = [],
  planLoading,
  whatIfEnabled,
  onRefreshPlan,
}: TimelinePlanViewProps) {
  // U01-05: hide NOT_APPLICABLE projects by default across alerts, tables, timeline, and 3-column plan
  const [showNotApplicable, setShowNotApplicable] = useState(false);
  // U02-05: multi-select & search school filter linked across all sections + exports
  const [selectedUniversities, setSelectedUniversities] = useState<string[]>([]);
  const [schoolSearch, setSchoolSearch] = useState("");
  // U02-04: manual expand/collapse overrides per risk category group
  const [groupOpenOverrides, setGroupOpenOverrides] = useState<
    Partial<Record<ConflictCategoryKey, boolean>>
  >({});

  const [copied, setCopied] = useState(false);
  const [icsFeedback, setIcsFeedback] = useState<string | null>(null);
  const [feishuOpen, setFeishuOpen] = useState(false);
  const [feishuWebhook, setFeishuWebhook] = useState("");
  const [feishuOnlyHighRisk, setFeishuOnlyHighRisk] = useState(true);
  const [feishuSending, setFeishuSending] = useState(false);
  const [feishuStatus, setFeishuStatus] = useState<{
    ok: boolean;
    message: string;
  } | null>(null);

  const notApplicableProjectIds = useMemo(() => {
    const set = new Set<string>();
    for (const res of eligibilityResults) {
      if (res.overall_status === "NOT_APPLICABLE") {
        set.add(res.project_id);
      }
    }
    return set;
  }, [eligibilityResults]);

  const allTimelines = timeline?.project_timelines ?? [];
  const allUniversityNames = useMemo(
    () => Array.from(new Set(allTimelines.map((pt) => pt.university))),
    [allTimelines]
  );

  const hiddenNotApplicableCount = useMemo(
    () => allTimelines.filter((pt) => notApplicableProjectIds.has(pt.project_id)).length,
    [allTimelines, notApplicableProjectIds]
  );

  // Step 1: apply NOT_APPLICABLE filter
  const applicableTimelines = useMemo(
    () =>
      showNotApplicable
        ? allTimelines
        : allTimelines.filter((pt) => !notApplicableProjectIds.has(pt.project_id)),
    [allTimelines, showNotApplicable, notApplicableProjectIds]
  );

  // Build available school options from currently applicable timelines
  const availableSchools = useMemo(() => {
    const map = new Map<
      string,
      { university: string; batchCount: number; hasHighRisk: boolean; allNotApplicable: boolean }
    >();
    for (const pt of applicableTimelines) {
      const existing = map.get(pt.university);
      const isNa = notApplicableProjectIds.has(pt.project_id);
      if (!existing) {
        map.set(pt.university, {
          university: pt.university,
          batchCount: 1,
          hasHighRisk: pt.risk_level === "HIGH",
          allNotApplicable: isNa,
        });
      } else {
        existing.batchCount += 1;
        if (pt.risk_level === "HIGH") existing.hasHighRisk = true;
        if (!isNa) existing.allNotApplicable = false;
      }
    }
    return Array.from(map.values()).sort((a, b) => {
      if (a.allNotApplicable !== b.allNotApplicable) return a.allNotApplicable ? 1 : -1;
      if (a.hasHighRisk !== b.hasHighRisk) return a.hasHighRisk ? -1 : 1;
      return a.university.localeCompare(b.university, "zh-CN");
    });
  }, [applicableTimelines, notApplicableProjectIds]);

  const availableSchoolSet = useMemo(
    () => new Set(availableSchools.map((s) => s.university)),
    [availableSchools]
  );

  // Prune any previously selected university that is no longer in the visible set
  const effectiveSelectedUniversities = useMemo(
    () => selectedUniversities.filter((u) => availableSchoolSet.has(u)),
    [selectedUniversities, availableSchoolSet]
  );

  const searchedSchools = useMemo(() => {
    const q = schoolSearch.trim().toLowerCase();
    if (!q) return availableSchools;
    return availableSchools.filter((s) => s.university.toLowerCase().includes(q));
  }, [availableSchools, schoolSearch]);

  // Step 2: apply school multi-select filter
  const filteredProjectTimelines = useMemo(() => {
    if (effectiveSelectedUniversities.length === 0) return applicableTimelines;
    const picked = new Set(effectiveSelectedUniversities);
    return applicableTimelines.filter((pt) => picked.has(pt.university));
  }, [applicableTimelines, effectiveSelectedUniversities]);

  const activeProjectIds = useMemo(
    () => new Set(filteredProjectTimelines.map((pt) => pt.project_id)),
    [filteredProjectTimelines]
  );

  const filteredConflicts = useMemo(() => {
    const raw = timeline?.conflicts ?? [];
    return raw.filter((c) => {
      if (c.project_ids.length === 0) {
        // Profile-level alerts (e.g. existing score expired) stay visible when any project is in scope
        return filteredProjectTimelines.length > 0;
      }
      // Every project involved in a conflict must be within active scope so excluded/unselected
      // schools never pollute overlap or deadline alerts
      return c.project_ids.every((pid) => activeProjectIds.has(pid));
    });
  }, [timeline, activeProjectIds, filteredProjectTimelines.length]);

  const filteredEvents = useMemo(() => {
    const raw = timeline?.events ?? [];
    return raw.filter((ev) => {
      if (ev.project_id == null) return true; // Keep student's personal exam/score dates
      return activeProjectIds.has(ev.project_id);
    });
  }, [timeline, activeProjectIds]);

  const filterPlanItems = (items: PlanItem[]): PlanItem[] => {
    const pickedUnis = new Set(effectiveSelectedUniversities);
    const activeUnis = new Set(filteredProjectTimelines.map((pt) => pt.university));
    return items.filter((item) => {
      if (item.project_id != null) {
        return activeProjectIds.has(item.project_id);
      }
      // Global item (project_id === null): keep unless it explicitly names only out-of-scope schools
      const text = `${item.title} ${item.detail}`;
      const mentionedUnis = allUniversityNames.filter((u) => text.includes(u));
      if (mentionedUnis.length === 0) return true;
      if (pickedUnis.size > 0) {
        return mentionedUnis.some((u) => pickedUnis.has(u));
      }
      return mentionedUnis.some((u) => activeUnis.has(u));
    });
  };

  const filteredPlan: GeneratePlanResponse | null = useMemo(() => {
    if (!plan) return null;
    return {
      ...plan,
      source_facts: filterPlanItems(plan.source_facts),
      ai_inferences: filterPlanItems(plan.ai_inferences),
      items_to_verify: filterPlanItems(plan.items_to_verify),
    };
  }, [plan, activeProjectIds, effectiveSelectedUniversities, filteredProjectTimelines, allUniversityNames]);

  const filteredTimeline: CheckTimelineResponse | null = useMemo(() => {
    if (!timeline) return null;
    return {
      ...timeline,
      events: filteredEvents,
      conflicts: filteredConflicts,
      project_timelines: filteredProjectTimelines,
    };
  }, [timeline, filteredEvents, filteredConflicts, filteredProjectTimelines]);

  // U02-04: Group filtered conflicts deterministically by risk category
  const groupedConflicts = useMemo(() => {
    const buckets: Record<ConflictCategoryKey, TimelineConflict[]> = {
      DEADLINE_LATE: [],
      SCORE_VALIDITY: [],
      OVERLAP_MULTI: [],
      MISSING_OTHER: [],
    };
    for (const c of filteredConflicts) {
      buckets[classifyConflictCategory(c)].push(c);
    }
    return CONFLICT_GROUPS.map((meta) => {
      const sortedItems = [...buckets[meta.key]].sort(
        (a, b) => RISK_PRIORITY[a.severity] - RISK_PRIORITY[b.severity]
      );
      const maxRisk = sortedItems.length > 0 ? highestRiskLevel(sortedItems) : ("LOW" as RiskLevel);
      const highCount = sortedItems.filter((c) => c.severity === "HIGH").length;
      return {
        ...meta,
        items: sortedItems,
        maxRisk,
        highCount,
      };
    }).filter((g) => g.items.length > 0);
  }, [filteredConflicts]);

  const anyHighRiskGroupExists = useMemo(
    () => groupedConflicts.some((g) => g.highCount > 0),
    [groupedConflicts]
  );

  const isGroupExpanded = (groupKey: ConflictCategoryKey, idx: number, highCount: number) => {
    const override = groupOpenOverrides[groupKey];
    if (override !== undefined) return override;
    // Default: prioritize expanding high-risk groups; if no high-risk group exists, expand the first group
    if (anyHighRiskGroupExists) return highCount > 0;
    return idx === 0;
  };

  const toggleGroupExpanded = (groupKey: ConflictCategoryKey, currentlyOpen: boolean) => {
    setGroupOpenOverrides((prev) => ({ ...prev, [groupKey]: !currentlyOpen }));
  };

  const handleExpandAllGroups = (expand: boolean) => {
    const next: Partial<Record<ConflictCategoryKey, boolean>> = {};
    for (const g of groupedConflicts) {
      next[g.key] = expand;
    }
    setGroupOpenOverrides(next);
  };

  const toggleSchoolSelection = (university: string) => {
    setSelectedUniversities((prev) =>
      prev.includes(university)
        ? prev.filter((u) => u !== university)
        : [...prev, university]
    );
  };

  const scopeSummaryText = useMemo(() => {
    const parts: string[] = [];
    if (effectiveSelectedUniversities.length > 0) {
      parts.push(`已选院校：${effectiveSelectedUniversities.join("、")}`);
    } else {
      parts.push(
        showNotApplicable
          ? `全部 ${availableSchools.length} 所院校（含不适用）`
          : `全部 ${availableSchools.length} 所适用院校`
      );
    }
    if (!showNotApplicable && hiddenNotApplicableCount > 0) {
      parts.push(`已默认隐藏 ${hiddenNotApplicableCount} 条不适用项目`);
    }
    return parts.join("；");
  }, [
    effectiveSelectedUniversities,
    showNotApplicable,
    availableSchools.length,
    hiddenNotApplicableCount,
  ]);

  const hasReport = Boolean(filteredTimeline || filteredPlan);
  const exportableEventCount = useMemo(
    () => countExportableTimelineEvents(filteredEvents),
    [filteredEvents]
  );
  const highRiskConflictsCount = useMemo(
    () => filteredConflicts.filter((c) => c.severity === "HIGH").length,
    [filteredConflicts]
  );

  const handleCopyMarkdown = async () => {
    const markdown = buildMarkdownReport(
      filteredTimeline,
      filteredPlan,
      whatIfEnabled,
      profile,
      summaryCounts,
      scopeSummaryText
    );
    try {
      await navigator.clipboard.writeText(markdown);
    } catch {
      const textarea = document.createElement("textarea");
      textarea.value = markdown;
      textarea.style.position = "fixed";
      textarea.style.opacity = "0";
      document.body.appendChild(textarea);
      textarea.select();
      document.execCommand("copy");
      document.body.removeChild(textarea);
    }
    setCopied(true);
    window.setTimeout(() => setCopied(false), 2000);
  };

  const handleDownloadMarkdown = () => {
    const markdown = buildMarkdownReport(
      filteredTimeline,
      filteredPlan,
      whatIfEnabled,
      profile,
      summaryCounts,
      scopeSummaryText
    );
    const blob = new Blob([markdown], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `ExchangePilot_排期规划报告_${new Date().toISOString().slice(0, 10)}.md`;
    document.body.appendChild(anchor);
    anchor.click();
    document.body.removeChild(anchor);
    URL.revokeObjectURL(url);
  };

  const handleDownloadIcs = () => {
    const res = downloadTimelineIcs(filteredEvents, {
      profile,
      whatIfEnabled,
    });
    if (res.exportedCount === 0) {
      setIcsFeedback("当前筛选范围内无可导出的有效日期节点");
    } else {
      const schoolTag =
        effectiveSelectedUniversities.length > 0
          ? `（已按所选 ${effectiveSelectedUniversities.length} 所院校过滤）`
          : "";
      setIcsFeedback(
        `已导出 ${res.exportedCount} 个日期节点（含 ${res.alarmCount} 条截止提醒）${schoolTag}`
      );
    }
    window.setTimeout(() => setIcsFeedback(null), 3500);
  };

  const handlePrintPdf = () => {
    window.print();
  };

  const handleSendFeishu = async () => {
    const trimmed = feishuWebhook.trim();
    if (!trimmed || feishuSending) return;
    setFeishuSending(true);
    setFeishuStatus(null);
    try {
      const profileSummary = profile
        ? `${profile.college} · ${profile.major} · ${profile.enrollment_year}级（${profile.grade}）· GPA ${
            profile.gpa != null ? `${profile.gpa}/${profile.gpa_scale}` : "未填"
          } · 目标 ${profile.target_term}`
        : null;
      const resp = await notifyFeishu({
        webhook_url: trimmed,
        profile_summary: profileSummary,
        conflicts: filteredConflicts,
        project_timelines: filteredProjectTimelines,
        only_high_risk: feishuOnlyHighRisk,
        what_if_enabled: whatIfEnabled,
      });
      setFeishuStatus({ ok: resp.ok, message: resp.message });
    } catch (err) {
      setFeishuStatus({
        ok: false,
        message: err instanceof Error ? err.message : "飞书推送失败，请检查地址与网络。",
      });
    } finally {
      setFeishuSending(false);
    }
  };

  return (
    <div className="space-y-5">
      {/* Print-Only Formal Report Header, Anonymized Profile & 4-State Summary */}
      <section className="print-only print-avoid-break rounded-xl border border-slate-300 bg-white p-4">
        <div className="flex items-start justify-between gap-4 border-b border-slate-200 pb-3">
          <div>
            <h1 className="text-base font-bold text-slate-900">
              ExchangePilot 个人国际交换申请核验与排期报告
            </h1>
            <p className="mt-0.5 text-[11px] text-slate-600">
              中山大学本科国际交换项目条件核验与排期工作台 · 离线打印版
            </p>
            <p className="mt-1 text-[10px] font-medium text-sysu-800">
              当前导出/打印范围：{scopeSummaryText}
            </p>
          </div>
          <div className="text-right text-[10px] text-slate-600">
            <div>导出时间：{new Date().toLocaleString("zh-CN")}</div>
            {plan && <div>规划模式：{plan.mode_label}</div>}
            {whatIfEnabled && (
              <div className="font-semibold text-indigo-700">基于 What-if 模拟档案计算</div>
            )}
          </div>
        </div>

        {profile && (
          <div className="mt-3">
            <h2 className="text-xs font-bold text-slate-800">
              个人申请档案摘要（脱敏，不含姓名/学号/NetID）
            </h2>
            <div className="mt-1.5 grid grid-cols-2 gap-x-6 gap-y-1 text-[11px] text-slate-700">
              <div>
                <span className="text-slate-500">学院 / 专业：</span>
                <strong>
                  {profile.college} · {profile.major}
                </strong>
              </div>
              <div>
                <span className="text-slate-500">入学年份 / 年级：</span>
                <strong>
                  {profile.enrollment_year} 级（{profile.grade}）
                </strong>
              </div>
              <div>
                <span className="text-slate-500">GPA 与分制：</span>
                <strong>
                  {profile.gpa != null
                    ? `${profile.gpa} / ${profile.gpa_scale} 分制`
                    : "未填写"}
                </strong>
              </div>
              <div>
                <span className="text-slate-500">目标申请学期：</span>
                <strong>{profile.target_term}</strong>
              </div>
              <div>
                <span className="text-slate-500">预计考试 / 出分日：</span>
                <strong className="font-mono">
                  {profile.expected_exam_date ?? "未填"} /{" "}
                  {profile.expected_score_release_date ?? "未填"}
                </strong>
              </div>
              {profile.preferred_regions.length > 0 && (
                <div>
                  <span className="text-slate-500">意向地区：</span>
                  <strong>{profile.preferred_regions.join("、")}</strong>
                </div>
              )}
              <div className="col-span-2">
                <span className="text-slate-500">外语成绩：</span>
                <span>
                  {profile.language_scores.length > 0
                    ? profile.language_scores.map(formatStudentLanguageScore).join("；")
                    : "未填写"}
                </span>
              </div>
            </div>
          </div>
        )}

        {summaryCounts && (
          <div className="mt-3 border-t border-slate-200 pt-2.5">
            <h2 className="mb-1.5 text-xs font-bold text-slate-800">四态资格核验统计</h2>
            <div className="grid grid-cols-4 gap-2">
              {SUMMARY_PRINT_META.map((item) => (
                <div
                  key={item.key}
                  className={`rounded-lg border px-2.5 py-1.5 ${item.classes}`}
                >
                  <div className="text-[10px] font-medium">{item.label}</div>
                  <div className="text-base font-bold">{summaryCounts[item.key] ?? 0}</div>
                </div>
              ))}
            </div>
          </div>
        )}
      </section>

      {/* Top Action Header (Screen Interactive Controls) */}
      <div className="no-print surface-card flex flex-wrap items-center justify-between gap-3 rounded-2xl px-4 py-3.5 sm:px-5">
        <div>
          <h2 className="flex items-center gap-1.5 text-sm font-bold text-slate-900">
            <CalendarClock className="h-4 w-4 text-sysu-600" />
            排期时间轴、冲突预警与三栏申请行动清单
          </h2>
          <p className="mt-0.5 text-xs text-slate-500">
            {whatIfEnabled
              ? "当前基于 What-if 模拟档案计算；截止日期与学期重叠均由规则程序精确校验。"
              : "根据当前个人档案与各项目截止日、补交规则及交换起止时间自动生成。"}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {plan && (
            <span className="rounded-full border border-slate-200 bg-slate-50 px-3 py-1 text-xs font-medium text-slate-700">
              {plan.mode_label}
            </span>
          )}
          <button
            type="button"
            onClick={() => void handleCopyMarkdown()}
            disabled={!hasReport}
            title="将当前筛选范围内的排期、冲突预警与三栏清单复制为 Markdown"
            className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:border-sysu-600 hover:text-sysu-700 disabled:opacity-50"
          >
            <Copy className="h-3.5 w-3.5" />
            {copied ? "已复制" : "复制 Markdown"}
          </button>
          <button
            type="button"
            onClick={handleDownloadMarkdown}
            disabled={!hasReport}
            title="下载当前筛选范围的 Markdown 报告文件（.md）"
            className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:border-sysu-600 hover:text-sysu-700 disabled:opacity-50"
          >
            <Download className="h-3.5 w-3.5" />
            下载 .md
          </button>
          <button
            type="button"
            onClick={handleDownloadIcs}
            disabled={exportableEventCount === 0}
            title={
              exportableEventCount > 0
                ? `导出当前筛选范围内 ${exportableEventCount} 个有效排期节点至 RFC 5545 日历文件（截止日自动附带提前 7 天与提前 3 天提醒）`
                : "当前筛选范围内暂无可导出的有效日期节点"
            }
            className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:border-sysu-600 hover:text-sysu-700 disabled:opacity-50"
          >
            <CalendarPlus className="h-3.5 w-3.5 text-sysu-600" />
            导出排期日历（.ics）
          </button>
          <button
            type="button"
            onClick={handlePrintPdf}
            disabled={!hasReport}
            title="调用浏览器原生打印面板，按当前筛选范围离线保存或打印为 A4 PDF 报告"
            className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:border-sysu-600 hover:text-sysu-700 disabled:opacity-50"
          >
            <Printer className="h-3.5 w-3.5 text-sysu-600" />
            打印 / 导出 PDF
          </button>
          <button
            type="button"
            onClick={() => {
              setFeishuStatus(null);
              setFeishuOpen(true);
            }}
            disabled={!filteredTimeline}
            title="可选：将当前筛选范围内的高风险排期预警推送到飞书自定义机器人（仅内存使用 Webhook，不落盘）"
            className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:border-sysu-600 hover:text-sysu-700 disabled:opacity-50"
          >
            <BellRing className="h-3.5 w-3.5 text-sysu-600" />
            推送高风险预警到飞书
          </button>
          <button
            type="button"
            onClick={() => void onRefreshPlan()}
            disabled={planLoading}
            className="inline-flex items-center gap-1.5 rounded-lg bg-sysu-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-sysu-700 disabled:opacity-60"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${planLoading ? "animate-spin" : ""}`} />
            {planLoading ? "生成中..." : "刷新排期与规划报告"}
          </button>
        </div>
      </div>

      {/* Scope & School Filter Control Bar (U01-05 & U02-05) */}
      <section className="no-print surface-card space-y-3 rounded-2xl px-4 py-3.5 text-xs sm:px-5">
        <div className="flex flex-wrap items-center justify-between gap-2.5">
          <div className="flex flex-wrap items-center gap-2">
            <span className="inline-flex items-center gap-1.5 font-semibold text-slate-900">
              <Building2 className="h-4 w-4 text-sysu-600" />
              目标学校筛选与显示范围
            </span>
            <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-[11px] font-medium text-slate-600">
              当前展示 {filteredProjectTimelines.length} 个项目批次
              {effectiveSelectedUniversities.length > 0
                ? `（已选 ${effectiveSelectedUniversities.length} 所院校）`
                : `（共 ${availableSchools.length} 所院校）`}
            </span>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {hiddenNotApplicableCount > 0 && (
              <button
                type="button"
                aria-pressed={showNotApplicable}
                onClick={() => setShowNotApplicable((prev) => !prev)}
                className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-[11px] font-semibold transition-colors ${
                  showNotApplicable
                    ? "border-sysu-600/40 bg-sysu-50 text-sysu-800 hover:bg-sysu-100/80"
                    : "border-slate-300 bg-slate-100 text-slate-700 hover:bg-slate-200/70"
                }`}
              >
                {showNotApplicable ? (
                  <>
                    <Eye className="h-3.5 w-3.5 text-sysu-600" />
                    已显示不适用项目（点击重新隐藏 {hiddenNotApplicableCount} 项）
                  </>
                ) : (
                  <>
                    <EyeOff className="h-3.5 w-3.5 text-slate-500" />
                    显示不适用项目（已隐藏 {hiddenNotApplicableCount} 项）
                  </>
                )}
              </button>
            )}

            {effectiveSelectedUniversities.length > 0 && (
              <button
                type="button"
                onClick={() => {
                  setSelectedUniversities([]);
                  setSchoolSearch("");
                }}
                className="inline-flex items-center gap-1 rounded-lg border border-sysu-600/30 bg-sysu-50 px-2.5 py-1 text-[11px] font-semibold text-sysu-800 hover:bg-sysu-100"
              >
                <RotateCcw className="h-3 w-3" />
                全选 / 重置学校
              </button>
            )}
          </div>
        </div>

        {/* Search + Multi-Select School Pills */}
        {availableSchools.length === 0 ? (
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-dashed border-slate-300 bg-slate-50 px-3.5 py-2.5 text-slate-600">
            <span>
              当前档案下暂无适用项目
              {hiddenNotApplicableCount > 0
                ? `（已默认隐藏 ${hiddenNotApplicableCount} 项不适用项目）`
                : ""}
              。
            </span>
            {hiddenNotApplicableCount > 0 && !showNotApplicable && (
              <button
                type="button"
                onClick={() => setShowNotApplicable(true)}
                className="inline-flex items-center gap-1 rounded-md border border-sysu-600/40 bg-white px-2.5 py-1 text-[11px] font-semibold text-sysu-700 hover:bg-sysu-50"
              >
                <Eye className="h-3.5 w-3.5" />
                展开查看 {hiddenNotApplicableCount} 项不适用项目
              </button>
            )}
          </div>
        ) : (
          <div className="space-y-2">
            <div className="flex flex-wrap items-center gap-2">
              <div className="relative min-w-[200px] flex-1 sm:max-w-xs">
                <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
                <input
                  type="text"
                  value={schoolSearch}
                  onChange={(e) => setSchoolSearch(e.target.value)}
                  placeholder="搜索目标学校名称（支持多选联动过滤）"
                  className="w-full rounded-lg border border-slate-300 bg-white py-1.5 pl-8 pr-7 text-xs text-slate-800 placeholder:text-slate-400 focus:border-sysu-600 focus:outline-none"
                />
                {schoolSearch && (
                  <button
                    type="button"
                    onClick={() => setSchoolSearch("")}
                    aria-label="清除学校搜索"
                    className="absolute right-2 top-1/2 -translate-y-1/2 rounded p-0.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
                  >
                    <X className="h-3 w-3" />
                  </button>
                )}
              </div>
              <span className="text-[11px] text-slate-500">
                点击院校标签可多选，实时联动预警、时间表、时间轴、三栏清单、.ics 导出与 PDF 打印
              </span>
            </div>

            <div className="flex flex-wrap items-center gap-1.5">
              <button
                type="button"
                aria-pressed={effectiveSelectedUniversities.length === 0}
                onClick={() => setSelectedUniversities([])}
                className={`rounded-full border px-2.5 py-1 text-[11px] font-semibold transition-colors ${
                  effectiveSelectedUniversities.length === 0
                    ? "border-sysu-700 bg-sysu-700 text-white"
                    : "border-slate-200 bg-white text-slate-600 hover:border-slate-300 hover:text-slate-900"
                }`}
              >
                全部学校（{availableSchools.length}）
              </button>

              {searchedSchools.map((s) => {
                const selected = effectiveSelectedUniversities.includes(s.university);
                return (
                  <button
                    key={s.university}
                    type="button"
                    aria-pressed={selected}
                    onClick={() => toggleSchoolSelection(s.university)}
                    className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-1 text-[11px] font-medium transition-colors ${
                      selected
                        ? "border-sysu-700 bg-sysu-50 font-semibold text-sysu-900 ring-1 ring-sysu-600/30"
                        : "border-slate-200 bg-white text-slate-700 hover:border-sysu-500/50 hover:bg-sysu-50/40"
                    }`}
                  >
                    {selected ? (
                      <Check className="h-3 w-3 text-sysu-700" />
                    ) : s.hasHighRisk ? (
                      <span
                        className="h-1.5 w-1.5 rounded-full bg-rose-500"
                        title="含高风险排期预警"
                      />
                    ) : null}
                    <span>{s.university}</span>
                    {s.batchCount > 1 && (
                      <span className="rounded bg-slate-100 px-1 text-[10px] text-slate-500 tabular-nums">
                        ×{s.batchCount}
                      </span>
                    )}
                    {s.allNotApplicable && (
                      <span className="rounded bg-slate-200/80 px-1 text-[10px] text-slate-600">
                        不适用
                      </span>
                    )}
                  </button>
                );
              })}

              {searchedSchools.length === 0 && (
                <span className="text-[11px] text-slate-400">
                  未找到包含「{schoolSearch}」的学校
                </span>
              )}
            </div>
          </div>
        )}
      </section>

      {icsFeedback && (
        <div className="no-print rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2 text-xs font-medium text-emerald-900">
          {icsFeedback}（可导入 Apple 日历 / Outlook / 飞书日历）
        </div>
      )}

      {/* Section 1: Risk-Categorized Collapsible Conflicts & Overlap Alerts (U02-04) */}
      <section className="surface-card print-card rounded-2xl p-4 sm:p-5">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="flex items-center gap-1.5 text-sm font-semibold text-slate-900">
              <AlertTriangle className="h-4 w-4 text-amber-600" />
              排期冲突与风险预警（共 {filteredConflicts.length} 条 · 分 {groupedConflicts.length} 类）
            </h3>
            {highRiskConflictsCount > 0 && (
              <span className="rounded-full bg-rose-100 px-2 py-0.5 text-[11px] font-semibold text-rose-800">
                高风险 {highRiskConflictsCount} 条
              </span>
            )}
          </div>

          {groupedConflicts.length > 1 && (
            <div className="no-print flex items-center gap-1.5 text-[11px]">
              <button
                type="button"
                onClick={() => handleExpandAllGroups(true)}
                className="rounded-md border border-slate-200 bg-white px-2 py-1 font-medium text-slate-600 hover:border-sysu-600 hover:text-sysu-700"
              >
                全部展开
              </button>
              <button
                type="button"
                onClick={() => handleExpandAllGroups(false)}
                className="rounded-md border border-slate-200 bg-white px-2 py-1 font-medium text-slate-600 hover:border-sysu-600 hover:text-sysu-700"
              >
                全部收起
              </button>
            </div>
          )}
        </div>

        {!filteredTimeline || groupedConflicts.length === 0 ? (
          <div className="print-avoid-break flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-xs text-emerald-900">
            <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />
            <span>当前筛选范围内暂未检测到出分晚于截止、成绩过期或同批学期重叠冲突。</span>
          </div>
        ) : (
          <div className="space-y-3">
            {groupedConflicts.map((group, idx) => {
              const expanded = isGroupExpanded(group.key, idx, group.highCount);
              return (
                <div
                  key={group.key}
                  className={`overflow-hidden rounded-xl border ${
                    group.maxRisk === "HIGH"
                      ? "border-rose-200/90 bg-rose-50/25"
                      : "border-slate-200 bg-slate-50/40"
                  }`}
                >
                  <button
                    type="button"
                    aria-expanded={expanded}
                    onClick={() => toggleGroupExpanded(group.key, expanded)}
                    className="flex w-full items-center justify-between gap-2 px-3.5 py-2.5 text-left transition-colors hover:bg-white/70"
                  >
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-xs font-bold text-slate-900">{group.title}</span>
                        <RiskBadge level={group.maxRisk} />
                        <span className="rounded-full bg-white px-2 py-0.5 text-[11px] font-semibold text-slate-700 ring-1 ring-inset ring-slate-200 tabular-nums">
                          {group.items.length} 条
                          {group.highCount > 0 ? `（高风险 ${group.highCount}）` : ""}
                        </span>
                      </div>
                      <p className="mt-0.5 text-[11px] text-slate-500">{group.subtitle}</p>
                    </div>
                    <span className="no-print shrink-0 text-slate-400">
                      {expanded ? (
                        <ChevronUp className="h-4 w-4" />
                      ) : (
                        <ChevronDown className="h-4 w-4" />
                      )}
                    </span>
                  </button>

                  <div
                    className={`border-t border-slate-200/70 bg-white/80 p-3 ${
                      expanded ? "block" : "hidden print:block"
                    }`}
                  >
                    <div className="grid grid-cols-1 gap-2.5 md:grid-cols-2">
                      {group.items.map((c) => (
                        <div
                          key={c.conflict_id}
                          className={`print-avoid-break rounded-lg border p-3 text-xs ${
                            c.severity === "HIGH"
                              ? "border-rose-200 bg-rose-50/70 text-rose-950"
                              : "border-amber-200 bg-amber-50/70 text-amber-950"
                          }`}
                        >
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <span className="font-semibold">{c.title}</span>
                            <div className="flex items-center gap-1.5">
                              <span className="rounded bg-white/80 px-1.5 py-0.5 text-[10px] font-medium">
                                {CONFLICT_TYPE_LABELS[c.conflict_type] || c.conflict_type}
                              </span>
                              <RiskBadge level={c.severity} />
                            </div>
                          </div>
                          <p className="mt-1.5 leading-relaxed opacity-90">{c.detail}</p>
                        </div>
                      ))}
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>

      {/* Section 2: Project Deadlines Table + Chronological Timeline */}
      <div className="print-two-col-stack grid grid-cols-1 gap-5 lg:grid-cols-12">
        <section className="surface-card print-card rounded-2xl p-4 sm:p-5 lg:col-span-7">
          <div className="mb-3 flex items-center justify-between gap-2">
            <h3 className="text-sm font-semibold text-slate-900">
              各项目关键时间与补交政策一览（{filteredProjectTimelines.length} 项）
            </h3>
          </div>
          {filteredProjectTimelines.length === 0 ? (
            <p className="rounded-lg border border-dashed border-slate-200 bg-slate-50 px-4 py-6 text-center text-xs text-slate-500">
              当前筛选条件下暂无项目时间记录，请调整上方学校筛选或开启「显示不适用项目」。
            </p>
          ) : (
            <div className="print-overflow-visible overflow-x-auto">
              <table className="w-full border-collapse text-left text-xs">
                <thead>
                  <tr className="border-b border-slate-200 text-slate-500">
                    <th className="py-2 pr-3 font-medium whitespace-nowrap">项目</th>
                    <th className="py-2 pr-3 font-medium whitespace-nowrap">网申截止</th>
                    <th className="py-2 pr-3 font-medium whitespace-nowrap">允许补交</th>
                    <th className="py-2 pr-3 font-medium whitespace-nowrap">交换起止</th>
                    <th className="py-2 font-medium whitespace-nowrap">风险</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {filteredProjectTimelines.map((pt) => (
                    <tr key={pt.project_id} className="align-top">
                      <td className="py-2.5 pr-3">
                        <div className="font-semibold text-slate-900">{pt.university}</div>
                        <div className="flex flex-wrap items-center gap-1 text-[11px] text-slate-500">
                          <span>{pt.academic_term}</span>
                          {notApplicableProjectIds.has(pt.project_id) && (
                            <span className="rounded bg-slate-100 px-1 py-0.2 text-[10px] text-slate-500">
                              不适用
                            </span>
                          )}
                        </div>
                      </td>
                      <td className="py-2.5 pr-3 font-mono tabular-nums whitespace-nowrap text-slate-700">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span>{pt.application_deadline ?? "未知"}</span>
                          {(() => {
                            const badge = getDeadlineCountdown(pt.application_deadline);
                            return badge ? (
                              <span
                                className={`rounded-full px-1.5 py-0.2 font-sans text-[10px] leading-4 ${badge.classes}`}
                              >
                                {badge.label}
                              </span>
                            ) : null;
                          })()}
                        </div>
                        {pt.language_deadline && (
                          <div className="mt-0.5 flex flex-wrap items-center gap-1 text-[10px] text-slate-500">
                            <span>语言：{pt.language_deadline}</span>
                            {(() => {
                              const langBadge = getDeadlineCountdown(pt.language_deadline);
                              return langBadge ? (
                                <span
                                  className={`rounded-full px-1.5 py-0.2 font-sans text-[9px] leading-4 ${langBadge.classes}`}
                                >
                                  {langBadge.label}
                                </span>
                              ) : null;
                            })()}
                          </div>
                        )}
                      </td>
                      <td className="py-2.5 pr-3 whitespace-nowrap">{pt.allow_late_language}</td>
                      <td className="py-2.5 pr-3 font-mono tabular-nums whitespace-nowrap text-slate-700">
                        {pt.exchange_period?.start_ym && pt.exchange_period?.end_ym
                          ? `${pt.exchange_period.start_ym} ~ ${pt.exchange_period.end_ym}`
                          : "未知"}
                      </td>
                      <td className="py-2.5">
                        <RiskBadge level={pt.risk_level} />
                        <p className="mt-1 max-w-xs text-[11px] leading-snug text-slate-500">
                          {pt.risk_summary}
                        </p>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>

        <section className="surface-card print-card rounded-2xl p-4 sm:p-5 lg:col-span-5">
          <h3 className="mb-3 text-sm font-semibold text-slate-900">
            合并排期时间线（按日期排序 · {filteredEvents.length} 个节点）
          </h3>
          {filteredEvents.length === 0 ? (
            <p className="rounded-lg border border-dashed border-slate-200 bg-slate-50 px-4 py-6 text-center text-xs text-slate-500">
              当前筛选范围内暂无排期时间节点。
            </p>
          ) : (
            <ol className="relative space-y-3 border-l-2 border-slate-200 pl-4 text-xs">
              {filteredEvents.map((ev) => (
                <li key={ev.event_id} className="print-avoid-break relative">
                  <span
                    className={`absolute -left-[21px] top-1 h-2.5 w-2.5 rounded-full border-2 border-white ${
                      ev.event_type === "EXPECTED_SCORE_RELEASE" ||
                      ev.event_type === "EXPECTED_EXAM"
                        ? "bg-indigo-600"
                        : ev.event_type === "APPLICATION_DEADLINE"
                          ? "bg-rose-500"
                          : "bg-sysu-600"
                    }`}
                  />
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-mono font-semibold text-slate-900">{ev.date}</span>
                    <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium text-slate-600">
                      {EVENT_TYPE_LABELS[ev.event_type] || ev.event_type}
                    </span>
                    {(ev.event_type === "APPLICATION_DEADLINE" ||
                      ev.event_type === "LANGUAGE_DEADLINE") &&
                      (() => {
                        const badge = getDeadlineCountdown(ev.date);
                        return badge ? (
                          <span
                            className={`rounded-full px-1.5 py-0.2 text-[10px] leading-4 ${badge.classes}`}
                          >
                            {badge.label}
                          </span>
                        ) : null;
                      })()}
                  </div>
                  <div className="mt-0.5 font-medium text-slate-800">{ev.title}</div>
                  {ev.note && <div className="text-[11px] text-slate-500">{ev.note}</div>}
                </li>
              ))}
            </ol>
          )}
        </section>
      </div>

      {/* Section 3: Strict Three-Column Action Plan */}
      <section className="space-y-3">
        {filteredPlan?.overview && (
          <div className="print-avoid-break rounded-xl border border-sysu-600/20 bg-sysu-50/60 px-4 py-3 text-xs text-sysu-800">
            <strong>总体规划摘要：</strong>
            {filteredPlan.overview}
          </div>
        )}

        <div className="print-plan-grid grid grid-cols-1 gap-4 lg:grid-cols-3">
          <PlanColumn
            title="原文事实"
            subtitle="直接来自规则核验结论与通知原文日期"
            items={filteredPlan?.source_facts ?? []}
            headerClass="border-emerald-200 bg-emerald-50 text-emerald-950"
            icon={<ClipboardCheck className="h-4 w-4 text-emerald-700" />}
          />

          <PlanColumn
            title="AI 推断"
            subtitle={
              filteredPlan?.mode === "LIVE_AI"
                ? "在线大模型生成的申请优先级与备考建议（不修改核验结论）"
                : "未配置 API Key 时由规则模板自动生成（已标注来源）"
            }
            items={filteredPlan?.ai_inferences ?? []}
            headerClass="border-indigo-200 bg-indigo-50 text-indigo-950"
            icon={<Sparkles className="h-4 w-4 text-indigo-700" />}
          />

          <PlanColumn
            title="待核实项"
            subtitle="历史批次、原文缺失字段、未知补交规则与条款冲突"
            items={filteredPlan?.items_to_verify ?? []}
            headerClass="border-amber-200 bg-amber-50 text-amber-950"
            icon={<HelpCircle className="h-4 w-4 text-amber-700" />}
          />
        </div>

        <div className="print-disclaimer flex items-center gap-1.5 text-[11px] text-slate-500">
          <ShieldCheck className="h-3.5 w-3.5 shrink-0 text-sysu-600" />
          <span>
            {filteredPlan?.disclaimer ??
              "系统只提供资格核验与决策辅助，不代表学校官方审核结果，不预测最终录取概率。"}
          </span>
        </div>
      </section>

      {/* Optional Feishu Custom Bot Webhook Push Modal */}
      {feishuOpen && (
        <div
          className="no-print ui-backdrop fixed inset-0 z-50 flex items-center justify-center bg-slate-900/45 p-4 backdrop-blur-[2px]"
          role="dialog"
          aria-modal="true"
          aria-labelledby="feishu-modal-title"
          onClick={() => !feishuSending && setFeishuOpen(false)}
        >
          <div
            className="ui-modal-panel w-full max-w-lg overflow-hidden rounded-2xl border border-slate-200/80 bg-white"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between border-b border-slate-200 px-5 py-3.5">
              <h3
                id="feishu-modal-title"
                className="flex items-center gap-2 text-sm font-bold text-slate-900"
              >
                <BellRing className="h-4 w-4 text-sysu-700" />
                推送高风险预警到飞书（可选）
              </h3>
              <button
                type="button"
                onClick={() => !feishuSending && setFeishuOpen(false)}
                aria-label="关闭飞书推送弹窗"
                className="rounded-lg p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="space-y-3.5 px-5 py-4 text-xs">
              <div className="flex items-start gap-2 rounded-lg border border-emerald-200 bg-emerald-50/80 p-3 text-emerald-950">
                <Lock className="mt-0.5 h-4 w-4 shrink-0 text-emerald-700" />
                <div className="space-y-1 leading-relaxed">
                  <div className="font-semibold">隐私与安全说明（严格 SSRF 防护）</div>
                  <p>
                    Webhook 地址仅在当次请求内存中使用，<strong>绝不落盘、不写入浏览器本地存储、不记录后端日志</strong>；
                    仅允许 <code>https://open.feishu.cn/open-apis/bot/v2/hook/</code> 或{" "}
                    <code>https://open.larksuite.com/open-apis/bot/v2/hook/</code> 官方前缀。不配置完全不影响其他功能。
                  </p>
                </div>
              </div>

              <div>
                <label
                  htmlFor="feishu-webhook-input"
                  className="mb-1 block font-semibold text-slate-700"
                >
                  飞书 / Lark 自定义机器人 Webhook 地址
                </label>
                <input
                  id="feishu-webhook-input"
                  type="password"
                  autoComplete="off"
                  value={feishuWebhook}
                  onChange={(e) => setFeishuWebhook(e.target.value)}
                  placeholder="https://open.feishu.cn/open-apis/bot/v2/hook/..."
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 font-mono text-xs text-slate-900 placeholder:text-slate-400 focus:border-sysu-600 focus:outline-none"
                />
              </div>

              <label className="flex items-center gap-2 text-slate-700">
                <input
                  type="checkbox"
                  checked={feishuOnlyHighRisk}
                  onChange={(e) => setFeishuOnlyHighRisk(e.target.checked)}
                  className="h-3.5 w-3.5 accent-sysu-700"
                />
                <span>
                  仅推送高风险预警（当前筛选范围共 <strong>{highRiskConflictsCount}</strong> 条高风险 / 全部{" "}
                  <strong>{filteredConflicts.length}</strong> 条冲突预警）
                </span>
              </label>

              {feishuStatus && (
                <div
                  className={`rounded-lg border px-3 py-2 text-xs ${
                    feishuStatus.ok
                      ? "border-emerald-200 bg-emerald-50 text-emerald-900"
                      : "border-rose-200 bg-rose-50 text-rose-900"
                  }`}
                >
                  {feishuStatus.message}
                </div>
              )}
            </div>

            <div className="flex items-center justify-end gap-2 border-t border-slate-200 bg-slate-50 px-5 py-3">
              <button
                type="button"
                onClick={() => setFeishuOpen(false)}
                disabled={feishuSending}
                className="rounded-lg border border-slate-300 bg-white px-3.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-100 disabled:opacity-50"
              >
                关闭
              </button>
              <button
                type="button"
                onClick={() => void handleSendFeishu()}
                disabled={feishuSending || !feishuWebhook.trim()}
                className="inline-flex items-center gap-1.5 rounded-lg bg-sysu-700 px-4 py-1.5 text-xs font-semibold text-white hover:bg-sysu-800 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {feishuSending ? (
                  <>
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    推送中...
                  </>
                ) : (
                  <>
                    <Send className="h-3.5 w-3.5" />
                    立即推送卡片
                  </>
                )}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
