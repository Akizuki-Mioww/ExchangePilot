import { useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowRight,
  Check,
  Columns3,
  Eye,
  EyeOff,
  FileSearch,
  Filter,
  FlaskConical,
  Info,
  Plus,
  RefreshCw,
  RotateCcw,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  Trash2,
  UserCheck,
  X,
} from "lucide-react";
import { EvidenceCard } from "../components/EvidenceCard";
import {
  ProjectCompareModal,
  type CompareProjectEntry,
} from "../components/ProjectCompareModal";
import { SampleQuickBar } from "../components/SampleQuickBar";
import { EligibilityBadge } from "../components/StatusBadge";
import {
  DEMO_PROFILE_PRESETS,
  addYearsToIsoDate,
  defaultScoreValidUntil,
  hasTwoYearValidity,
} from "../constants/demoProfiles";
import {
  LANG_LEVEL_OPTIONS,
  LANG_OPTIONS,
  LANG_RANGES,
  SUBSCORE_FIELDS,
  isLevelBasedLang,
  langLabel,
} from "../constants/languages";
import { getQualitativeNoticeText } from "../constants/fieldLabels";
import { resolveSysuCollege } from "../constants/sysu";
import type {
  CheckEligibilityResponse,
  EligibilityStatus,
  LanguageScore,
  ProjectEligibilityResult,
  ProjectFilterState,
  ProjectRecord,
  SimulateResponse,
  StudentProfile,
  VerifyEvidenceResponse,
  WhatIfOverrides,
} from "../types";

interface WorkbenchViewProps {
  profile: StudentProfile;
  setProfile: (next: StudentProfile) => void;
  onSelectDemoPreset: (presetId: string) => void;
  filters: ProjectFilterState;
  setFilters: (next: ProjectFilterState) => void;
  projects: ProjectRecord[];
  projectsNote: string;
  sessionProjects: ProjectRecord[];
  eligibility: CheckEligibilityResponse | null;
  simulation: SimulateResponse | null;
  whatIfEnabled: boolean;
  whatIfOverrides: WhatIfOverrides;
  setWhatIfOverrides: (next: WhatIfOverrides) => void;
  evidenceChecks: Record<string, VerifyEvidenceResponse>;
  loading: boolean;
  onApplyEvaluation: () => void;
  onRunSimulation: (overrides: WhatIfOverrides) => void;
  onResetSimulation: () => void;
  onRemoveSessionProject: (projectId: string) => void;
  onClearSessionProjects?: () => void;
  onResetProfile?: () => void;
  onVerifyEvidence: (projectId: string) => void;
  onGoToParser: () => void;
}

const SUMMARY_ITEMS: Array<{
  key: EligibilityStatus;
  label: string;
  dot: string;
  countClass: string;
  accentBar: string;
  selectedRing: string;
  selectedBg: string;
  pillActive: string;
}> = [
  {
    key: "ELIGIBLE",
    label: "满足已知条件",
    dot: "bg-emerald-500",
    countClass: "text-emerald-700",
    accentBar: "bg-emerald-500/80",
    selectedRing: "ring-2 ring-emerald-500/70 border-emerald-300",
    selectedBg: "bg-emerald-50/45",
    pillActive: "border-emerald-500 bg-emerald-600 text-white",
  },
  {
    key: "NOT_ELIGIBLE",
    label: "暂不满足",
    dot: "bg-rose-500",
    countClass: "text-rose-700",
    accentBar: "bg-rose-500/80",
    selectedRing: "ring-2 ring-rose-500/70 border-rose-300",
    selectedBg: "bg-rose-50/45",
    pillActive: "border-rose-500 bg-rose-600 text-white",
  },
  {
    key: "NEEDS_VERIFICATION",
    label: "待核实",
    dot: "bg-amber-500",
    countClass: "text-amber-700",
    accentBar: "bg-amber-500/80",
    selectedRing: "ring-2 ring-amber-500/70 border-amber-300",
    selectedBg: "bg-amber-50/50",
    pillActive: "border-amber-500 bg-amber-500 text-white",
  },
  {
    key: "NOT_APPLICABLE",
    label: "不适用",
    dot: "bg-slate-400",
    countClass: "text-slate-700",
    accentBar: "bg-slate-300",
    selectedRing: "ring-2 ring-slate-500/70 border-slate-400",
    selectedBg: "bg-slate-100/70",
    pillActive: "border-slate-600 bg-slate-700 text-white",
  },
];

const STATUS_SORT_RANK: Record<EligibilityStatus, number> = {
  ELIGIBLE: 0,
  NOT_ELIGIBLE: 1,
  NEEDS_VERIFICATION: 2,
  NOT_APPLICABLE: 3,
};

const SUBSCORE_SHORT_LABEL: Record<string, string> = {
  listening: "听",
  reading: "读",
  writing: "写",
  speaking: "说",
};

const CARD_STATUS_ACCENT: Record<EligibilityStatus, string> = {
  ELIGIBLE: "border-l-emerald-500",
  NOT_ELIGIBLE: "border-l-rose-500",
  NEEDS_VERIFICATION: "border-l-amber-500",
  NOT_APPLICABLE: "border-l-slate-300",
};

const MAX_LANGUAGE_SCORES = 4;
const MAX_COMPARE_PROJECTS = 4;
const GRADE_TO_OFFSET: Record<string, number> = {
  大一: 0,
  大二: 1,
  大三: 2,
  大四: 3,
};

function computeEnrollmentYearForGrade(grade: string): number | null {
  const offset = GRADE_TO_OFFSET[grade];
  if (offset === undefined) return null;
  const now = new Date();
  const freshmanYear = now.getMonth() + 1 >= 9 ? now.getFullYear() : now.getFullYear() - 1;
  return freshmanYear - offset;
}

function parseTargetTerm(raw: string): { year: string; season: "春" | "秋" } {
  const season: "春" | "秋" = (raw || "").includes("春") ? "春" : "秋";
  const digits = (raw || "").replace(/[^0-9]/g, "").slice(0, 4);
  return { year: digits, season };
}

function collectProfileHints(profile: StudentProfile): string[] {
  const hints: string[] = [];
  if (
    !Number.isInteger(profile.enrollment_year) ||
    profile.enrollment_year < 2000 ||
    profile.enrollment_year > 2100
  ) {
    hints.push(`入学年份应为 4 位年份（如 2024），当前为「${profile.enrollment_year}」`);
  }
  if (profile.gpa != null && profile.gpa > profile.gpa_scale) {
    hints.push(
      `当前 GPA（${profile.gpa}）超出了所选 ${profile.gpa_scale} 分制上限，核验时会自动按「分制不一致保护」标为待核实，请检查分制或数值`
    );
  }
  if (profile.language_scores.length === 0) {
    hints.push("请至少保留一条外语成绩记录");
  }
  profile.language_scores.forEach((lang, idx) => {
    const label = langLabel(lang.test_type);
    if (isLevelBasedLang(lang.test_type)) {
      if (!lang.level && lang.total_score == null) {
        hints.push(`第 ${idx + 1} 条 ${label} 尚未选择等级`);
      }
      return;
    }
    const range = LANG_RANGES[lang.test_type];
    if (!range) {
      hints.push(`第 ${idx + 1} 条外语成绩类型「${lang.test_type}」无预置范围提示，仍可正常核验`);
      return;
    }
    if (
      lang.total_score != null &&
      (lang.total_score < range.total[0] || lang.total_score > range.total[1])
    ) {
      hints.push(
        `${label} 总分 ${lang.total_score} 超出常规范围 ${range.total[0]}–${range.total[1]}，请核对`
      );
    }
    Object.entries(lang.subscores ?? {}).forEach(([key, value]) => {
      if (value != null && (value < range.sub[0] || value > range.sub[1])) {
        hints.push(
          `${label} ${key === "listening" ? "听力" : key === "reading" ? "阅读" : key === "writing" ? "写作" : key === "speaking" ? "口语" : key} 单项 ${value} 超出常规范围 ${range.sub[0]}–${range.sub[1]}，请核对`
        );
      }
    });
  });
  return hints;
}

export function WorkbenchView({
  profile,
  setProfile,
  onSelectDemoPreset,
  filters,
  setFilters,
  projects,
  projectsNote,
  sessionProjects,
  eligibility,
  simulation,
  whatIfEnabled,
  whatIfOverrides,
  setWhatIfOverrides,
  evidenceChecks,
  loading,
  onApplyEvaluation,
  onRunSimulation,
  onResetSimulation,
  onRemoveSessionProject,
  onClearSessionProjects,
  onResetProfile,
  onVerifyEvidence,
  onGoToParser,
}: WorkbenchViewProps) {
  const profileFingerprint = useMemo(() => JSON.stringify(profile), [profile]);
  const [lastEvaluatedFingerprint, setLastEvaluatedFingerprint] = useState<string>(profileFingerprint);

  useEffect(() => {
    if (eligibility?.evaluated_at) {
      setLastEvaluatedFingerprint(profileFingerprint);
    }
    // Only sync baseline when a fresh evaluation finishes
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [eligibility?.evaluated_at]);

  const isEnrollmentYearValid =
    Number.isInteger(profile.enrollment_year) &&
    profile.enrollment_year >= 2000 &&
    profile.enrollment_year <= 2100;
  const isProfileDirty = Boolean(
    eligibility && !loading && profileFingerprint !== lastEvaluatedFingerprint
  );

  const profileHints = collectProfileHints(profile);
  const resolvedCollege = useMemo(() => resolveSysuCollege(profile.college), [profile.college]);
  const isCollegeAliasNormalized = Boolean(
    resolvedCollege &&
      profile.college.trim() &&
      resolvedCollege.name !== profile.college.trim()
  );
  const [statusFilter, setStatusFilter] = useState<EligibilityStatus | "ALL">("ALL");
  const [hideNotApplicable, setHideNotApplicable] = useState<boolean>(true);
  const [compareIds, setCompareIds] = useState<string[]>([]);
  const [compareOpen, setCompareOpen] = useState(false);
  const [compareLimitHint, setCompareLimitHint] = useState<string | null>(null);
  const [highlightedProjectId, setHighlightedProjectId] = useState<string | null>(null);
  const [evidenceOpenTokens, setEvidenceOpenTokens] = useState<Record<string, number>>({});
  const limitHintTimerRef = useRef<number | null>(null);
  const highlightTimerRef = useRef<number | null>(null);

  useEffect(() => {
    return () => {
      if (limitHintTimerRef.current) window.clearTimeout(limitHintTimerRef.current);
      if (highlightTimerRef.current) window.clearTimeout(highlightTimerRef.current);
    };
  }, []);

  const updateScore = (index: number, patch: Partial<LanguageScore>) => {
    const next = profile.language_scores.map((lang, i) =>
      i === index ? { ...lang, ...patch } : lang
    );
    setProfile({ ...profile, language_scores: next });
  };

  const updateScoreSub = (index: number, key: string, raw: string) => {
    const num = raw === "" ? null : Number(raw);
    updateScore(index, {
      subscores: {
        ...(profile.language_scores[index]?.subscores ?? {}),
        [key]: Number.isNaN(num as number) ? null : num,
      },
    });
  };

  const addScore = () => {
    if (profile.language_scores.length >= MAX_LANGUAGE_SCORES) return;
    setProfile({
      ...profile,
      language_scores: [
        ...profile.language_scores,
        {
          test_type: "TOEFL",
          total_score: null,
          subscores: {},
          score_valid_until: defaultScoreValidUntil(
            profile.expected_score_release_date,
            "TOEFL"
          ),
          is_estimated: false,
        },
      ],
    });
  };

  const removeScore = (index: number) => {
    if (profile.language_scores.length <= 1) return;
    setProfile({
      ...profile,
      language_scores: profile.language_scores.filter((_, i) => i !== index),
    });
  };

  const primaryLang = profile.language_scores[0] ?? {
    test_type: "IELTS",
    total_score: 6.0,
    subscores: {},
    score_valid_until: null,
    is_estimated: false,
  };

  // What-if language type: follow the override once chosen, otherwise mirror the
  // first (primary) language score in the profile.
  const whatIfLangType =
    whatIfOverrides.language_test_type ?? primaryLang.test_type ?? "IELTS";
  const matchingProfileLang = useMemo(
    () =>
      profile.language_scores.find((s) => s.test_type === whatIfLangType) ??
      (primaryLang.test_type === whatIfLangType ? primaryLang : null),
    [profile.language_scores, primaryLang, whatIfLangType]
  );
  const whatIfRange = LANG_RANGES[whatIfLangType];
  const whatIfLevelOpts = LANG_LEVEL_OPTIONS[whatIfLangType];
  const isIeltsLike = whatIfLangType === "IELTS" || whatIfLangType === "TOEFL";
  const whatIfTotal =
    whatIfOverrides.language_total_score ?? matchingProfileLang?.total_score ?? null;
  const whatIfLevel =
    whatIfOverrides.language_level ?? matchingProfileLang?.level ?? null;

  // All 4 subscores (listening/reading/writing/speaking) synced from overrides or matching profile score (U01-01)
  const whatIfSubscores: Record<string, number | null> = useMemo(() => {
    const out: Record<string, number | null> = {};
    for (const sub of SUBSCORE_FIELDS) {
      const ov = whatIfOverrides.language_subscores?.[sub.k];
      const base = matchingProfileLang?.subscores?.[sub.k] ?? null;
      out[sub.k] = ov !== undefined ? ov : base;
    }
    return out;
  }, [whatIfOverrides.language_subscores, matchingProfileLang]);

  const buildCompleteWhatIfSubscores = (
    patch?: Record<string, number | null>
  ): Record<string, number> | null => {
    if (!isIeltsLike) return null;
    const next: Record<string, number> = {};
    for (const sub of SUBSCORE_FIELDS) {
      const val = patch && sub.k in patch ? patch[sub.k] : whatIfSubscores[sub.k];
      if (val != null && Number.isFinite(val)) {
        next[sub.k] = val;
      }
    }
    return Object.keys(next).length > 0 ? next : null;
  };

  const updateWhatIfSubscore = (subKey: string, val: number | null) => {
    const merged: Record<string, number> = {};
    for (const sub of SUBSCORE_FIELDS) {
      const v = sub.k === subKey ? val : whatIfSubscores[sub.k];
      if (v != null && Number.isFinite(v)) {
        merged[sub.k] = v;
      }
    }
    setWhatIfOverrides({
      ...whatIfOverrides,
      language_test_type: whatIfLangType,
      language_subscores: Object.keys(merged).length > 0 ? merged : null,
    });
  };

  const handleTriggerWhatIf = () => {
    const payload: WhatIfOverrides = {
      ...whatIfOverrides,
      language_test_type: whatIfLangType,
      language_total_score: whatIfLevelOpts ? null : whatIfTotal,
      language_level: whatIfLevelOpts ? whatIfLevel : null,
      language_subscores: isIeltsLike ? buildCompleteWhatIfSubscores() : null,
    };
    onRunSimulation(payload);
  };

  const whatIfTotalHint =
    !whatIfLevelOpts &&
    whatIfTotal != null &&
    whatIfRange &&
    (whatIfTotal < whatIfRange.total[0] || whatIfTotal > whatIfRange.total[1]);

  // The simulator updates the matching language score in place (appending a new
  // one when the override type is absent), so find it by override type instead
  // of assuming it sits at index 0.
  const simulatedLang = (() => {
    if (!simulation) return null;
    const scores = simulation.simulated_profile.language_scores;
    if (scores.length === 0) return null;
    const overrideType = whatIfOverrides.language_test_type;
    if (overrideType) {
      return scores.find((s) => s.test_type === overrideType) ?? scores[0];
    }
    return scores[0];
  })();

  const activeSummary =
    whatIfEnabled && simulation
      ? simulation.after_summary_counts
      : eligibility?.summary_counts;

  // Deterministic relevance sorting (U02-01):
  // ELIGIBLE -> NOT_ELIGIBLE -> NEEDS_VERIFICATION -> NOT_APPLICABLE,
  // with non-historical batches prioritized within the same status.
  const displayResults: Array<{
    result: ProjectEligibilityResult;
    beforeStatus?: EligibilityStatus;
    newlyEligible: boolean;
    resolvedGaps: string[];
  }> = useMemo(() => {
    const raw =
      whatIfEnabled && simulation
        ? simulation.diffs.map((d) => ({
            result: d.after_result,
            beforeStatus: d.before_status,
            newlyEligible: d.newly_eligible,
            resolvedGaps: d.resolved_gaps,
          }))
        : (eligibility?.results ?? []).map((r) => ({
            result: r,
            newlyEligible: false,
            resolvedGaps: [],
          }));
    return raw
      .map((entry, idx) => ({ entry, idx }))
      .sort((a, b) => {
        const rankDiff =
          STATUS_SORT_RANK[a.entry.result.overall_status] -
          STATUS_SORT_RANK[b.entry.result.overall_status];
        if (rankDiff !== 0) return rankDiff;
        const aHist = a.entry.result.is_historical_batch === "是" ? 1 : 0;
        const bHist = b.entry.result.is_historical_batch === "是" ? 1 : 0;
        if (aHist !== bHist) return aHist - bHist;
        if (a.entry.newlyEligible !== b.entry.newlyEligible) {
          return a.entry.newlyEligible ? -1 : 1;
        }
        return a.idx - b.idx;
      })
      .map((x) => x.entry);
  }, [whatIfEnabled, simulation, eligibility]);

  const notApplicableCount = useMemo(
    () => displayResults.filter((d) => d.result.overall_status === "NOT_APPLICABLE").length,
    [displayResults]
  );

  const applicableCount = useMemo(
    () =>
      displayResults.filter((d) => d.result.overall_status !== "NOT_APPLICABLE").length,
    [displayResults]
  );

  const allNotApplicable = displayResults.length > 0 && applicableCount === 0;

  const visibleResults = useMemo(() => {
    if (statusFilter !== "ALL") {
      return displayResults.filter((d) => d.result.overall_status === statusFilter);
    }
    if (hideNotApplicable) {
      return displayResults.filter((d) => d.result.overall_status !== "NOT_APPLICABLE");
    }
    return displayResults;
  }, [displayResults, statusFilter, hideNotApplicable]);

  const hiddenNotApplicableCount =
    statusFilter === "ALL" && hideNotApplicable ? notApplicableCount : 0;

  const handleSelectStatusFilter = (next: EligibilityStatus | "ALL") => {
    if (next === "ALL") {
      setStatusFilter("ALL");
      return;
    }
    setStatusFilter((prev) => (prev === next ? "ALL" : next));
  };

  const projectRecordMap = useMemo(() => {
    const map = new Map<string, ProjectRecord>();
    for (const p of projects) map.set(p.project_id, p);
    for (const p of sessionProjects) map.set(p.project_id, p);
    return map;
  }, [projects, sessionProjects]);

  const displayResultMap = useMemo(() => {
    const map = new Map<string, ProjectEligibilityResult>();
    for (const entry of displayResults) {
      map.set(entry.result.project_id, entry.result);
    }
    return map;
  }, [displayResults]);

  useEffect(() => {
    setCompareIds((prev) => {
      const next = prev.filter((id) => displayResultMap.has(id));
      return next.length === prev.length ? prev : next;
    });
  }, [displayResultMap]);

  const compareItems: CompareProjectEntry[] = useMemo(() => {
    const entries: CompareProjectEntry[] = [];
    for (const id of compareIds) {
      const result = displayResultMap.get(id);
      if (!result) continue;
      entries.push({
        result,
        record: projectRecordMap.get(id),
      });
    }
    return entries;
  }, [compareIds, displayResultMap, projectRecordMap]);

  const handleToggleCompare = (projectId: string) => {
    if (compareIds.includes(projectId)) {
      setCompareIds((prev) => prev.filter((id) => id !== projectId));
      setCompareLimitHint(null);
      return;
    }
    if (compareIds.length >= MAX_COMPARE_PROJECTS) {
      setCompareLimitHint(
        `最多同时对比 ${MAX_COMPARE_PROJECTS} 个项目，请先取消已选项目后再添加。`
      );
      if (limitHintTimerRef.current) window.clearTimeout(limitHintTimerRef.current);
      limitHintTimerRef.current = window.setTimeout(() => {
        setCompareLimitHint(null);
      }, 3600);
      return;
    }
    setCompareLimitHint(null);
    setCompareIds((prev) => [...prev, projectId]);
  };

  const handleRemoveCompare = (projectId: string) => {
    setCompareIds((prev) => prev.filter((id) => id !== projectId));
    setCompareLimitHint(null);
  };

  const handleClearCompare = () => {
    setCompareIds([]);
    setCompareOpen(false);
    setCompareLimitHint(null);
  };

  const handleJumpToEvidence = (projectId: string) => {
    setCompareOpen(false);
    const targetEntry = displayResults.find((d) => d.result.project_id === projectId);
    if (targetEntry) {
      if (statusFilter !== "ALL" && statusFilter !== targetEntry.result.overall_status) {
        setStatusFilter("ALL");
      }
      if (targetEntry.result.overall_status === "NOT_APPLICABLE" && hideNotApplicable) {
        setHideNotApplicable(false);
      }
    }
    setEvidenceOpenTokens((prev) => ({
      ...prev,
      [projectId]: (prev[projectId] ?? 0) + 1,
    }));
    setHighlightedProjectId(projectId);
    if (highlightTimerRef.current) window.clearTimeout(highlightTimerRef.current);
    highlightTimerRef.current = window.setTimeout(() => {
      setHighlightedProjectId((curr) => (curr === projectId ? null : curr));
    }, 2800);
    window.setTimeout(() => {
      const targetEl = document.getElementById(`project-card-${projectId}`);
      targetEl?.scrollIntoView({ behavior: "smooth", block: "start" });
    }, 80);
  };

  return (
    <div className={compareItems.length > 0 ? "pb-24" : ""}>
      <SampleQuickBar
        projectsNote={projectsNote}
        sessionProjects={sessionProjects}
        onRemoveSessionProject={onRemoveSessionProject}
        onClearSessionProjects={onClearSessionProjects}
      />

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        {/* Left Column: Profile + Filters + What-if */}
        <div className="space-y-4 lg:col-span-4">
          {/* Student Profile Form */}
          <section className="surface-card rounded-2xl p-4 sm:p-5">
            <form
              onSubmit={(e) => {
                e.preventDefault();
                if (!loading && isEnrollmentYearValid) {
                  onApplyEvaluation();
                }
              }}
            >
            <div className="mb-3">
              <div className="flex items-center justify-between gap-2">
                <h2 className="flex items-center gap-1.5 whitespace-nowrap text-sm font-semibold text-slate-900">
                  <UserCheck className="h-4 w-4 shrink-0 text-sysu-600" />
                  个人申请档案
                </h2>
                <div className="flex shrink-0 items-center gap-1.5">
                  <span className="whitespace-nowrap rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-medium text-slate-600">
                    脱敏录入
                  </span>
                  {onResetProfile && (
                    <button
                      type="button"
                      disabled={loading}
                      onClick={onResetProfile}
                      title="重置为默认脱敏档案（岭南学院 · 金融学）"
                      className="inline-flex items-center gap-0.5 rounded-full border border-slate-200 bg-white px-2 py-0.5 text-[10px] font-medium text-slate-600 hover:border-sysu-400 hover:text-sysu-700 disabled:opacity-50"
                    >
                      <RotateCcw className="h-2.5 w-2.5" />
                      重置
                    </button>
                  )}
                </div>
              </div>
              <p className="mt-0.5 text-[11px] text-slate-500">
                仅用于本地核验，不收集真实姓名、学号或 NetID
              </p>
            </div>

            <div className="grid grid-cols-2 gap-2.5 text-xs">
              <div>
                <label className="mb-1 block font-medium text-slate-600">所属学院</label>
                <input
                  type="text"
                  placeholder="请输入学院名称，如 岭南学院 / 旅游学院"
                  value={profile.college}
                  onChange={(e) => setProfile({ ...profile, college: e.target.value })}
                  className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 focus:border-sysu-600 focus:outline-none"
                />
              </div>
              <div>
                <label className="mb-1 block font-medium text-slate-600">专业</label>
                <input
                  type="text"
                  placeholder="请输入专业名称，如 金融学 / 旅游管理"
                  value={profile.major}
                  onChange={(e) => setProfile({ ...profile, major: e.target.value })}
                  className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 focus:border-sysu-600 focus:outline-none"
                />
              </div>

              {isCollegeAliasNormalized && resolvedCollege && (
                <div className="col-span-2 rounded-lg border border-emerald-200 bg-emerald-50/70 px-2.5 py-1.5 text-[11px] font-medium text-emerald-800">
                  已自动识别中大院系别称：「{profile.college.trim()}」→「{resolvedCollege.name}」
                </div>
              )}

              <div>
                <label className="mb-1 block font-medium text-slate-600">年级</label>
                <select
                  value={profile.grade}
                  onChange={(e) => {
                    const nextGrade = e.target.value;
                    const mappedYear = computeEnrollmentYearForGrade(nextGrade);
                    setProfile({
                      ...profile,
                      grade: nextGrade,
                      ...(mappedYear != null ? { enrollment_year: mappedYear } : {}),
                    });
                  }}
                  className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 focus:border-sysu-600 focus:outline-none"
                >
                  <option value="大一">大一</option>
                  <option value="大二">大二</option>
                  <option value="大三">大三</option>
                  <option value="大四">大四</option>
                </select>
              </div>
              <div>
                <label className="mb-1 block font-medium text-slate-600">入学年份</label>
                <input
                  type="number"
                  min={2000}
                  max={2100}
                  step={1}
                  value={Number.isFinite(profile.enrollment_year) ? profile.enrollment_year : ""}
                  onChange={(e) =>
                    setProfile({
                      ...profile,
                      enrollment_year:
                        e.target.value === "" ? NaN : Number(e.target.value),
                    })
                  }
                  className={`w-full rounded-lg border px-2.5 py-1.5 focus:border-sysu-600 focus:outline-none ${
                    !Number.isInteger(profile.enrollment_year) ||
                    profile.enrollment_year < 2000 ||
                    profile.enrollment_year > 2100
                      ? "border-amber-400 bg-amber-50/50"
                      : "border-slate-300"
                  }`}
                />
              </div>

              <div>
                <label className="mb-1 block font-medium text-slate-600">当前 GPA</label>
                <input
                  type="number"
                  step="0.05"
                  min="0"
                  max="100"
                  value={profile.gpa ?? ""}
                  onChange={(e) =>
                    setProfile({
                      ...profile,
                      gpa: e.target.value === "" ? null : Number(e.target.value),
                    })
                  }
                  className={`w-full rounded-lg border px-2.5 py-1.5 focus:border-sysu-600 focus:outline-none ${
                    profile.gpa != null && profile.gpa > profile.gpa_scale
                      ? "border-amber-400 bg-amber-50/50"
                      : "border-slate-300"
                  }`}
                />
              </div>
              <div>
                <label className="mb-1 block font-medium text-slate-600">GPA 分制</label>
                <select
                  value={profile.gpa_scale}
                  onChange={(e) => setProfile({ ...profile, gpa_scale: Number(e.target.value) })}
                  className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 focus:border-sysu-600 focus:outline-none"
                >
                  <option value={4.0}>4.0 分制</option>
                  <option value={5.0}>5.0 分制（与 4.0 制不直接换算）</option>
                  <option value={100.0}>百分制（与 4.0 制不直接换算）</option>
                </select>
              </div>

              <div className="col-span-2">
                {(() => {
                  const parsedTerm = parseTargetTerm(profile.target_term);
                  const yearNum = Number(parsedTerm.year);
                  const yearValid =
                    parsedTerm.year.length === 4 &&
                    Number.isInteger(yearNum) &&
                    yearNum >= 2000 &&
                    yearNum <= 2100;
                  return (
                    <>
                      <div className="mb-1 flex items-center justify-between">
                        <label className="font-medium text-slate-600">目标交换学期</label>
                        <span className="font-mono text-[11px] font-medium text-sysu-700 tabular-nums">
                          {parsedTerm.year || "----"}
                          {parsedTerm.season}
                        </span>
                      </div>
                      <div className="grid grid-cols-12 gap-2">
                        <input
                          type="number"
                          aria-label="目标交换年份"
                          min={2000}
                          max={2100}
                          step={1}
                          placeholder="如 2026"
                          value={parsedTerm.year}
                          onChange={(e) => {
                            const nextYear = e.target.value.replace(/[^0-9]/g, "").slice(0, 4);
                            setProfile({
                              ...profile,
                              target_term: `${nextYear}${parsedTerm.season}`,
                            });
                          }}
                          className={`col-span-6 rounded-lg border px-2.5 py-1.5 tabular-nums focus:border-sysu-600 focus:outline-none ${
                            !yearValid
                              ? "border-amber-400 bg-amber-50/50"
                              : "border-slate-300 bg-white"
                          }`}
                        />
                        <div
                          role="group"
                          aria-label="目标交换季节"
                          className="col-span-6 grid grid-cols-2 gap-0.5 rounded-lg bg-slate-100/90 p-0.5 ring-1 ring-inset ring-slate-900/[0.06]"
                        >
                          {(["春", "秋"] as const).map((season) => {
                            const active = parsedTerm.season === season;
                            return (
                              <button
                                key={season}
                                type="button"
                                aria-pressed={active}
                                onClick={() =>
                                  setProfile({
                                    ...profile,
                                    target_term: `${parsedTerm.year}${season}`,
                                  })
                                }
                                className={`rounded-md py-1 text-xs font-semibold ${
                                  active
                                    ? "bg-white text-sysu-800 shadow-[0_1px_2px_rgba(15,23,42,0.08),0_0_0_1px_rgba(15,23,42,0.05)]"
                                    : "text-slate-600 hover:text-slate-900"
                                }`}
                              >
                                {season}季
                              </button>
                            );
                          })}
                        </div>
                      </div>
                    </>
                  );
                })()}
              </div>

              <div>
                <label className="mb-1 block font-medium text-slate-600">预计考试日</label>
                <input
                  type="date"
                  value={profile.expected_exam_date ?? ""}
                  onChange={(e) =>
                    setProfile({ ...profile, expected_exam_date: e.target.value || null })
                  }
                  className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 focus:border-sysu-600 focus:outline-none"
                />
              </div>
              <div>
                <label className="mb-1 block font-medium text-slate-600">预计出分日</label>
                <input
                  type="date"
                  value={profile.expected_score_release_date ?? ""}
                  onChange={(e) => {
                    const nextRelease = e.target.value || null;
                    const prevDefault = addYearsToIsoDate(profile.expected_score_release_date, 2);
                    const nextDefault = addYearsToIsoDate(nextRelease, 2);
                    const nextScores = profile.language_scores.map((item) => {
                      if (!hasTwoYearValidity(item.test_type)) return item;
                      if (!item.score_valid_until || item.score_valid_until === prevDefault) {
                        return { ...item, score_valid_until: nextDefault };
                      }
                      return item;
                    });
                    setProfile({
                      ...profile,
                      expected_score_release_date: nextRelease,
                      language_scores: nextScores,
                    });
                  }}
                  className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 focus:border-sysu-600 focus:outline-none"
                />
              </div>
            </div>

            {/* Multi-entry language scores (any one can satisfy a project's requirement) */}
            <div className="mt-3">
              <div className="mb-1.5 flex items-center justify-between">
                <label className="text-xs font-medium text-slate-600">
                  外语成绩（可多条，任一条满足即可）
                </label>
                <span className="text-[11px] text-slate-400">
                  {profile.language_scores.length}/{MAX_LANGUAGE_SCORES}
                </span>
              </div>
              <div className="space-y-2">
                {profile.language_scores.map((lang, index) => {
                  const range = LANG_RANGES[lang.test_type];
                  const levelOptions = LANG_LEVEL_OPTIONS[lang.test_type];
                  const showSubscores = lang.test_type === "IELTS" || lang.test_type === "TOEFL";
                  return (
                    <div key={index} className="rounded-lg border border-slate-200 bg-slate-50/60 p-2.5">
                      <div className="flex items-center gap-1.5">
                        <select
                          value={lang.test_type}
                          onChange={(e) => {
                            const nextType = e.target.value;
                            const nextLevelOpts = LANG_LEVEL_OPTIONS[nextType];
                            const prevAutoValid = defaultScoreValidUntil(
                              profile.expected_score_release_date,
                              lang.test_type
                            );
                            const nextAutoValid = defaultScoreValidUntil(
                              profile.expected_score_release_date,
                              nextType
                            );
                            const nextValidUntil =
                              !lang.score_valid_until || lang.score_valid_until === prevAutoValid
                                ? nextAutoValid
                                : lang.score_valid_until;
                            if (nextLevelOpts) {
                              updateScore(index, {
                                test_type: nextType,
                                total_score: null,
                                level: nextLevelOpts[1]?.value ?? nextLevelOpts[0]?.value ?? null,
                                subscores: {},
                                score_valid_until: nextValidUntil,
                              });
                            } else {
                              updateScore(index, {
                                test_type: nextType,
                                level: null,
                                subscores:
                                  nextType === "IELTS" || nextType === "TOEFL" ? lang.subscores : {},
                                score_valid_until: nextValidUntil,
                              });
                            }
                          }}
                          className="w-full flex-1 rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-xs focus:border-sysu-600 focus:outline-none"
                        >
                          {LANG_OPTIONS.map((opt) => (
                            <option key={opt.value} value={opt.value}>
                              {opt.label}
                            </option>
                          ))}
                        </select>
                        <button
                          type="button"
                          onClick={() => removeScore(index)}
                          disabled={profile.language_scores.length <= 1}
                          title={
                            profile.language_scores.length <= 1
                              ? "至少保留一条外语成绩"
                              : "删除该条外语成绩"
                          }
                          className="rounded-md border border-slate-300 bg-white p-1.5 text-slate-500 transition hover:border-rose-300 hover:bg-rose-50 hover:text-rose-600 disabled:cursor-not-allowed disabled:opacity-40"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      </div>

                      <div className="mt-1.5 grid grid-cols-2 gap-1.5">
                        <div>
                          {levelOptions ? (
                            <>
                              <label className="mb-0.5 block text-[11px] text-slate-500">
                                考试等级
                              </label>
                              <select
                                value={lang.level ?? ""}
                                onChange={(e) =>
                                  updateScore(index, {
                                    level: e.target.value || null,
                                    total_score: null,
                                  })
                                }
                                className="w-full rounded border border-slate-300 bg-white px-2 py-1 text-xs focus:border-sysu-600 focus:outline-none"
                              >
                                <option value="">请选择等级</option>
                                {levelOptions.map((lv) => (
                                  <option key={lv.value} value={lv.value}>
                                    {lv.label}
                                  </option>
                                ))}
                              </select>
                            </>
                          ) : (
                            <>
                              <label className="mb-0.5 block text-[11px] text-slate-500">总分</label>
                              <input
                                type="number"
                                step="0.5"
                                min={0}
                                max={range?.total[1] ?? 999}
                                value={lang.total_score ?? ""}
                                onChange={(e) =>
                                  updateScore(index, {
                                    total_score:
                                      e.target.value === "" ? null : Number(e.target.value),
                                  })
                                }
                                className={`w-full rounded border px-2 py-1 text-xs focus:border-sysu-600 focus:outline-none ${
                                  lang.total_score != null &&
                                  range &&
                                  (lang.total_score < range.total[0] ||
                                    lang.total_score > range.total[1])
                                    ? "border-amber-400 bg-amber-50/60"
                                    : "border-slate-300 bg-white"
                                }`}
                              />
                            </>
                          )}
                        </div>
                        <div>
                          <label className="mb-0.5 block text-[11px] text-slate-500">
                            成绩有效期
                          </label>
                          <input
                            type="date"
                            title="默认按预计出分日后两年自动计算，可手动修改"
                            value={lang.score_valid_until ?? ""}
                            onChange={(e) =>
                              updateScore(index, { score_valid_until: e.target.value || null })
                            }
                            className="w-full rounded border border-slate-300 bg-white px-2 py-1 text-xs focus:border-sysu-600 focus:outline-none"
                          />
                        </div>
                      </div>

                      {showSubscores && (
                        <div className="mt-1.5 grid grid-cols-4 gap-1.5">
                          {SUBSCORE_FIELDS.map((sub) => (
                            <div key={sub.k}>
                              <label className="mb-0.5 block text-[11px] text-slate-500">
                                {sub.label}
                              </label>
                              <input
                                type="number"
                                step="0.5"
                                min={0}
                                max={range?.sub[1] ?? 999}
                                value={lang.subscores[sub.k] ?? ""}
                                onChange={(e) => updateScoreSub(index, sub.k, e.target.value)}
                                className={`w-full rounded border px-2 py-1 text-xs focus:border-sysu-600 focus:outline-none ${
                                  lang.subscores[sub.k] != null &&
                                  range &&
                                  (lang.subscores[sub.k]! < range.sub[0] ||
                                    lang.subscores[sub.k]! > range.sub[1])
                                    ? "border-amber-400 bg-amber-50/60"
                                    : "border-slate-300 bg-white"
                                }`}
                              />
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
              <button
                type="button"
                onClick={addScore}
                disabled={profile.language_scores.length >= MAX_LANGUAGE_SCORES}
                className="mt-2 inline-flex items-center gap-1 rounded-lg border border-dashed border-slate-300 bg-white px-2.5 py-1.5 text-[11px] font-medium text-slate-600 transition hover:border-sysu-600 hover:bg-sysu-50 hover:text-sysu-700 disabled:cursor-not-allowed disabled:opacity-50"
              >
                <Plus className="h-3.5 w-3.5" />
                添加外语成绩（如备选 TOEFL / CET-6）
              </button>
            </div>

            {profileHints.length > 0 && (
              <div className="mt-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-[11px] leading-relaxed text-amber-900">
                <div className="mb-1 font-semibold">
                  录入提醒（仍可继续核验，系统会按规则复核）：
                </div>
                <ul className="list-disc space-y-0.5 pl-4">
                  {profileHints.map((hint, idx) => (
                    <li key={idx}>{hint}</li>
                  ))}
                </ul>
              </div>
            )}

            {isProfileDirty && (
              <div className="mt-3 flex items-center gap-2 rounded-lg border border-amber-300/90 bg-amber-50/90 px-3 py-1.5 text-[11px] font-medium text-amber-900">
                <span className="h-2 w-2 shrink-0 animate-pulse rounded-full bg-amber-500" />
                <span>个人档案已修改，点击下方按钮或按回车键刷新四态核验结果</span>
              </div>
            )}

            <button
              type="submit"
              disabled={loading || !isEnrollmentYearValid}
              title={
                !isEnrollmentYearValid
                  ? "请先填写合法的 4 位入学年份（2000–2100）"
                  : undefined
              }
              className={`mt-3.5 inline-flex w-full items-center justify-center gap-1.5 rounded-xl px-3.5 py-2.5 text-xs font-semibold text-white shadow-sm transition disabled:cursor-not-allowed disabled:opacity-55 ${
                isProfileDirty
                  ? "bg-sysu-700 ring-2 ring-amber-400/75 hover:bg-sysu-800"
                  : "bg-sysu-600 hover:bg-sysu-700"
              }`}
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
              {isProfileDirty ? "档案已改动 · 点击重新核验" : "开始资格核验"}
            </button>
            </form>
          </section>

          {/* What-if Scenario Simulator */}
          <section className="surface-card rounded-2xl bg-gradient-to-b from-indigo-50/55 via-white to-white p-4 ring-1 ring-indigo-200/70 sm:p-5">
            <div className="mb-2 flex items-center justify-between">
              <h2 className="flex items-center gap-1.5 text-sm font-semibold text-indigo-950">
                <FlaskConical className="h-4 w-4 text-indigo-600" />
                What-if 情景模拟
              </h2>
              {whatIfEnabled && (
                <span className="rounded-full bg-indigo-600 px-2 py-0.5 text-[10px] font-semibold text-white">
                  模拟生效中
                </span>
              )}
            </div>
            <p className="mb-3 text-xs text-slate-600">
              调高假设 GPA、外语成绩或提前出分日，立刻看看能新解锁哪些项目。
            </p>

            <div className="space-y-3 text-xs">
              <div>
                <div className="mb-1 flex justify-between">
                  <span className="font-medium text-slate-700">假设 GPA（4.0 制）</span>
                  <span className="font-semibold text-indigo-700">
                    {(whatIfOverrides.gpa ?? profile.gpa ?? 3.2).toFixed(2)}
                  </span>
                </div>
                <input
                  type="range"
                  min={2.5}
                  max={4.0}
                  step={0.05}
                  value={whatIfOverrides.gpa ?? profile.gpa ?? 3.2}
                  onChange={(e) =>
                    setWhatIfOverrides({
                      ...whatIfOverrides,
                      gpa: Number(e.target.value),
                    })
                  }
                  className="w-full accent-indigo-600"
                />
              </div>

              <div>
                <label className="mb-1 block font-medium text-slate-700">
                  假设外语考试类型
                </label>
                <select
                  value={whatIfLangType}
                  onChange={(e) => {
                    const nextType = e.target.value;
                    const nextLevelOpts = LANG_LEVEL_OPTIONS[nextType];
                    setWhatIfOverrides({
                      ...whatIfOverrides,
                      language_test_type: nextType,
                      language_total_score: null,
                      language_level: nextLevelOpts
                        ? (nextLevelOpts[1]?.value ?? nextLevelOpts[0]?.value ?? null)
                        : null,
                      language_subscores: null,
                    });
                  }}
                  className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 focus:border-indigo-600 focus:outline-none"
                >
                  {LANG_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <div className="mb-1 flex justify-between">
                  <span className="font-medium text-slate-700">
                    假设{langLabel(whatIfLangType)}
                    {whatIfLevelOpts ? "等级" : "总分"}
                  </span>
                  <span className="font-semibold text-indigo-700">
                    {whatIfLevelOpts ? (whatIfLevel ?? "未选") : (whatIfTotal ?? "未填")}
                  </span>
                </div>
                {whatIfLevelOpts ? (
                  <select
                    value={whatIfLevel ?? ""}
                    onChange={(e) =>
                      setWhatIfOverrides({
                        ...whatIfOverrides,
                        language_test_type: whatIfLangType,
                        language_total_score: null,
                        language_level: e.target.value || null,
                      })
                    }
                    className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 focus:border-indigo-600 focus:outline-none"
                  >
                    <option value="">请选择等级</option>
                    {whatIfLevelOpts.map((lv) => (
                      <option key={lv.value} value={lv.value}>
                        {lv.label}
                      </option>
                    ))}
                  </select>
                ) : isIeltsLike ? (
                  <input
                    type="range"
                    min={whatIfLangType === "IELTS" ? 5.0 : 40}
                    max={whatIfLangType === "IELTS" ? 8.5 : 120}
                    step={whatIfLangType === "IELTS" ? 0.5 : 1}
                    value={whatIfTotal ?? (whatIfLangType === "IELTS" ? 6.0 : 90)}
                    onChange={(e) =>
                      setWhatIfOverrides({
                        ...whatIfOverrides,
                        language_test_type: whatIfLangType,
                        language_total_score: Number(e.target.value),
                      })
                    }
                    className="w-full accent-indigo-600"
                  />
                ) : (
                  <input
                    type="number"
                    min={0}
                    max={whatIfRange?.total[1] ?? 999}
                    step={1}
                    value={whatIfTotal ?? ""}
                    onChange={(e) =>
                      setWhatIfOverrides({
                        ...whatIfOverrides,
                        language_test_type: whatIfLangType,
                        language_total_score: e.target.value === "" ? null : Number(e.target.value),
                      })
                    }
                    className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 focus:border-indigo-600 focus:outline-none"
                  />
                )}
                {whatIfTotalHint && whatIfRange && (
                  <p className="mt-1 text-[11px] text-amber-700">
                    提示：{langLabel(whatIfLangType)} 总分常规范围为 {whatIfRange.total[0]}–
                    {whatIfRange.total[1]}，超出范围可能影响核验结论。
                  </p>
                )}
              </div>

              {isIeltsLike && (
                <div className="rounded-xl border border-indigo-100 bg-white/80 p-2.5">
                  <div className="mb-2 flex items-center justify-between">
                    <span className="font-medium text-slate-700">
                      假设{langLabel(whatIfLangType)}听说读写四项小分
                    </span>
                    <span className="text-[10px] text-slate-400">
                      {whatIfLangType === "IELTS" ? "范围 0–9（步长 0.5）" : "范围 0–30（步长 1）"}
                    </span>
                  </div>
                  <div className="grid grid-cols-2 gap-2.5">
                    {SUBSCORE_FIELDS.map((sub) => {
                      const val = whatIfSubscores[sub.k];
                      const minVal = whatIfLangType === "IELTS" ? 4.0 : 10;
                      const maxVal = whatIfLangType === "IELTS" ? 9.0 : 30;
                      const stepVal = whatIfLangType === "IELTS" ? 0.5 : 1;
                      const fallbackSlider = whatIfLangType === "IELTS" ? 6.0 : 22;
                      return (
                        <div key={sub.k} className="space-y-1">
                          <div className="flex items-center justify-between gap-1">
                            <label
                              htmlFor={`whatif-sub-${sub.k}`}
                              className="text-[11px] font-medium text-slate-600"
                            >
                              {sub.label}
                            </label>
                            <input
                              id={`whatif-sub-${sub.k}`}
                              type="number"
                              min={0}
                              max={maxVal}
                              step={stepVal}
                              placeholder="未填"
                              value={val ?? ""}
                              onChange={(e) =>
                                updateWhatIfSubscore(
                                  sub.k,
                                  e.target.value === "" ? null : Number(e.target.value)
                                )
                              }
                              className="w-14 rounded border border-slate-300 bg-white px-1.5 py-0.5 text-right text-[11px] font-semibold text-indigo-700 tabular-nums focus:border-indigo-600 focus:outline-none"
                            />
                          </div>
                          <input
                            type="range"
                            aria-label={`假设${langLabel(whatIfLangType)}${sub.label}小分`}
                            min={minVal}
                            max={maxVal}
                            step={stepVal}
                            value={val ?? fallbackSlider}
                            onChange={(e) => updateWhatIfSubscore(sub.k, Number(e.target.value))}
                            className="w-full accent-indigo-600"
                          />
                        </div>
                      );
                    })}
                  </div>
                </div>
              )}

              <div>
                <label className="mb-1 block font-medium text-slate-700">假设预计出分日</label>
                <input
                  type="date"
                  value={
                    whatIfOverrides.expected_score_release_date ??
                    profile.expected_score_release_date ??
                    ""
                  }
                  onChange={(e) =>
                    setWhatIfOverrides({
                      ...whatIfOverrides,
                      expected_score_release_date: e.target.value || null,
                    })
                  }
                  className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 focus:border-indigo-600 focus:outline-none"
                />
              </div>
            </div>

            <div className="mt-3.5 flex gap-2">
              <button
                type="button"
                onClick={handleTriggerWhatIf}
                disabled={loading}
                className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-60"
              >
                <SlidersHorizontal className="h-3.5 w-3.5" />
                执行 What-if 模拟
              </button>
              {whatIfEnabled && (
                <button
                  type="button"
                  onClick={onResetSimulation}
                  className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
                >
                  <RotateCcw className="h-3.5 w-3.5" />
                  还原
                </button>
              )}
            </div>
          </section>

          {/* Project Filters */}
          <section className="surface-card rounded-2xl p-4 sm:p-5">
            <h2 className="mb-3 flex items-center gap-1.5 text-sm font-semibold text-slate-900">
              <Filter className="h-4 w-4 text-sysu-600" />
              项目库筛选
            </h2>
            <div className="grid grid-cols-2 gap-2.5 text-xs">
              <div>
                <label className="mb-1 block text-slate-600">国家/地区</label>
                <input
                  type="text"
                  placeholder="如 欧洲 / 德国 / 日本 / 澳门"
                  value={filters.region}
                  onChange={(e) => setFilters({ ...filters, region: e.target.value })}
                  className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 focus:border-sysu-600 focus:outline-none"
                />
              </div>
              <div>
                <label className="mb-1 block text-slate-600">项目层级</label>
                <select
                  value={filters.projectType}
                  onChange={(e) => setFilters({ ...filters, projectType: e.target.value })}
                  className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 focus:border-sysu-600 focus:outline-none"
                >
                  <option value="">全部</option>
                  <option value="校级">校级</option>
                  <option value="院级">院级</option>
                </select>
              </div>
              <div>
                <label className="mb-1 block text-slate-600">申请状态</label>
                <select
                  value={filters.applicationStatus}
                  onChange={(e) => setFilters({ ...filters, applicationStatus: e.target.value })}
                  className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 focus:border-sysu-600 focus:outline-none"
                >
                  <option value="">全部</option>
                  <option value="开放">开放</option>
                  <option value="截止">截止</option>
                  <option value="尚未开放">尚未开放</option>
                  <option value="状态待核实">状态待核实</option>
                </select>
              </div>
              <div>
                <label className="mb-1 block text-slate-600">历史批次</label>
                <select
                  value={filters.isHistoricalBatch}
                  onChange={(e) => setFilters({ ...filters, isHistoricalBatch: e.target.value })}
                  className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 focus:border-sysu-600 focus:outline-none"
                >
                  <option value="">全部</option>
                  <option value="否">仅看当期批次</option>
                  <option value="是">仅看历史批次</option>
                </select>
              </div>
              <div className="col-span-2">
                <label className="mb-1 block text-slate-600">关键词搜索</label>
                <input
                  type="text"
                  placeholder="如 哥本哈根 / 博科尼 / 立教 / 项目编号"
                  value={filters.keyword}
                  onChange={(e) => setFilters({ ...filters, keyword: e.target.value })}
                  className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 focus:border-sysu-600 focus:outline-none"
                />
                <p className="mt-0.5 text-[11px] text-slate-400">
                  支持院校 / 项目名 / 备注关键词模糊匹配
                </p>
              </div>
            </div>
            <button
              type="button"
              onClick={onApplyEvaluation}
              disabled={loading}
              className="mt-3 w-full rounded-lg border border-slate-300 bg-slate-50 py-1.5 text-xs font-medium text-slate-700 hover:border-sysu-600 hover:bg-sysu-50 hover:text-sysu-700"
            >
              应用筛选条件
            </button>
          </section>
        </div>

        {/* Right Column: KPI Summary + 4-State Project Cards */}
        <div className="space-y-4 lg:col-span-8">
          {/* Clickable 4-state Summary Strip (U01-04, U02-02) */}
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            {SUMMARY_ITEMS.map((item) => {
              const selected = statusFilter === item.key;
              const count = activeSummary?.[item.key] ?? 0;
              return (
                <button
                  key={item.key}
                  type="button"
                  aria-pressed={selected}
                  onClick={() => handleSelectStatusFilter(item.key)}
                  title={
                    selected
                      ? `点击取消「${item.label}」筛选，返回默认视图`
                      : `点击仅筛选查看「${item.label}」项目（共 ${count} 项）`
                  }
                  className={`surface-card surface-card-interactive relative cursor-pointer overflow-hidden rounded-2xl px-4 py-3.5 text-left transition-colors ${
                    selected
                      ? `${item.selectedRing} ${item.selectedBg}`
                      : "hover:border-slate-300"
                  }`}
                >
                  <div className={`absolute inset-x-0 top-0 h-[3px] ${item.accentBar}`} />
                  <div className="flex items-center justify-between gap-1 text-xs font-medium text-slate-600">
                    <span className="inline-flex items-center gap-1.5">
                      <span className={`h-2 w-2 rounded-full ${item.dot}`} />
                      <span>{item.label}</span>
                    </span>
                    {selected ? (
                      <span className="rounded-full bg-white/90 px-1.5 py-0.5 text-[10px] font-semibold text-slate-700 shadow-sm">
                        筛选中
                      </span>
                    ) : (
                      <span className="text-[10px] text-slate-400">点击筛选</span>
                    )}
                  </div>
                  <div
                    className={`mt-1.5 text-[26px] font-bold leading-none tracking-tight tabular-nums ${item.countClass}`}
                  >
                    {count}
                  </div>
                </button>
              );
            })}
          </div>

          {/* 4-State Quick Filter Pill Bar & Hide NOT_APPLICABLE Toggle (U01-04, U02-02) */}
          <div className="surface-card flex flex-wrap items-center justify-between gap-2.5 rounded-2xl px-3.5 py-2.5 text-xs">
            <div className="flex flex-wrap items-center gap-1.5">
              <button
                type="button"
                aria-pressed={statusFilter === "ALL"}
                onClick={() => setStatusFilter("ALL")}
                className={`rounded-full border px-2.5 py-1 text-[11px] font-semibold transition-colors ${
                  statusFilter === "ALL"
                    ? "border-sysu-700 bg-sysu-700 text-white"
                    : "border-slate-200 bg-white text-slate-600 hover:border-slate-300 hover:text-slate-900"
                }`}
              >
                全部（{displayResults.length}）
              </button>
              {SUMMARY_ITEMS.map((item) => {
                const selected = statusFilter === item.key;
                const count = activeSummary?.[item.key] ?? 0;
                return (
                  <button
                    key={item.key}
                    type="button"
                    aria-pressed={selected}
                    onClick={() => handleSelectStatusFilter(item.key)}
                    className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px] font-semibold transition-colors ${
                      selected
                        ? item.pillActive
                        : "border-slate-200 bg-white text-slate-600 hover:border-slate-300 hover:text-slate-900"
                    }`}
                  >
                    <span
                      className={`h-1.5 w-1.5 rounded-full ${
                        selected ? "bg-white" : item.dot
                      }`}
                    />
                    {item.label}（{count}）
                  </button>
                );
              })}
            </div>

            <div className="flex flex-wrap items-center gap-2">
              {statusFilter !== "ALL" && (
                <button
                  type="button"
                  onClick={() => setStatusFilter("ALL")}
                  className="inline-flex items-center gap-1 rounded-lg border border-sysu-600/30 bg-sysu-50 px-2 py-1 text-[11px] font-semibold text-sysu-800 hover:bg-sysu-100"
                >
                  查看全部
                </button>
              )}
              {statusFilter !== "NOT_APPLICABLE" && notApplicableCount > 0 && (
                <button
                  type="button"
                  aria-pressed={hideNotApplicable}
                  onClick={() => setHideNotApplicable((prev) => !prev)}
                  className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-[11px] font-medium transition-colors ${
                    hideNotApplicable
                      ? "border-slate-300 bg-slate-100 text-slate-700 hover:bg-slate-200/70"
                      : "border-sysu-600/30 bg-sysu-50/70 text-sysu-800 hover:bg-sysu-100/70"
                  }`}
                >
                  {hideNotApplicable ? (
                    <>
                      <EyeOff className="h-3.5 w-3.5 text-slate-500" />
                      已隐藏不适用（{notApplicableCount}）
                    </>
                  ) : (
                    <>
                      <Eye className="h-3.5 w-3.5 text-sysu-600" />
                      显示全部含不适用
                    </>
                  )}
                </button>
              )}
            </div>
          </div>

          {/* Active What-if Diff Banner */}
          {whatIfEnabled && simulation && (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-indigo-300 bg-indigo-50 px-4 py-3 text-xs text-indigo-950">
              <div className="flex items-center gap-2">
                <Sparkles className="h-4 w-4 shrink-0 text-indigo-600" />
                <span>
                  <strong>What-if 模拟结果：</strong>
                  在假设 GPA {simulation.simulated_profile.gpa?.toFixed(2)} /{" "}
                  {langLabel(simulatedLang?.test_type ?? "")}{" "}
                  {simulatedLang?.level ?? simulatedLang?.total_score ?? "-"}
                  {(() => {
                    const subs = Object.entries(simulatedLang?.subscores ?? {}).filter(
                      ([, v]) => v != null
                    );
                    if (subs.length === 0) return null;
                    return `（${subs
                      .map(([k, v]) => `${SUBSCORE_SHORT_LABEL[k] ?? k} ${v}`)
                      .join(" / ")}）`;
                  })()}
                  下，共有{" "}
                  <strong className="text-emerald-700">
                    {simulation.newly_eligible_ids.length}
                  </strong>{" "}
                  个项目<strong>新增满足条件</strong>。
                </span>
              </div>
              <button
                type="button"
                onClick={onResetSimulation}
                className="rounded-md bg-white px-2.5 py-1 font-medium text-indigo-700 shadow-sm hover:bg-indigo-100"
              >
                退出模拟
              </button>
            </div>
          )}

          {/* Multi-project compare limit alert */}
          {compareLimitHint && (
            <div className="no-print flex items-center justify-between gap-2 rounded-xl border border-amber-300 bg-amber-50 px-4 py-2.5 text-xs font-medium text-amber-900">
              <span>{compareLimitHint}</span>
              <button
                type="button"
                onClick={() => setCompareLimitHint(null)}
                className="rounded p-0.5 text-amber-700 hover:bg-amber-100"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          )}

          {/* All-NOT_APPLICABLE Empty-State Guidance Banner (Module D) */}
          {allNotApplicable && (
            <div className="surface-card rounded-2xl border border-amber-300/90 bg-gradient-to-r from-amber-50/90 via-white to-sysu-50/60 p-4 text-xs">
              <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
                <div className="flex items-start gap-2.5">
                  <Info className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
                  <div className="space-y-1">
                    <div className="text-sm font-semibold text-slate-900">
                      当前筛选结果全部为「不适用」（共 {notApplicableCount} 条）
                    </div>
                    <p className="leading-relaxed text-slate-600">
                      当前内置项目库主要覆盖<strong>岭南学院</strong>（2022–2024 级）与
                      <strong>旅游学院</strong>的既有批次，因此暂未匹配到您当前学院或届别的项目。
                      您可以前往「新通知 AI 解析与复核」拉取教务系统最新通知，或上传本院通知加入本次比对。
                    </p>
                  </div>
                </div>
                <div className="flex shrink-0 flex-wrap items-center gap-2 sm:flex-col sm:items-end">
                  <button
                    type="button"
                    onClick={onGoToParser}
                    className="inline-flex items-center gap-1.5 whitespace-nowrap rounded-lg bg-sysu-600 px-3.5 py-2 text-xs font-semibold text-white shadow-sm hover:bg-sysu-700"
                  >
                    <FileSearch className="h-3.5 w-3.5" />
                    去拉取教务通知 / 上传本院新通知
                  </button>
                  <button
                    type="button"
                    onClick={() => onSelectDemoPreset(DEMO_PROFILE_PRESETS[0].id)}
                    className="inline-flex items-center gap-1 whitespace-nowrap rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-[11px] font-medium text-slate-700 hover:border-sysu-600 hover:text-sysu-700"
                  >
                    试用「旅游学院大三」示例档案
                  </button>
                </div>
              </div>
            </div>
          )}

          {/* Eligibility Result Cards */}
          {displayResults.length === 0 ? (
            <div className="rounded-xl border border-dashed border-slate-300 bg-white p-10 text-center text-sm text-slate-500">
              当前筛选条件下暂无项目记录，请调整筛选条件或点击顶部“一键填入样例档案 & 样例通知”。
            </div>
          ) : visibleResults.length === 0 ? (
            <div className="surface-card rounded-2xl border border-dashed border-slate-300 p-8 text-center text-xs text-slate-600">
              {hiddenNotApplicableCount > 0 ? (
                <div className="space-y-3">
                  <p className="text-sm font-semibold text-slate-800">
                    已默认折叠 {hiddenNotApplicableCount} 条「不适用」项目卡片
                  </p>
                  <p className="text-slate-500">
                    可点击下方展开查看各条目的学院/届别不适用原因，或直接点击上方按钮前往视图 2 录入本院最新通知。
                  </p>
                  <div className="flex flex-wrap items-center justify-center gap-2">
                    <button
                      type="button"
                      onClick={() => setHideNotApplicable(false)}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-sysu-600/40 bg-sysu-50 px-3.5 py-1.5 text-xs font-semibold text-sysu-800 hover:bg-sysu-100"
                    >
                      <Eye className="h-3.5 w-3.5" />
                      展开查看 {hiddenNotApplicableCount} 条不适用项目
                    </button>
                    <button
                      type="button"
                      onClick={onGoToParser}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-sysu-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-sysu-700"
                    >
                      <FileSearch className="h-3.5 w-3.5" />
                      前往视图 2 录入新通知
                    </button>
                  </div>
                </div>
              ) : (
                <div className="space-y-2.5">
                  <p className="text-sm font-semibold text-slate-800">
                    当前筛选状态「
                    {SUMMARY_ITEMS.find((i) => i.key === statusFilter)?.label ?? statusFilter}
                    」下暂无项目
                  </p>
                  <button
                    type="button"
                    onClick={() => setStatusFilter("ALL")}
                    className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:border-sysu-600 hover:text-sysu-700"
                  >
                    查看全部项目
                  </button>
                </div>
              )}
            </div>
          ) : (
            <div className="space-y-4">
              {visibleResults.map(({ result, beforeStatus, newlyEligible, resolvedGaps }) => {
                const isSelectedForCompare = compareIds.includes(result.project_id);
                const isHighlighted = highlightedProjectId === result.project_id;
                return (
                <article
                  key={result.project_id}
                  id={`project-card-${result.project_id}`}
                  className={`surface-card surface-card-interactive scroll-mt-24 rounded-2xl border-l-[3px] p-4 sm:p-5 ${
                    CARD_STATUS_ACCENT[result.overall_status]
                  } ${
                    isHighlighted
                      ? "ring-2 ring-sysu-600/40"
                      : newlyEligible
                        ? "ring-2 ring-emerald-400/50"
                        : isSelectedForCompare
                          ? "ring-1 ring-sysu-600/40"
                          : ""
                  }`}
                >
                  {/* Card Header */}
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div>
                      <div className="flex flex-wrap items-center gap-2">
                        <h3 className="text-base font-bold text-slate-900">
                          {result.university}
                        </h3>
                        <span className="rounded bg-slate-100 px-2 py-0.5 text-xs font-medium text-slate-700">
                          {result.project_type} · {result.country_region}
                        </span>
                        <span className="rounded bg-slate-100 px-2 py-0.5 text-xs text-slate-600">
                          {result.academic_term}
                        </span>
                        {result.is_historical_batch === "是" && (
                          <span className="rounded bg-amber-100 px-2 py-0.5 text-xs font-medium text-amber-800">
                            历史批次
                          </span>
                        )}
                        {result.is_session_only && (
                          <span className="rounded bg-indigo-100 px-2 py-0.5 text-xs font-semibold text-indigo-800">
                            本次会话临时项目
                          </span>
                        )}
                        {result.is_demo_fixture && !result.is_session_only && (
                          <span className="rounded border border-slate-200 bg-slate-50 px-2 py-0.5 text-[11px] text-slate-500">
                            {result.verification_status}
                          </span>
                        )}
                      </div>
                      <p className="mt-1 text-xs text-slate-500">
                        {result.project_name} · 编号 <code>{result.project_id}</code> · 申请状态：
                        <strong>{result.application_status}</strong>
                      </p>
                    </div>

                    <div className="flex flex-col items-end gap-1.5">
                      <div className="flex flex-wrap items-center justify-end gap-1.5">
                        <button
                          type="button"
                          onClick={() => handleToggleCompare(result.project_id)}
                          aria-pressed={isSelectedForCompare}
                          className={`no-print inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-xs font-medium transition ${
                            isSelectedForCompare
                              ? "border-sysu-600 bg-sysu-50 text-sysu-800 hover:bg-sysu-100"
                              : "border-slate-300 bg-white text-slate-700 hover:border-sysu-600 hover:text-sysu-700"
                          }`}
                          title={
                            isSelectedForCompare
                              ? "点击移出横向对比"
                              : `加入横向对比（最多 ${MAX_COMPARE_PROJECTS} 个）`
                          }
                        >
                          {isSelectedForCompare ? (
                            <>
                              <Check className="h-3.5 w-3.5 text-sysu-700" />
                              已加入对比
                            </>
                          ) : (
                            <>
                              <Columns3 className="h-3.5 w-3.5" />
                              加入对比
                            </>
                          )}
                        </button>
                        {newlyEligible && (
                          <span className="inline-flex items-center gap-1 rounded-full bg-emerald-600 px-2.5 py-1 text-xs font-semibold text-white shadow-sm">
                            <Sparkles className="h-3 w-3" />
                            新增满足条件
                          </span>
                        )}
                        <EligibilityBadge status={result.overall_status} />
                      </div>
                      {beforeStatus && beforeStatus !== result.overall_status && (
                        <div className="inline-flex items-center gap-1 text-[11px] text-indigo-700">
                          <span>状态变化：</span>
                          <EligibilityBadge status={beforeStatus} size="sm" />
                          <ArrowRight className="h-3 w-3" />
                          <EligibilityBadge status={result.overall_status} size="sm" />
                        </div>
                      )}
                    </div>
                  </div>

                  {/* Summary Line */}
                  <p className="mt-2.5 rounded-lg bg-slate-50 px-3 py-2 text-xs font-medium text-slate-700">
                    {result.summary}
                  </p>

                  {resolvedGaps.length > 0 && (
                    <div className="mt-2 rounded-lg border border-emerald-200 bg-emerald-50/70 px-3 py-2 text-xs text-emerald-900">
                      <div className="font-semibold">What-if 模拟已消除缺口：</div>
                      <ul className="mt-1 list-disc pl-4">
                        {resolvedGaps.map((g, idx) => (
                          <li key={idx}>{g}</li>
                        ))}
                      </ul>
                    </div>
                  )}

                  {/* Per-Dimension Deterministic Checks */}
                  <div className="mt-3 grid grid-cols-1 gap-2 sm:grid-cols-2">
                    {result.checks.map((chk) => {
                      const projectRec = projectRecordMap.get(result.project_id);
                      const isQualTarget =
                        chk.status === "NEEDS_VERIFICATION" &&
                        (chk.dimension === "gpa_requirement" ||
                          chk.dimension === "language_requirements");
                      const qualitativeText = isQualTarget
                        ? getQualitativeNoticeText(
                            projectRec,
                            result.evidence,
                            chk.dimension as "gpa_requirement" | "language_requirements"
                          )
                        : null;
                      return (
                        <div
                          key={chk.dimension}
                          className="rounded-lg border border-slate-200/90 bg-white p-2.5 text-xs"
                        >
                          <div className="flex items-center justify-between gap-2">
                            <span className="font-semibold text-slate-800">{chk.label}</span>
                            <EligibilityBadge status={chk.status} size="sm" />
                          </div>
                          <p className="mt-1.5 leading-relaxed text-slate-600">{chk.reason}</p>
                          {qualitativeText && (
                            <p className="mt-1.5 rounded-md bg-slate-50 px-2 py-1 text-[11px] leading-snug text-slate-500">
                              {chk.dimension === "gpa_requirement"
                                ? "说明：原文未设具体分数线，请对照上方定性要求自查，以院系综合评审为准。"
                                : "说明：原文未设具体语言分数线，请对照上方要求自查语言能力，以院系评审为准。"}
                            </p>
                          )}
                          {chk.gap_value && (
                            <div className="mt-1 inline-block rounded bg-slate-100 px-1.5 py-0.5 text-[11px] font-medium text-slate-700">
                              关键提示：{chk.gap_value}
                            </div>
                          )}
                        </div>
                      );
                    })}
                  </div>

                  {/* Expandable Field-Level Evidence */}
                  <EvidenceCard
                    projectId={result.project_id}
                    projectRecord={projectRecordMap.get(result.project_id)}
                    evidence={result.evidence}
                    missingReasons={result.missing_reasons}
                    conflictNote={result.conflict_note}
                    verificationReport={evidenceChecks[result.project_id]}
                    onRunVerify={onVerifyEvidence}
                    forceOpenToken={evidenceOpenTokens[result.project_id] ?? 0}
                  />
                </article>
                );
              })}

              {/* Collapsed NOT_APPLICABLE Banner at Bottom of List (U01-04, U02-02) */}
              {hiddenNotApplicableCount > 0 && (
                <button
                  type="button"
                  onClick={() => setHideNotApplicable(false)}
                  className="flex w-full items-center justify-between gap-2 rounded-2xl border border-dashed border-slate-300 bg-slate-50/80 px-4 py-3 text-xs font-medium text-slate-600 transition-colors hover:border-sysu-600/50 hover:bg-sysu-50/40 hover:text-sysu-800"
                >
                  <span className="inline-flex items-center gap-2">
                    <Eye className="h-4 w-4 text-slate-400" />
                    已默认隐藏 {hiddenNotApplicableCount} 条「不适用」项目（如跨学院或年级不符项目）
                  </span>
                  <span className="shrink-0 font-semibold text-sysu-700">点击展开查看</span>
                </button>
              )}
            </div>
          )}

          <div className="flex items-center gap-1.5 text-[11px] text-slate-500">
            <ShieldCheck className="h-3.5 w-3.5 text-sysu-600" />
            <span>
              {eligibility?.disclaimer ??
                "系统只提供资格核验与决策辅助，不代表学校官方审核结果，不预测最终录取概率。"}
            </span>
          </div>
        </div>
      </div>

      {/* Lightweight Floating Comparison Bar */}
      {compareItems.length > 0 && (
        <div className="no-print pointer-events-none fixed inset-x-0 bottom-4 z-40 flex justify-center px-3">
          <div className="ui-floating-bar pointer-events-auto w-full max-w-4xl rounded-2xl border border-sysu-600/25 bg-white/95 px-4 py-3 backdrop-blur-md">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex min-w-0 flex-1 flex-wrap items-center gap-2">
                <span className="inline-flex shrink-0 items-center gap-1.5 rounded-lg bg-sysu-50 px-2.5 py-1 text-xs font-bold text-sysu-800 tabular-nums">
                  <Columns3 className="h-3.5 w-3.5" />
                  横向对比 {compareItems.length}/{MAX_COMPARE_PROJECTS}
                </span>
                <div className="flex flex-wrap items-center gap-1.5">
                  {compareItems.map(({ result }) => (
                    <span
                      key={result.project_id}
                      className="inline-flex items-center gap-1 rounded-full border border-slate-200 bg-slate-50 px-2.5 py-0.5 text-xs text-slate-800"
                    >
                      <span className="max-w-[150px] truncate font-medium">
                        {result.university}
                      </span>
                      <button
                        type="button"
                        onClick={() => handleRemoveCompare(result.project_id)}
                        aria-label={`移出 ${result.university}`}
                        className="rounded-full p-0.5 text-slate-400 hover:bg-slate-200 hover:text-slate-700"
                      >
                        <X className="h-3 w-3" />
                      </button>
                    </span>
                  ))}
                </div>
                {compareItems.length < 2 && (
                  <span className="text-[11px] text-slate-500">
                    再勾选至少 1 个项目即可展开对比矩阵
                  </span>
                )}
              </div>

              <div className="flex shrink-0 items-center gap-2">
                <button
                  type="button"
                  onClick={handleClearCompare}
                  className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-600 hover:border-rose-300 hover:text-rose-700"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                  一键清空
                </button>
                <button
                  type="button"
                  onClick={() => setCompareOpen(true)}
                  disabled={compareItems.length < 2}
                  title={
                    compareItems.length < 2
                      ? "请至少勾选 2 个项目开启横向对比"
                      : "打开多项目横向对比矩阵"
                  }
                  className="inline-flex items-center gap-1.5 rounded-lg bg-sysu-700 px-3.5 py-1.5 text-xs font-semibold text-white shadow-sm hover:bg-sysu-800 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  <Columns3 className="h-3.5 w-3.5" />
                  开始横向对比（{compareItems.length}）
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Side-by-Side Comparison Modal */}
      <ProjectCompareModal
        open={compareOpen}
        items={compareItems}
        onClose={() => setCompareOpen(false)}
        onRemove={handleRemoveCompare}
        onClear={handleClearCompare}
        onJumpToEvidence={handleJumpToEvidence}
      />
    </div>
  );
}
