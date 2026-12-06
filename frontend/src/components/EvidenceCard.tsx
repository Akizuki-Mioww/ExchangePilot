import { useEffect, useMemo, useState, type ReactNode } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  ExternalLink,
  FileSearch,
  Search,
  ShieldCheck,
  X,
} from "lucide-react";
import type { EvidenceItem, VerifyEvidenceResponse } from "../types";

const FIELD_PATH_LABELS: Record<string, string> = {
  eligible_students: "适用对象（学院/专业/年级）",
  gpa_requirement: "GPA 要求与分制",
  language_requirements: "外语成绩要求",
  "language_requirements.ielts": "雅思要求",
  "language_requirements.ielts.writing": "雅思写作单项",
  "language_requirements.toefl": "托福要求",
  "language_requirements.cet-6": "大学英语六级（CET-6）要求",
  "language_requirements.tem-4": "英语专四（TEM-4）要求",
  "language_requirements.duolingo": "多邻国（DUOLINGO）要求",
  "language_requirements.jlpt": "日语能力考（JLPT）要求",
  "language_requirements.topik": "韩语能力考（TOPIK）要求",
  application_deadline: "网申截止日期",
  language_deadline: "语言补交截止日期",
  allow_late_language: "是否允许补交语言成绩",
  exchange_period: "交换起止年月",
  is_historical_batch: "历史批次依据",
  required_documents: "申请材料要求",
};

const SUBSCORE_LABELS: Record<string, string> = {
  listening: "听力",
  reading: "阅读",
  writing: "写作",
  speaking: "口语",
};

// Fallback for exam-specific evidence paths added later (e.g. cet6 without
// hyphen): derive a readable label from the field path suffix.
function fieldPathLabel(fieldPath: string): string {
  if (FIELD_PATH_LABELS[fieldPath]) return FIELD_PATH_LABELS[fieldPath];
  const langMatch = /^language_requirements\.([a-z0-9-]+)(?:\.([a-z]+))?$/i.exec(fieldPath);
  if (langMatch) {
    const exam = langMatch[1].toUpperCase();
    const sub = langMatch[2] ? SUBSCORE_LABELS[langMatch[2].toLowerCase()] : null;
    return sub ? `${exam} ${sub}单项` : `${exam} 要求`;
  }
  return fieldPath;
}

interface EvidenceCardProps {
  projectId: string;
  evidence: Record<string, EvidenceItem[]>;
  missingReasons: Record<string, string>;
  conflictNote: string | null;
  verificationReport?: VerifyEvidenceResponse;
  onRunVerify?: (projectId: string) => void;
  defaultOpen?: boolean;
  forceOpenToken?: number;
}

export function EvidenceCard({
  projectId,
  evidence,
  missingReasons,
  conflictNote,
  verificationReport,
  onRunVerify,
  defaultOpen = false,
  forceOpenToken = 0,
}: EvidenceCardProps) {
  const [open, setOpen] = useState(defaultOpen);

  useEffect(() => {
    if (forceOpenToken > 0) {
      setOpen(true);
    }
  }, [forceOpenToken]);
  const [keyword, setKeyword] = useState("");
  const fieldEntries = Object.entries(evidence);
  const missingEntries = Object.entries(missingReasons);
  const totalQuotes = fieldEntries.reduce((acc, [, list]) => acc + list.length, 0);
  const norm = keyword.trim().toLowerCase();

  const itemMatches = (item: EvidenceItem, fieldPath: string): boolean => {
    if (!norm) return true;
    const haystack = [
      item.quote,
      item.location,
      item.missing_reason,
      item.notice_version,
      fieldPath,
    ]
      .filter((part): part is string => Boolean(part))
      .join(" ")
      .toLowerCase();
    return haystack.includes(norm);
  };

  const matchCount = useMemo(() => {
    if (!norm) return 0;
    return fieldEntries.reduce(
      (acc, [fieldPath, items]) => acc + items.filter((item) => itemMatches(item, fieldPath)).length,
      0
    );
  }, [fieldEntries, norm]);

  const highlight = (text: string) => {
    if (!norm) return text;
    const lower = text.toLowerCase();
    const parts: ReactNode[] = [];
    let cursor = 0;
    for (;;) {
      const hit = lower.indexOf(norm, cursor);
      if (hit === -1) {
        parts.push(text.slice(cursor));
        break;
      }
      if (hit > cursor) parts.push(text.slice(cursor, hit));
      parts.push(
        <mark key={hit} className="rounded-sm bg-amber-200 px-0.5 text-slate-900">
          {text.slice(hit, hit + norm.length)}
        </mark>
      );
      cursor = hit + norm.length;
    }
    return parts;
  };

  return (
    <div className="mt-3.5 rounded-xl bg-slate-50/80 ring-1 ring-inset ring-slate-900/[0.06]">
      <div className="flex flex-wrap items-center justify-between gap-2 px-3.5 py-2.5">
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

          {/* Evidence keyword search & highlight */}
          <div className="flex items-center gap-2 rounded-md border border-slate-200 bg-white px-2.5 py-1.5">
            <Search className="h-3.5 w-3.5 shrink-0 text-slate-400" />
            <input
              type="text"
              value={keyword}
              onChange={(e) => setKeyword(e.target.value)}
              placeholder="搜索证据关键词（原文摘录 / 定位 / 缺失原因）"
              className="w-full bg-transparent text-xs text-slate-800 placeholder:text-slate-400 focus:outline-none"
            />
            {keyword && (
              <>
                <span className="shrink-0 text-[11px] text-sysu-700">
                  {norm ? `命中 ${matchCount}/${totalQuotes} 条` : ""}
                </span>
                <button
                  type="button"
                  onClick={() => setKeyword("")}
                  className="shrink-0 rounded p-0.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              </>
            )}
          </div>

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
                      {fieldPathLabel(fieldPath)}
                    </span>
                    <code className="rounded bg-slate-100 px-1.5 py-0.5 text-[11px] text-slate-600">
                      {fieldPath}
                    </code>
                  </div>

                  <div className="space-y-2">
                    {items.map((item, idx) => {
                      const matches = itemMatches(item, fieldPath);
                      return (
                        <div
                          key={`${fieldPath}-${idx}`}
                          className={`rounded border-l-2 pl-2.5 py-1 transition ${
                            norm && !matches
                              ? "opacity-40"
                              : item.conflict_flag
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
                              <span>
                                {highlight(
                                  item.missing_reason || "原文未提及，绝不虚构摘录。"
                                )}
                              </span>
                            </div>
                          ) : (
                            <blockquote className="leading-relaxed text-slate-800">
                              {item.conflict_flag && (
                                <span className="mr-1.5 rounded bg-amber-200 px-1.5 py-0.5 text-[10px] font-semibold text-amber-900">
                                  冲突证据并列保留
                                </span>
                              )}
                              “{highlight(item.quote)}”
                            </blockquote>
                          )}

                          <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-slate-500">
                            {item.location && <span>位置：{highlight(item.location)}</span>}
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
                      );
                    })}
                  </div>
                </div>
              ))}
            </div>
          )}

          {missingEntries.length > 0 && (
            <div className="rounded-md border border-slate-200 bg-white p-2.5">
              <div className="font-semibold text-slate-700">明确缺失字段清单（null + 原因）</div>
              <ul className="mt-1 list-disc space-y-0.5 pl-4 text-slate-600">
                {missingEntries.map(([field, reason]) => {
                  const matches =
                    !norm || `${field} ${reason}`.toLowerCase().includes(norm);
                  return (
                    <li key={field} className={norm && !matches ? "opacity-40" : ""}>
                      <span className="font-medium text-slate-800">
                        {fieldPathLabel(field)}
                      </span>
                      ：{highlight(reason)}
                    </li>
                  );
                })}
              </ul>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
