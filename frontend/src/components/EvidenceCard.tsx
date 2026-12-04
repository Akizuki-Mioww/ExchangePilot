import { useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  ExternalLink,
  FileSearch,
  ShieldCheck,
} from "lucide-react";
import type { EvidenceItem, VerifyEvidenceResponse } from "../types";

const FIELD_PATH_LABELS: Record<string, string> = {
  eligible_students: "适用对象（学院/专业/年级）",
  gpa_requirement: "GPA 要求与分制",
  language_requirements: "外语成绩要求",
  "language_requirements.ielts": "雅思要求",
  "language_requirements.ielts.writing": "雅思写作单项",
  "language_requirements.toefl": "托福要求",
  application_deadline: "网申截止日期",
  language_deadline: "语言补交截止日期",
  allow_late_language: "是否允许补交语言成绩",
  exchange_period: "交换起止年月",
  is_historical_batch: "历史批次依据",
  required_documents: "申请材料要求",
};

interface EvidenceCardProps {
  projectId: string;
  evidence: Record<string, EvidenceItem[]>;
  missingReasons: Record<string, string>;
  conflictNote: string | null;
  verificationReport?: VerifyEvidenceResponse;
  onRunVerify?: (projectId: string) => void;
  defaultOpen?: boolean;
}

export function EvidenceCard({
  projectId,
  evidence,
  missingReasons,
  conflictNote,
  verificationReport,
  onRunVerify,
  defaultOpen = false,
}: EvidenceCardProps) {
  const [open, setOpen] = useState(defaultOpen);
  const fieldEntries = Object.entries(evidence);
  const missingEntries = Object.entries(missingReasons);
  const totalQuotes = fieldEntries.reduce((acc, [, list]) => acc + list.length, 0);

  return (
    <div className="mt-3 rounded-lg border border-slate-200 bg-slate-50/70">
      <div className="flex flex-wrap items-center justify-between gap-2 px-3 py-2">
        <button
          type="button"
          onClick={() => setOpen((v) => !v)}
          className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-700 hover:text-sysu-700"
        >
          <FileSearch className="h-3.5 w-3.5 text-sysu-600" />
          <span>
            逐字段原文证据（{totalQuotes} 条摘录
            {missingEntries.length > 0 ? ` · ${missingEntries.length} 项缺失标注` : ""}）
          </span>
          {open ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
        </button>

        {onRunVerify && (
          <button
            type="button"
            onClick={() => {
              setOpen(true);
              onRunVerify(projectId);
            }}
            className="inline-flex items-center gap-1 rounded border border-slate-200 bg-white px-2 py-0.5 text-xs text-slate-600 hover:border-sysu-600 hover:text-sysu-700"
          >
            <ShieldCheck className="h-3.5 w-3.5" />
            校验关键证据覆盖
          </button>
        )}
      </div>

      {open && (
        <div className="space-y-2.5 border-t border-slate-200 px-3 py-3 text-xs">
          {conflictNote && (
            <div className="flex items-start gap-2 rounded-md border border-amber-200 bg-amber-50 p-2.5 text-amber-900">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
              <div>
                <div className="font-semibold">冲突 / 待复核说明</div>
                <p className="mt-0.5 leading-relaxed">{conflictNote}</p>
              </div>
            </div>
          )}

          {verificationReport && (
            <div
              className={`rounded-md border p-2.5 ${
                verificationReport.passed
                  ? "border-emerald-200 bg-emerald-50/80 text-emerald-900"
                  : "border-rose-200 bg-rose-50 text-rose-900"
              }`}
            >
              <div className="flex items-center justify-between font-semibold">
                <span className="inline-flex items-center gap-1">
                  <CheckCircle2 className="h-3.5 w-3.5" />
                  证据覆盖率校验（{Math.round(verificationReport.coverage_ratio * 100)}%）
                </span>
                <span>{verificationReport.passed ? "通过" : "存在未覆盖字段"}</span>
              </div>
              <p className="mt-1">{verificationReport.summary}</p>
            </div>
          )}

          {fieldEntries.length === 0 ? (
            <p className="text-slate-500">暂无结构化原文证据条目。</p>
          ) : (
            <div className="space-y-2">
              {fieldEntries.map(([fieldPath, items]) => (
                <div
                  key={fieldPath}
                  className="rounded-md border border-slate-200 bg-white p-2.5"
                >
                  <div className="mb-1.5 flex flex-wrap items-center justify-between gap-1">
                    <span className="font-semibold text-slate-800">
                      {FIELD_PATH_LABELS[fieldPath] || fieldPath}
                    </span>
                    <code className="rounded bg-slate-100 px-1.5 py-0.5 text-[11px] text-slate-600">
                      {fieldPath}
                    </code>
                  </div>

                  <div className="space-y-2">
                    {items.map((item, idx) => (
                      <div
                        key={`${fieldPath}-${idx}`}
                        className={`rounded border-l-2 pl-2.5 py-1 ${
                          item.conflict_flag
                            ? "border-amber-500 bg-amber-50/60"
                            : item.is_missing
                              ? "border-slate-400 bg-slate-50"
                              : "border-sysu-600 bg-sysu-50/30"
                        }`}
                      >
                        {item.is_missing || !item.quote ? (
                          <div className="text-slate-700">
                            <span className="mr-1.5 rounded bg-slate-200 px-1.5 py-0.5 text-[10px] font-medium text-slate-700">
                              原文缺失（null）
                            </span>
                            <span>{item.missing_reason || "原文未提及，绝不虚构摘录。"}</span>
                          </div>
                        ) : (
                          <blockquote className="leading-relaxed text-slate-800">
                            {item.conflict_flag && (
                              <span className="mr-1.5 rounded bg-amber-200 px-1.5 py-0.5 text-[10px] font-semibold text-amber-900">
                                冲突证据并列保留
                              </span>
                            )}
                            “{item.quote}”
                          </blockquote>
                        )}

                        <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-slate-500">
                          {item.location && <span>位置：{item.location}</span>}
                          {item.notice_version && <span>版本：{item.notice_version}</span>}
                          {item.source_url && (
                            <a
                              href={item.source_url}
                              target="_blank"
                              rel="noreferrer"
                              className="inline-flex items-center gap-0.5 text-sysu-700 underline-offset-2 hover:underline"
                            >
                              来源链接
                              <ExternalLink className="h-2.5 w-2.5" />
                            </a>
                          )}
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          )}

          {missingEntries.length > 0 && (
            <div className="rounded-md border border-slate-200 bg-white p-2.5">
              <div className="font-semibold text-slate-700">明确缺失字段清单（null + 原因）</div>
              <ul className="mt-1 list-disc space-y-0.5 pl-4 text-slate-600">
                {missingEntries.map(([field, reason]) => (
                  <li key={field}>
                    <span className="font-medium text-slate-800">
                      {FIELD_PATH_LABELS[field] || field}
                    </span>
                    ：{reason}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
