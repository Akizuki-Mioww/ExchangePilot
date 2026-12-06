import { useEffect } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Columns3,
  ExternalLink,
  FileSearch,
  Trash2,
  X,
} from "lucide-react";
import { EligibilityBadge } from "./StatusBadge";
import type {
  EligibleStudentsRule,
  ExchangePeriod,
  GpaRequirement,
  LanguageOption,
  ProjectEligibilityResult,
  ProjectRecord,
  TriState,
} from "../types";

export interface CompareProjectEntry {
  result: ProjectEligibilityResult;
  record?: ProjectRecord;
}

interface ProjectCompareModalProps {
  open: boolean;
  items: CompareProjectEntry[];
  onClose: () => void;
  onRemove: (projectId: string) => void;
  onClear: () => void;
  onJumpToEvidence: (projectId: string) => void;
}

const SUBSCORE_LABELS: Record<string, string> = {
  listening: "听力",
  reading: "阅读",
  writing: "写作",
  speaking: "口语",
};

const FIELD_LABELS: Record<string, string> = {
  eligible_students: "适用对象",
  gpa_requirement: "GPA 门槛",
  language_requirements: "外语要求",
  application_deadline: "网申截止",
  language_deadline: "语言截止",
  allow_late_language: "允许补交语言",
  exchange_period: "交换起止",
  required_documents: "申请材料",
};

function formatEligibleStudents(
  rule: EligibleStudentsRule | null | undefined,
  missingReason?: string
): { lines: string[]; rawNote: string | null } {
  if (!rule) {
    return {
      lines: [missingReason ? `原文未提及（${missingReason}）` : "原文未提及"],
      rawNote: null,
    };
  }
  const lines: string[] = [];
  if (rule.all_colleges) {
    lines.push("学院：全校本科生");
  } else if (rule.colleges.length > 0) {
    lines.push(`学院：${rule.colleges.join(" / ")}`);
  }
  if (rule.majors.length > 0) {
    lines.push(`专业：${rule.majors.join(" / ")}`);
  }
  if (rule.grades.length > 0) {
    lines.push(`年级：${rule.grades.join(" / ")}`);
  }
  if (lines.length === 0) {
    return {
      lines: [rule.raw_text || (missingReason ? `原文未提及（${missingReason}）` : "原文未提及")],
      rawNote: null,
    };
  }
  return {
    lines,
    rawNote: rule.raw_text && rule.raw_text.trim().length > 0 ? rule.raw_text.trim() : null,
  };
}

function formatGpaRequirement(
  gpa: GpaRequirement | null | undefined,
  missingReason?: string
): { primary: string; secondary: string | null; isMissing: boolean } {
  if (!gpa) {
    return {
      primary: "原文未提及",
      secondary: missingReason ?? null,
      isMissing: true,
    };
  }
  if (gpa.min_gpa != null) {
    const scaleText =
      gpa.scale_label || (gpa.scale != null ? `${gpa.scale} 分制` : "分制未明确");
    return {
      primary: `GPA ≥ ${gpa.min_gpa}`,
      secondary: `${scaleText}${gpa.raw_text ? ` · ${gpa.raw_text}` : ""}`,
      isMissing: false,
    };
  }
  if (gpa.raw_text) {
    return {
      primary: gpa.raw_text,
      secondary: "定性/非数值表述（需人工核实）",
      isMissing: false,
    };
  }
  return {
    primary: "原文未提及",
    secondary: missingReason ?? null,
    isMissing: true,
  };
}

function formatLanguageOption(opt: LanguageOption): string {
  const parts: string[] = [];
  if (opt.min_level) {
    parts.push(`等级 ≥ ${opt.min_level}`);
  }
  if (opt.min_total != null) {
    parts.push(`总分 ≥ ${opt.min_total}`);
  }
  const subs = Object.entries(opt.min_subscores ?? {});
  if (subs.length > 0) {
    const subText = subs
      .map(([k, v]) => `${SUBSCORE_LABELS[k.toLowerCase()] ?? k}≥${v}`)
      .join("、");
    parts.push(`单项 ${subText}`);
  }
  if (parts.length > 0) {
    return `${opt.test_type}：${parts.join("，")}`;
  }
  return opt.raw_text ? `${opt.test_type}：${opt.raw_text}` : `${opt.test_type}（详见原文）`;
}

function formatExchangePeriod(
  period: ExchangePeriod | null | undefined,
  missingReason?: string
): { primary: string; secondary: string | null } {
  if (!period) {
    return { primary: "原文未提及", secondary: missingReason ?? null };
  }
  if (period.start_ym && period.end_ym) {
    return {
      primary: `${period.start_ym} ~ ${period.end_ym}`,
      secondary: period.raw_text && period.raw_text !== `${period.start_ym}-${period.end_ym}`
        ? period.raw_text
        : null,
    };
  }
  if (period.start_ym || period.end_ym) {
    return {
      primary: period.start_ym ? `${period.start_ym} 起` : `至 ${period.end_ym}`,
      secondary: period.raw_text ?? "起止年月不完整（待核实）",
    };
  }
  if (period.raw_text) {
    return { primary: period.raw_text, secondary: "未精确至年月" };
  }
  return { primary: "原文未提及", secondary: missingReason ?? null };
}

function lateLanguageBadgeClass(val: TriState | undefined): string {
  if (val === "是") return "border-emerald-200 bg-emerald-50 text-emerald-800";
  if (val === "否") return "border-rose-200 bg-rose-50 text-rose-800";
  return "border-amber-200 bg-amber-50 text-amber-800";
}

function hasEvidenceConflict(result: ProjectEligibilityResult): boolean {
  if (result.conflict_note && result.conflict_note.trim().length > 0) {
    return true;
  }
  return Object.values(result.evidence ?? {}).some((list) =>
    list.some((ev) => ev.conflict_flag)
  );
}

export function ProjectCompareModal({
  open,
  items,
  onClose,
  onRemove,
  onClear,
  onJumpToEvidence,
}: ProjectCompareModalProps) {
  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div
      className="no-print ui-backdrop fixed inset-0 z-50 flex items-center justify-center bg-slate-900/45 p-3 backdrop-blur-[2px] sm:p-6"
      role="dialog"
      aria-modal="true"
      aria-labelledby="compare-modal-title"
      onClick={onClose}
    >
      <div
        className="ui-modal-panel flex max-h-[90vh] w-full max-w-6xl flex-col overflow-hidden rounded-2xl border border-slate-200/80 bg-white"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Modal Header */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 bg-slate-50/90 px-5 py-3.5">
          <div>
            <h2
              id="compare-modal-title"
              className="flex items-center gap-2 text-base font-bold text-slate-900"
            >
              <Columns3 className="h-5 w-5 text-sysu-700" />
              多项目横向对比矩阵（已选 {items.length}/4 个项目）
            </h2>
            <p className="mt-0.5 text-xs text-slate-500">
              100% 基于结构化项目字段与确定性规则核验结果并排对比，零大模型介入、离线无 Key 可用。
            </p>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={onClear}
              className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-600 hover:border-rose-300 hover:text-rose-700"
            >
              <Trash2 className="h-3.5 w-3.5" />
              清空对比
            </button>
            <button
              type="button"
              onClick={onClose}
              aria-label="关闭对比弹窗"
              className="rounded-lg border border-slate-200 bg-white p-1.5 text-slate-500 hover:bg-slate-100 hover:text-slate-800"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        {/* Comparison Table Body */}
        <div className="flex-1 overflow-auto p-4 sm:p-5">
          {items.length < 2 ? (
            <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50 p-10 text-center text-sm text-slate-500">
              当前仅剩 {items.length} 个项目，请返回工作台勾选 2–4 个项目进行横向对比。
            </div>
          ) : (
            <div className="overflow-x-auto rounded-xl border border-slate-200">
              <table className="w-full min-w-[680px] border-collapse text-left text-xs">
                <thead>
                  <tr className="border-b border-slate-200 bg-slate-50">
                    <th className="sticky left-0 z-10 w-36 min-w-[136px] border-r border-slate-200 bg-slate-100/95 px-3.5 py-3 text-xs font-bold text-slate-700">
                      对比维度
                    </th>
                    {items.map(({ result }) => (
                      <th
                        key={result.project_id}
                        className="min-w-[235px] border-r border-slate-200 px-3.5 py-3 align-top last:border-r-0"
                      >
                        <div className="flex items-start justify-between gap-2">
                          <div>
                            <div className="text-sm font-bold text-slate-900">
                              {result.university}
                            </div>
                            {result.project_name && (
                              <div className="mt-0.5 text-[11px] font-normal text-slate-500">
                                {result.project_name}
                              </div>
                            )}
                          </div>
                          <button
                            type="button"
                            onClick={() => onRemove(result.project_id)}
                            title="移出对比"
                            className="shrink-0 rounded p-1 text-slate-400 hover:bg-slate-200 hover:text-slate-700"
                          >
                            <X className="h-3.5 w-3.5" />
                          </button>
                        </div>
                        <code className="mt-1 inline-block rounded bg-white px-1.5 py-0.5 text-[10px] font-normal text-slate-500 border border-slate-200">
                          {result.project_id}
                        </code>
                      </th>
                    ))}
                  </tr>
                </thead>

                <tbody className="divide-y divide-slate-200">
                  {/* Row 1: Basic Info & Batch Status */}
                  <tr>
                    <th className="sticky left-0 z-10 border-r border-slate-200 bg-slate-50/95 px-3.5 py-3 align-top font-semibold text-slate-700">
                      基本属性与批次状态
                    </th>
                    {items.map(({ result, record }) => (
                      <td
                        key={result.project_id}
                        className="border-r border-slate-200 px-3.5 py-3 align-top last:border-r-0"
                      >
                        <div className="flex flex-wrap gap-1.5">
                          <span className="rounded bg-slate-100 px-2 py-0.5 font-medium text-slate-700">
                            {result.country_region}
                          </span>
                          <span className="rounded bg-slate-100 px-2 py-0.5 text-slate-700">
                            {result.project_type}
                          </span>
                          <span className="rounded bg-slate-100 px-2 py-0.5 text-slate-700">
                            {result.academic_term}
                          </span>
                        </div>
                        <div className="mt-2 flex flex-wrap items-center gap-1.5 text-[11px]">
                          <span className="rounded border border-slate-200 bg-white px-1.5 py-0.5 font-medium text-slate-700">
                            状态：{result.application_status}
                          </span>
                          {result.is_historical_batch === "是" && (
                            <span className="rounded bg-amber-100 px-1.5 py-0.5 font-semibold text-amber-800">
                              历史批次
                            </span>
                          )}
                          {result.is_session_only && (
                            <span className="rounded bg-indigo-100 px-1.5 py-0.5 font-semibold text-indigo-800">
                              本次会话临时项目
                            </span>
                          )}
                        </div>
                        {record?.source_url && (
                          <a
                            href={record.source_url}
                            target="_blank"
                            rel="noreferrer"
                            className="mt-2 inline-flex items-center gap-1 text-[11px] text-sysu-700 hover:underline"
                          >
                            查看官方通知链接
                            <ExternalLink className="h-3 w-3" />
                          </a>
                        )}
                      </td>
                    ))}
                  </tr>

                  {/* Row 2: 4-State Verdict & Main Gaps */}
                  <tr className="bg-slate-50/40">
                    <th className="sticky left-0 z-10 border-r border-slate-200 bg-slate-50/95 px-3.5 py-3 align-top font-semibold text-slate-700">
                      四态核验结论与缺口
                    </th>
                    {items.map(({ result }) => (
                      <td
                        key={result.project_id}
                        className="border-r border-slate-200 px-3.5 py-3 align-top last:border-r-0"
                      >
                        <EligibilityBadge status={result.overall_status} />
                        <p className="mt-2 leading-relaxed text-slate-700">{result.summary}</p>
                        {result.gaps.length > 0 && (
                          <ul className="mt-2 list-disc space-y-1 pl-4 text-[11px] text-rose-700">
                            {result.gaps.map((gap, i) => (
                              <li key={i}>{gap}</li>
                            ))}
                          </ul>
                        )}
                        {result.verification_notes.length > 0 && (
                          <ul className="mt-1.5 list-disc space-y-0.5 pl-4 text-[11px] text-amber-800">
                            {result.verification_notes.slice(0, 3).map((note, i) => (
                              <li key={i}>{note}</li>
                            ))}
                          </ul>
                        )}
                      </td>
                    ))}
                  </tr>

                  {/* Row 3: Eligible Students */}
                  <tr>
                    <th className="sticky left-0 z-10 border-r border-slate-200 bg-slate-50/95 px-3.5 py-3 align-top font-semibold text-slate-700">
                      适用对象（学院/专业/年级）
                    </th>
                    {items.map(({ result, record }) => {
                      const info = formatEligibleStudents(
                        record?.eligible_students,
                        result.missing_reasons.eligible_students
                      );
                      return (
                        <td
                          key={result.project_id}
                          className="border-r border-slate-200 px-3.5 py-3 align-top last:border-r-0"
                        >
                          <div className="space-y-1 text-slate-800">
                            {info.lines.map((line, i) => (
                              <div key={i} className="leading-snug">
                                {line}
                              </div>
                            ))}
                          </div>
                          {info.rawNote && (
                            <p className="mt-1.5 text-[11px] leading-snug text-slate-500">
                              原文摘要：{info.rawNote}
                            </p>
                          )}
                        </td>
                      );
                    })}
                  </tr>

                  {/* Row 4: GPA Requirement & Scale */}
                  <tr className="bg-slate-50/40">
                    <th className="sticky left-0 z-10 border-r border-slate-200 bg-slate-50/95 px-3.5 py-3 align-top font-semibold text-slate-700">
                      GPA 门槛与分制
                    </th>
                    {items.map(({ result, record }) => {
                      const gpa = formatGpaRequirement(
                        record?.gpa_requirement,
                        result.missing_reasons.gpa_requirement
                      );
                      return (
                        <td
                          key={result.project_id}
                          className="border-r border-slate-200 px-3.5 py-3 align-top last:border-r-0"
                        >
                          <div
                            className={`font-semibold ${
                              gpa.isMissing ? "text-slate-500" : "text-slate-900"
                            }`}
                          >
                            {gpa.primary}
                          </div>
                          {gpa.secondary && (
                            <div className="mt-1 text-[11px] leading-snug text-slate-500">
                              {gpa.secondary}
                            </div>
                          )}
                        </td>
                      );
                    })}
                  </tr>

                  {/* Row 5: Language Requirements */}
                  <tr>
                    <th className="sticky left-0 z-10 border-r border-slate-200 bg-slate-50/95 px-3.5 py-3 align-top font-semibold text-slate-700">
                      外语要求（总分/小分/等级）
                    </th>
                    {items.map(({ result, record }) => {
                      const reqs = record?.language_requirements;
                      return (
                        <td
                          key={result.project_id}
                          className="border-r border-slate-200 px-3.5 py-3 align-top last:border-r-0"
                        >
                          {reqs && reqs.length > 0 ? (
                            <div className="space-y-1.5">
                              {reqs.map((opt, idx) => (
                                <div
                                  key={`${opt.test_type}-${idx}`}
                                  className="rounded-md border border-slate-200 bg-slate-50/80 px-2 py-1 text-[11px] leading-snug text-slate-800"
                                >
                                  {idx > 0 && (
                                    <span className="mr-1 rounded bg-sysu-50 px-1 py-0.5 text-[10px] font-semibold text-sysu-700">
                                      或
                                    </span>
                                  )}
                                  {formatLanguageOption(opt)}
                                </div>
                              ))}
                            </div>
                          ) : (
                            <div>
                              <span className="font-medium text-slate-500">原文未提及</span>
                              {result.missing_reasons.language_requirements && (
                                <p className="mt-1 text-[11px] text-slate-500">
                                  {result.missing_reasons.language_requirements}
                                </p>
                              )}
                            </div>
                          )}
                        </td>
                      );
                    })}
                  </tr>

                  {/* Row 6: Application & Language Deadlines */}
                  <tr className="bg-slate-50/40">
                    <th className="sticky left-0 z-10 border-r border-slate-200 bg-slate-50/95 px-3.5 py-3 align-top font-semibold text-slate-700">
                      网申截止与语言截止
                    </th>
                    {items.map(({ result, record }) => (
                      <td
                        key={result.project_id}
                        className="border-r border-slate-200 px-3.5 py-3 align-top last:border-r-0"
                      >
                        <div className="space-y-1.5">
                          <div>
                            <span className="text-slate-500">网申截止：</span>
                            <span className="font-mono font-semibold text-slate-900">
                              {record?.application_deadline ?? "原文未提及"}
                            </span>
                          </div>
                          <div>
                            <span className="text-slate-500">语言截止：</span>
                            <span className="font-mono font-medium text-slate-800">
                              {record?.language_deadline ?? "原文未提及"}
                            </span>
                          </div>
                        </div>
                      </td>
                    ))}
                  </tr>

                  {/* Row 7: Allow Late Language */}
                  <tr>
                    <th className="sticky left-0 z-10 border-r border-slate-200 bg-slate-50/95 px-3.5 py-3 align-top font-semibold text-slate-700">
                      是否允许补交语言
                    </th>
                    {items.map(({ result, record }) => {
                      const val = record?.allow_late_language ?? "未知";
                      return (
                        <td
                          key={result.project_id}
                          className="border-r border-slate-200 px-3.5 py-3 align-top last:border-r-0"
                        >
                          <span
                            className={`inline-flex rounded-full border px-2 py-0.5 text-[11px] font-semibold ${lateLanguageBadgeClass(
                              val
                            )}`}
                          >
                            {val === "是"
                              ? "允许补交（是）"
                              : val === "否"
                                ? "不允许补交（否）"
                                : "原文未明确（未知）"}
                          </span>
                        </td>
                      );
                    })}
                  </tr>

                  {/* Row 8: Exchange Period */}
                  <tr className="bg-slate-50/40">
                    <th className="sticky left-0 z-10 border-r border-slate-200 bg-slate-50/95 px-3.5 py-3 align-top font-semibold text-slate-700">
                      交换起止年月
                    </th>
                    {items.map(({ result, record }) => {
                      const period = formatExchangePeriod(
                        record?.exchange_period,
                        result.missing_reasons.exchange_period
                      );
                      return (
                        <td
                          key={result.project_id}
                          className="border-r border-slate-200 px-3.5 py-3 align-top last:border-r-0"
                        >
                          <div className="font-mono font-semibold text-slate-900">
                            {period.primary}
                          </div>
                          {period.secondary && (
                            <div className="mt-1 text-[11px] text-slate-500">
                              {period.secondary}
                            </div>
                          )}
                        </td>
                      );
                    })}
                  </tr>

                  {/* Row 9: Missing Fields, Conflict Note & Jump to Evidence */}
                  <tr>
                    <th className="sticky left-0 z-10 border-r border-slate-200 bg-slate-50/95 px-3.5 py-3 align-top font-semibold text-slate-700">
                      原文缺失项 / 冲突标注
                    </th>
                    {items.map(({ result }) => {
                      const missingKeys = Object.keys(result.missing_reasons ?? {});
                      const hasConflict = hasEvidenceConflict(result);
                      return (
                        <td
                          key={result.project_id}
                          className="border-r border-slate-200 px-3.5 py-3 align-top last:border-r-0"
                        >
                          <div className="space-y-2">
                            {missingKeys.length > 0 ? (
                              <div className="rounded-md border border-slate-200 bg-slate-50 p-2 text-[11px] text-slate-700">
                                <div className="font-semibold text-slate-800">
                                  缺失字段：{missingKeys.length} 项
                                </div>
                                <div className="mt-0.5 text-slate-600">
                                  {missingKeys
                                    .map((k) => FIELD_LABELS[k] ?? k)
                                    .join("、")}
                                </div>
                              </div>
                            ) : (
                              <div className="inline-flex items-center gap-1 text-[11px] font-medium text-emerald-700">
                                <CheckCircle2 className="h-3.5 w-3.5" />
                                核心硬性字段无缺失标注
                              </div>
                            )}

                            {hasConflict ? (
                              <div className="rounded-md border border-amber-200 bg-amber-50 p-2 text-[11px] text-amber-900">
                                <div className="flex items-center gap-1 font-semibold">
                                  <AlertTriangle className="h-3.5 w-3.5 shrink-0 text-amber-600" />
                                  存在条款冲突 / 待复核标注
                                </div>
                                {result.conflict_note && (
                                  <p className="mt-1 leading-snug">{result.conflict_note}</p>
                                )}
                              </div>
                            ) : (
                              <div className="text-[11px] text-slate-500">无条款冲突标注</div>
                            )}

                            <button
                              type="button"
                              onClick={() => onJumpToEvidence(result.project_id)}
                              className="inline-flex items-center gap-1 rounded-lg border border-sysu-600/40 bg-sysu-50 px-2.5 py-1.5 text-[11px] font-semibold text-sysu-800 transition hover:bg-sysu-100"
                            >
                              <FileSearch className="h-3.5 w-3.5" />
                              跳转卡片查看原文证据
                            </button>
                          </div>
                        </td>
                      );
                    })}
                  </tr>
                </tbody>
              </table>
            </div>
          )}
        </div>

        {/* Footer */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-200 bg-slate-50 px-5 py-3 text-xs text-slate-500">
          <span>
            提示：对比结果仅反映规则引擎核验与结构化通知字段，请以对应官方通知原文及学院最新公告为准。
          </span>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg bg-sysu-700 px-4 py-1.5 text-xs font-semibold text-white hover:bg-sysu-800"
          >
            关闭对比矩阵
          </button>
        </div>
      </div>
    </div>
  );
}
