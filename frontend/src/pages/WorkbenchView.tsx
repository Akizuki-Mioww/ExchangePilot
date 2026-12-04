import {
  ArrowRight,
  Filter,
  FlaskConical,
  RefreshCw,
  RotateCcw,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  UserCheck,
} from "lucide-react";
import { EvidenceCard } from "../components/EvidenceCard";
import { SampleQuickBar } from "../components/SampleQuickBar";
import { EligibilityBadge } from "../components/StatusBadge";
import type {
  CheckEligibilityResponse,
  EligibilityStatus,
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
  filters: ProjectFilterState;
  setFilters: (next: ProjectFilterState) => void;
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
  onVerifyEvidence: (projectId: string) => void;
}

const SUMMARY_ITEMS: Array<{ key: EligibilityStatus; label: string; style: string }> = [
  { key: "ELIGIBLE", label: "满足已知条件", style: "border-emerald-200 bg-emerald-50 text-emerald-900" },
  { key: "NOT_ELIGIBLE", label: "暂不满足", style: "border-rose-200 bg-rose-50 text-rose-900" },
  { key: "NEEDS_VERIFICATION", label: "待核实", style: "border-amber-200 bg-amber-50 text-amber-900" },
  { key: "NOT_APPLICABLE", label: "不适用", style: "border-slate-200 bg-slate-100 text-slate-800" },
];

export function WorkbenchView({
  profile,
  setProfile,
  filters,
  setFilters,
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
  onVerifyEvidence,
}: WorkbenchViewProps) {
  const primaryLang = profile.language_scores[0] ?? {
    test_type: "IELTS",
    total_score: 6.0,
    subscores: { listening: 6.0, reading: 6.5, writing: 5.5, speaking: 6.0 },
    score_valid_until: "2027-08-31",
    is_estimated: false,
  };

  const updatePrimaryLang = (patch: Partial<typeof primaryLang>) => {
    const updated = { ...primaryLang, ...patch };
    const rest = profile.language_scores.slice(1);
    setProfile({ ...profile, language_scores: [updated, ...rest] });
  };

  const updateSubscore = (key: string, raw: string) => {
    const num = raw === "" ? null : Number(raw);
    updatePrimaryLang({
      subscores: {
        ...primaryLang.subscores,
        [key]: Number.isNaN(num as number) ? null : num,
      },
    });
  };

  const activeSummary =
    whatIfEnabled && simulation
      ? simulation.after_summary_counts
      : eligibility?.summary_counts;

  const displayResults: Array<{
    result: ProjectEligibilityResult;
    beforeStatus?: EligibilityStatus;
    newlyEligible: boolean;
    resolvedGaps: string[];
  }> =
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

  return (
    <div>
      <SampleQuickBar
        projectsNote={projectsNote}
        sessionProjects={sessionProjects}
        onRemoveSessionProject={onRemoveSessionProject}
      />

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        {/* Left Column: Profile + Filters + What-if */}
        <div className="space-y-4 lg:col-span-4">
          {/* Student Profile Form */}
          <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
            <div className="mb-3 flex items-center justify-between">
              <h2 className="flex items-center gap-1.5 text-sm font-semibold text-slate-900">
                <UserCheck className="h-4 w-4 text-sysu-600" />
                个人申请档案（脱敏录入）
              </h2>
              <span className="text-[11px] text-slate-500">不收集姓名/学号/NetID</span>
            </div>

            <div className="grid grid-cols-2 gap-2.5 text-xs">
              <div>
                <label className="mb-1 block font-medium text-slate-600">所属学院</label>
                <input
                  type="text"
                  value={profile.college}
                  onChange={(e) => setProfile({ ...profile, college: e.target.value })}
                  className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 focus:border-sysu-600 focus:outline-none"
                />
              </div>
              <div>
                <label className="mb-1 block font-medium text-slate-600">专业</label>
                <input
                  type="text"
                  value={profile.major}
                  onChange={(e) => setProfile({ ...profile, major: e.target.value })}
                  className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 focus:border-sysu-600 focus:outline-none"
                />
              </div>

              <div>
                <label className="mb-1 block font-medium text-slate-600">年级</label>
                <select
                  value={profile.grade}
                  onChange={(e) => setProfile({ ...profile, grade: e.target.value })}
                  className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 focus:border-sysu-600 focus:outline-none"
                >
                  <option value="大一">大一</option>
                  <option value="大二">大二</option>
                  <option value="大三">大三</option>
                  <option value="大四">大四</option>
                </select>
              </div>
              <div>
                <label className="mb-1 block font-medium text-slate-600">目标交换学期</label>
                <input
                  type="text"
                  value={profile.target_term}
                  onChange={(e) => setProfile({ ...profile, target_term: e.target.value })}
                  className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 focus:border-sysu-600 focus:outline-none"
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
                  className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 focus:border-sysu-600 focus:outline-none"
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
                  <option value={5.0}>5.0 分制（触发分制保护）</option>
                  <option value={100.0}>百分制（触发分制保护）</option>
                </select>
              </div>

              <div>
                <label className="mb-1 block font-medium text-slate-600">外语考试</label>
                <select
                  value={primaryLang.test_type}
                  onChange={(e) => updatePrimaryLang({ test_type: e.target.value })}
                  className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 focus:border-sysu-600 focus:outline-none"
                >
                  <option value="IELTS">IELTS（雅思）</option>
                  <option value="TOEFL">TOEFL（托福）</option>
                  <option value="CET-6">CET-6（六级）</option>
                </select>
              </div>
              <div>
                <label className="mb-1 block font-medium text-slate-600">外语总分</label>
                <input
                  type="number"
                  step="0.5"
                  value={primaryLang.total_score ?? ""}
                  onChange={(e) =>
                    updatePrimaryLang({
                      total_score: e.target.value === "" ? null : Number(e.target.value),
                    })
                  }
                  className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 focus:border-sysu-600 focus:outline-none"
                />
              </div>

              <div className="col-span-2 grid grid-cols-4 gap-1.5">
                {[
                  { k: "listening", label: "听力" },
                  { k: "reading", label: "阅读" },
                  { k: "writing", label: "写作" },
                  { k: "speaking", label: "口语" },
                ].map((sub) => (
                  <div key={sub.k}>
                    <label className="mb-0.5 block text-[11px] text-slate-500">{sub.label}</label>
                    <input
                      type="number"
                      step="0.5"
                      value={primaryLang.subscores[sub.k] ?? ""}
                      onChange={(e) => updateSubscore(sub.k, e.target.value)}
                      className="w-full rounded border border-slate-300 px-2 py-1 text-xs focus:border-sysu-600 focus:outline-none"
                    />
                  </div>
                ))}
              </div>

              <div>
                <label className="mb-1 block font-medium text-slate-600">预计考试日</label>
                <input
                  type="date"
                  value={profile.expected_exam_date ?? ""}
                  onChange={(e) =>
                    setProfile({ ...profile, expected_exam_date: e.target.value || null })
                  }
                  className="w-full rounded-lg border border-slate-300 px-2 py-1.5 focus:border-sysu-600 focus:outline-none"
                />
              </div>
              <div>
                <label className="mb-1 block font-medium text-slate-600">预计出分日</label>
                <input
                  type="date"
                  value={profile.expected_score_release_date ?? ""}
                  onChange={(e) =>
                    setProfile({ ...profile, expected_score_release_date: e.target.value || null })
                  }
                  className="w-full rounded-lg border border-slate-300 px-2 py-1.5 focus:border-sysu-600 focus:outline-none"
                />
              </div>
            </div>

            <button
              type="button"
              onClick={onApplyEvaluation}
              disabled={loading}
              className="mt-3.5 inline-flex w-full items-center justify-center gap-1.5 rounded-lg bg-sysu-600 px-3 py-2 text-xs font-semibold text-white transition hover:bg-sysu-700 disabled:opacity-60"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
              运行确定性资格核验
            </button>
          </section>

          {/* What-if Scenario Simulator */}
          <section className="rounded-xl border border-indigo-200 bg-gradient-to-b from-indigo-50/60 to-white p-4 shadow-sm">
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
              调整假设 GPA、语言总分/写作小分或出分日期，实时测算“新增满足条件”的项目。
            </p>

            {/* Quick Presets */}
            <div className="mb-3 flex flex-wrap gap-1.5">
              <button
                type="button"
                onClick={() =>
                  onRunSimulation({
                    gpa: 3.5,
                    language_test_type: "IELTS",
                    language_total_score: 6.5,
                    language_subscores: { writing: 6.0 },
                    expected_score_release_date: profile.expected_score_release_date,
                  })
                }
                className="rounded-md border border-indigo-300 bg-white px-2.5 py-1 text-[11px] font-medium text-indigo-800 hover:bg-indigo-50"
              >
                <Sparkles className="mr-1 inline h-3 w-3 text-indigo-600" />
                GPA 3.5 + 雅思 6.5/写作 6.0
              </button>
              <button
                type="button"
                onClick={() =>
                  onRunSimulation({
                    gpa: 3.5,
                    language_test_type: "IELTS",
                    language_total_score: 6.5,
                    language_subscores: { writing: 5.5 },
                    expected_score_release_date: profile.expected_score_release_date,
                  })
                }
                className="rounded-md border border-slate-300 bg-white px-2.5 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-50"
              >
                总分 6.5 但写作 5.5（测小分缺口）
              </button>
            </div>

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
                <div className="mb-1 flex justify-between">
                  <span className="font-medium text-slate-700">假设雅思总分</span>
                  <span className="font-semibold text-indigo-700">
                    {(whatIfOverrides.language_total_score ?? primaryLang.total_score ?? 6.0).toFixed(1)}
                  </span>
                </div>
                <input
                  type="range"
                  min={5.0}
                  max={8.5}
                  step={0.5}
                  value={whatIfOverrides.language_total_score ?? primaryLang.total_score ?? 6.0}
                  onChange={(e) =>
                    setWhatIfOverrides({
                      ...whatIfOverrides,
                      language_test_type: "IELTS",
                      language_total_score: Number(e.target.value),
                    })
                  }
                  className="w-full accent-indigo-600"
                />
              </div>

              <div>
                <div className="mb-1 flex justify-between">
                  <span className="font-medium text-slate-700">假设雅思写作单项</span>
                  <span className="font-semibold text-indigo-700">
                    {(
                      whatIfOverrides.language_subscores?.writing ??
                      primaryLang.subscores.writing ??
                      5.5
                    ).toFixed(1)}
                  </span>
                </div>
                <input
                  type="range"
                  min={4.5}
                  max={8.0}
                  step={0.5}
                  value={
                    whatIfOverrides.language_subscores?.writing ??
                    primaryLang.subscores.writing ??
                    5.5
                  }
                  onChange={(e) =>
                    setWhatIfOverrides({
                      ...whatIfOverrides,
                      language_test_type: "IELTS",
                      language_subscores: {
                        ...(whatIfOverrides.language_subscores ?? {}),
                        writing: Number(e.target.value),
                      },
                    })
                  }
                  className="w-full accent-indigo-600"
                />
              </div>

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
                onClick={() => onRunSimulation(whatIfOverrides)}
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
          <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
            <h2 className="mb-3 flex items-center gap-1.5 text-sm font-semibold text-slate-900">
              <Filter className="h-4 w-4 text-sysu-600" />
              项目库筛选
            </h2>
            <div className="grid grid-cols-2 gap-2.5 text-xs">
              <div>
                <label className="mb-1 block text-slate-600">国家/地区</label>
                <input
                  type="text"
                  placeholder="如 新加坡 / 欧洲"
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
          {/* 4-state Summary Strip */}
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            {SUMMARY_ITEMS.map((item) => (
              <div
                key={item.key}
                className={`rounded-xl border px-3.5 py-3 ${item.style}`}
              >
                <div className="text-xs font-medium opacity-85">{item.label}</div>
                <div className="mt-1 text-2xl font-bold tracking-tight">
                  {activeSummary?.[item.key] ?? 0}
                </div>
              </div>
            ))}
          </div>

          {/* Active What-if Diff Banner */}
          {whatIfEnabled && simulation && (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-indigo-300 bg-indigo-50 px-4 py-3 text-xs text-indigo-950">
              <div className="flex items-center gap-2">
                <Sparkles className="h-4 w-4 shrink-0 text-indigo-600" />
                <span>
                  <strong>What-if 模拟结果：</strong>
                  在假设 GPA {simulation.simulated_profile.gpa?.toFixed(2)} / 雅思{" "}
                  {simulation.simulated_profile.language_scores[0]?.total_score ?? "-"}（写作{" "}
                  {simulation.simulated_profile.language_scores[0]?.subscores.writing ?? "-"}）下，
                  共有{" "}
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

          {/* Eligibility Result Cards */}
          {displayResults.length === 0 ? (
            <div className="rounded-xl border border-dashed border-slate-300 bg-white p-10 text-center text-sm text-slate-500">
              当前筛选条件下暂无项目记录，请调整筛选条件或点击顶部“一键填入样例档案 & 样例通知”。
            </div>
          ) : (
            <div className="space-y-4">
              {displayResults.map(({ result, beforeStatus, newlyEligible, resolvedGaps }) => (
                <article
                  key={result.project_id}
                  className={`rounded-xl border bg-white p-4 shadow-sm transition ${
                    newlyEligible
                      ? "border-emerald-400 ring-2 ring-emerald-100"
                      : "border-slate-200"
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
                      <div className="flex items-center gap-1.5">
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
                    {result.checks.map((chk) => (
                      <div
                        key={chk.dimension}
                        className="rounded-lg border border-slate-200/90 bg-white p-2.5 text-xs"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="font-semibold text-slate-800">{chk.label}</span>
                          <EligibilityBadge status={chk.status} size="sm" />
                        </div>
                        <p className="mt-1.5 leading-relaxed text-slate-600">{chk.reason}</p>
                        {chk.gap_value && (
                          <div className="mt-1 inline-block rounded bg-slate-100 px-1.5 py-0.5 text-[11px] font-medium text-slate-700">
                            关键提示：{chk.gap_value}
                          </div>
                        )}
                      </div>
                    ))}
                  </div>

                  {/* Expandable Field-Level Evidence */}
                  <EvidenceCard
                    projectId={result.project_id}
                    evidence={result.evidence}
                    missingReasons={result.missing_reasons}
                    conflictNote={result.conflict_note}
                    verificationReport={evidenceChecks[result.project_id]}
                    onRunVerify={onVerifyEvidence}
                  />
                </article>
              ))}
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
    </div>
  );
}
