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
import { fieldPathLabel, getStructuredFieldSummary } from "../constants/fieldLabels";
import type { EvidenceItem, ProjectRecord, VerifyEvidenceResponse } from "../types";

interface EvidenceCardProps {
  projectId: string;
  projectRecord?: ProjectRecord | null;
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
  projectRecord,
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
    const summary = getStructuredFieldSummary(projectRecord, fieldPath, evidence);
    const haystack = [
      item.quote,
      item.location,
      item.missing_reason,
      item.notice_version,
      fieldPathLabel(fieldPath),
      summary?.headline,
      summary?.subline,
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
      (acc, [fieldPath, items]) =>
        acc + items.filter((item) => itemMatches(item, fieldPath)).length,
      0
    );
  }, [fieldEntries, norm, projectRecord]);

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
              placeholder="搜索证据关键词（提取要求 / 原文摘录 / 定位 / 缺失原因）"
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
            <div className="space-y-2.5">
              {fieldEntries.map(([fieldPath, items]) => {
                const structured = getStructuredFieldSummary(projectRecord, fieldPath, evidence);
                const hasConflict = items.some((i) => i.conflict_flag);
                const realQuoteItems = items.filter((i) => !i.is_missing && Boolean(i.quote));
                const hasRealQuote = realQuoteItems.length > 0;
                const allMissing = !hasRealQuote;
                const isQualitativeField = structured?.kind === "qualitative";
                return (
                  <div
                    key={fieldPath}
                    className="rounded-lg border border-slate-200 bg-white p-3"
                  >
                    {/* Chinese Field Heading (no raw English dot-path exposed — U01-03) */}
                    <div className="mb-2 flex flex-wrap items-center justify-between gap-1.5">
                      <span className="font-semibold text-slate-900">
                        {fieldPathLabel(fieldPath)}
                      </span>
                      <div className="flex items-center gap-1.5">
                        {hasConflict && (
                          <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[10px] font-semibold text-amber-900">
                            含多版本冲突证据
                          </span>
                        )}
                        <span
                          className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${
                            isQualitativeField
                              ? "bg-sky-50 text-sky-800"
                              : "bg-slate-100 text-slate-600"
                          }`}
                        >
                          {allMissing
                            ? "原文未提及"
                            : isQualitativeField
                              ? `${realQuoteItems.length} 条定性原文`
                              : `${realQuoteItems.length} 条原文依据`}
                        </span>
                      </div>
                    </div>

                    {/* Prominent Three-State Structured Conclusion directly above quotes (U02-03) */}
                    {structured && (
                      <div
                        className={`mb-2.5 rounded-lg border px-2.5 py-2 ${
                          structured.kind === "qualitative"
                            ? "border-sky-200/90 bg-sky-50/75 text-sky-950"
                            : structured.kind === "missing"
                              ? "border-slate-200 bg-slate-50 text-slate-700"
                              : "border-sysu-600/20 bg-sysu-50/65 text-sysu-950"
                        }`}
                      >
                        <div className="flex flex-wrap items-baseline gap-1.5">
                          <span
                            className={`shrink-0 rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                              structured.kind === "qualitative"
                                ? "bg-sky-700 text-white"
                                : structured.kind === "missing"
                                  ? "bg-slate-200 text-slate-700"
                                  : "bg-sysu-700 text-white"
                            }`}
                          >
                            {structured.kind === "qualitative"
                              ? "定性要求 · 需自查"
                              : structured.kind === "missing"
                                ? "原文未提及"
                                : "提取要求"}
                          </span>
                          <span className="font-semibold leading-snug text-slate-900">
                            {highlight(structured.headline)}
                          </span>
                        </div>
                        {structured.subline && (
                          <p
                            className={`mt-1 text-[11px] leading-relaxed ${
                              structured.kind === "qualitative"
                                ? "text-sky-900/90"
                                : "text-slate-600"
                            }`}
                          >
                            {highlight(structured.subline)}
                          </p>
                        )}
                      </div>
                    )}

                    {/* Raw Notice Excerpts & Supplemental Footnotes for Direct Verification */}
                    <div className="space-y-2">
                      {items.map((item, idx) => {
                        const matches = itemMatches(item, fieldPath);
                        const isSupplementalNote =
                          (item.is_missing || !item.quote) && (isQualitativeField || hasRealQuote);

                        if (isSupplementalNote) {
                          return (
                            <div
                              key={`${fieldPath}-${idx}`}
                              className={`rounded-md border border-slate-200/80 bg-slate-50/70 px-2.5 py-1.5 text-[11px] text-slate-600 transition ${
                                norm && !matches ? "opacity-40" : ""
                              }`}
                            >
                              <div className="flex flex-wrap items-center gap-1.5 leading-relaxed">
                                <span className="shrink-0 rounded bg-sky-100/80 px-1.5 py-0.5 text-[10px] font-medium text-sky-800">
                                  数值说明
                                </span>
                                <span>
                                  {highlight(
                                    item.missing_reason ||
                                      "原文仅作定性要求，未提供具体数字门槛，不作主观推算。"
                                  )}
                                </span>
                              </div>
                              {(item.location || item.notice_version) && (
                                <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[10px] text-slate-400">
                                  {item.location && <span>备注：{highlight(item.location)}</span>}
                                  {item.notice_version && <span>版本：{item.notice_version}</span>}
                                </div>
                              )}
                            </div>
                          );
                        }

                        return (
                          <div
                            key={`${fieldPath}-${idx}`}
                            className={`rounded border-l-2 py-1.5 pl-2.5 pr-2 transition ${
                              norm && !matches
                                ? "opacity-40"
                                : item.conflict_flag
                                  ? "border-amber-500 bg-amber-50/60"
                                  : item.is_missing || !item.quote
                                    ? "border-slate-300 bg-slate-50"
                                    : isQualitativeField
                                      ? "border-sky-500 bg-slate-50/70"
                                      : "border-sysu-600 bg-slate-50/70"
                            }`}
                          >
                            {item.is_missing || !item.quote ? (
                              <div className="text-slate-700">
                                <span className="mr-1.5 rounded bg-slate-200 px-1.5 py-0.5 text-[10px] font-medium text-slate-700">
                                  原文未提及
                                </span>
                                <span>
                                  {highlight(
                                    item.missing_reason || "原文未提及，绝不虚构摘录。"
                                  )}
                                </span>
                              </div>
                            ) : (
                              <blockquote className="leading-relaxed text-slate-700">
                                {item.conflict_flag && (
                                  <span className="mr-1.5 rounded bg-amber-200 px-1.5 py-0.5 text-[10px] font-semibold text-amber-900">
                                    冲突证据并列保留
                                  </span>
                                )}
                                <span className="mr-1 text-[10px] font-medium text-slate-400">
                                  原文摘录：
                                </span>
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
                );
              })}
            </div>
          )}

          {missingEntries.length > 0 && (
            <div className="rounded-md border border-slate-200 bg-white p-2.5">
              <div className="font-semibold text-slate-700">
                无明确数值门槛 / 原文未提及字段说明
              </div>
              <ul className="mt-1.5 space-y-1 text-slate-600">
                {missingEntries.map(([field, reason]) => {
                  const cnLabel = fieldPathLabel(field);
                  const fieldSummary = getStructuredFieldSummary(projectRecord, field, evidence);
                  const isQual = fieldSummary?.kind === "qualitative";
                  const matches =
                    !norm || `${cnLabel} ${field} ${reason}`.toLowerCase().includes(norm);
                  return (
                    <li
                      key={field}
                      className={`flex flex-wrap items-baseline gap-1.5 ${
                        norm && !matches ? "opacity-40" : ""
                      }`}
                    >
                      <span
                        className={`shrink-0 rounded px-1.5 py-0.5 text-[10px] font-medium ${
                          isQual
                            ? "bg-sky-100/80 text-sky-800"
                            : "bg-slate-100 text-slate-600"
                        }`}
                      >
                        {isQual ? "定性无数值线" : "原文未提及"}
                      </span>
                      <span className="font-medium text-slate-800">{cnLabel}</span>
                      <span>：{highlight(reason)}</span>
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
