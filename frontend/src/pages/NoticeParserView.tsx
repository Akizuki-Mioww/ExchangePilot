import { useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  FileText,
  FileUp,
  Info,
  PlusCircle,
  Sparkles,
  X,
} from "lucide-react";
import { EvidenceCard } from "../components/EvidenceCard";
import { RiskBadge } from "../components/StatusBadge";
import { LANG_LEVEL_OPTIONS, LANG_OPTIONS } from "../constants/languages";
import { fetchSampleNotice } from "../services/api";
import type {
  LanguageOption,
  ParseNoticeResponse,
  ProjectRecord,
  SampleNoticeFixture,
  TriState,
} from "../types";

const ALLOWED_UPLOAD_EXTENSIONS = [
  ".pdf",
  ".docx",
  ".xlsx",
  ".txt",
  ".png",
  ".jpg",
  ".jpeg",
  ".webp",
] as const;

const ACCEPT_FILE_EXTENSIONS = ALLOWED_UPLOAD_EXTENSIONS.join(",");

function getFileExtension(fileName: string): string {
  const dotIdx = fileName.lastIndexOf(".");
  return dotIdx >= 0 ? fileName.slice(dotIdx).toLowerCase() : "";
}

interface NoticeParserViewProps {
  sampleNotice: SampleNoticeFixture | null;
  setSampleNotice: (fixture: SampleNoticeFixture) => void;
  parseResult: ParseNoticeResponse | null;
  parseLoading: boolean;
  aiOnline: boolean;
  onParseNotice: (opts: {
    file?: File | null;
    rawText?: string;
    sourceUrl?: string;
    noticeVersion?: string;
    useCachedSample?: boolean;
  }) => Promise<void>;
  onAddSessionProject: (project: ProjectRecord) => Promise<void>;
}

export function NoticeParserView({
  sampleNotice,
  setSampleNotice,
  parseResult,
  parseLoading,
  aiOnline,
  onParseNotice,
  onAddSessionProject,
}: NoticeParserViewProps) {
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [fileValidationError, setFileValidationError] = useState<string | null>(null);
  const [rawText, setRawText] = useState<string>(sampleNotice?.raw_text ?? "");
  const [sourceUrl, setSourceUrl] = useState<string>(sampleNotice?.source_url ?? "");
  const [noticeVersion, setNoticeVersion] = useState<string>(
    sampleNotice?.notice_version ?? ""
  );
  const [draft, setDraft] = useState<ProjectRecord | null>(
    parseResult?.draft_project ?? null
  );

  useEffect(() => {
    if (sampleNotice) {
      setRawText(sampleNotice.raw_text);
      setSourceUrl(sampleNotice.source_url);
      setNoticeVersion(sampleNotice.notice_version);
    }
  }, [sampleNotice]);

  useEffect(() => {
    setDraft(parseResult?.draft_project ?? null);
  }, [parseResult]);

  const handleLoadSampleNoticeText = async () => {
    const fixture = await fetchSampleNotice();
    setSampleNotice(fixture);
    setSelectedFile(null);
    setFileValidationError(null);
    setRawText(fixture.raw_text);
    setSourceUrl(fixture.source_url);
    setNoticeVersion(fixture.notice_version);
  };

  const handleFileChange = (file: File | null) => {
    if (!file) {
      setSelectedFile(null);
      setFileValidationError(null);
      return;
    }

    const ext = getFileExtension(file.name);
    if (ext === ".xls") {
      setSelectedFile(null);
      setFileValidationError("暂不支持旧版 .xls 格式，请先另存为 .xlsx 后重新上传。");
      return;
    }

    if (
      !ALLOWED_UPLOAD_EXTENSIONS.includes(
        ext as (typeof ALLOWED_UPLOAD_EXTENSIONS)[number]
      )
    ) {
      setSelectedFile(null);
      setFileValidationError(
        `不支持的文件格式「${ext || "无后缀"}」，仅允许上传：${ALLOWED_UPLOAD_EXTENSIONS.join(" / ")}。`
      );
      return;
    }

    setFileValidationError(null);
    setSelectedFile(file);
  };

  const updateLangReq = (index: number, patch: Partial<LanguageOption>) => {
    const list = draft?.language_requirements ?? [];
    setDraft({
      ...(draft as ProjectRecord),
      language_requirements: list.map((opt, i) =>
        i === index ? { ...opt, ...patch } : opt
      ),
    });
  };

  const addLangReq = () => {
    setDraft({
      ...(draft as ProjectRecord),
      language_requirements: [
        ...(draft?.language_requirements ?? []),
        { test_type: "IELTS", min_total: null, min_subscores: {}, raw_text: null },
      ],
    });
  };

  const removeLangReq = (index: number) => {
    setDraft({
      ...(draft as ProjectRecord),
      language_requirements: (draft?.language_requirements ?? []).filter(
        (_, i) => i !== index
      ),
    });
  };

  return (
    <div className="space-y-5">
      {/* Workflow Guide Banner */}
      <div className="rounded-xl border border-slate-200 bg-white px-4 py-3 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
          <div className="font-semibold text-slate-900">
            新通知解析与人工复核流程（安全隔离：确认后仅加入本次会话比对，绝不污染公共项目库）
          </div>
          <span
            className={`rounded-full px-2.5 py-0.5 font-medium ${
              aiOnline
                ? "bg-emerald-50 text-emerald-700"
                : "bg-amber-50 text-amber-800"
            }`}
          >
            {aiOnline
              ? "已检测到 API Key · 支持实时 AI 解析"
              : "无 API Key 模式 · 实时解析将提示不可用，可加载明确标注的预存样例"}
          </span>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        {/* Left: Upload / Paste Notice */}
        <section className="space-y-4 rounded-xl border border-slate-200 bg-white p-4 shadow-sm lg:col-span-5">
          <div className="flex items-center justify-between">
            <h2 className="flex items-center gap-1.5 text-sm font-semibold text-slate-900">
              <FileUp className="h-4 w-4 text-sysu-600" />
              上传新通知（PDF / Word / Excel / 图片 / 文本）
            </h2>
            <button
              type="button"
              onClick={handleLoadSampleNoticeText}
              className="rounded-md border border-sysu-600/30 bg-sysu-50 px-2.5 py-1 text-xs font-medium text-sysu-700 hover:bg-sysu-100"
            >
              填入样例通知文本
            </button>
          </div>

          <label className="flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed border-slate-300 bg-slate-50/70 px-4 py-5 text-center transition hover:border-sysu-600 hover:bg-sysu-50/30">
            <FileText className="h-7 w-7 text-slate-400" />
            <span className="mt-2 text-xs font-semibold text-slate-700">
              {selectedFile
                ? `已选择文件：${selectedFile.name}`
                : "点击选择 PDF / Word / Excel (.xlsx) / 图片 / 文本文件"}
            </span>
            <span className="mt-1 text-[11px] leading-relaxed text-slate-500">
              支持 .pdf、.docx、.xlsx、.txt、.png、.jpg、.jpeg、.webp；图片与扫描件 PDF 经云端视觉识别后须人工复核 GPA、语言小分及截止日期
            </span>
            <input
              type="file"
              accept={ACCEPT_FILE_EXTENSIONS}
              className="hidden"
              onChange={(e) => {
                const file = e.target.files?.[0] ?? null;
                handleFileChange(file);
                e.target.value = "";
              }}
            />
          </label>

          {selectedFile && (
            <div className="flex items-center justify-between rounded-lg border border-sysu-200 bg-sysu-50/60 px-3 py-1.5 text-xs text-sysu-900">
              <span className="truncate font-mono text-[11px]">待解析文件：{selectedFile.name}</span>
              <button
                type="button"
                onClick={() => handleFileChange(null)}
                className="ml-2 inline-flex shrink-0 items-center gap-0.5 rounded px-1.5 py-0.5 text-[11px] font-medium text-slate-600 hover:bg-white hover:text-slate-900"
              >
                <X className="h-3 w-3" />
                清除
              </button>
            </div>
          )}

          {fileValidationError && (
            <div className="flex items-start gap-2 rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-900">
              <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-600" />
              <span>{fileValidationError}</span>
            </div>
          )}

          <div className="grid grid-cols-1 gap-2.5 text-xs sm:grid-cols-2">
            <div>
              <label className="mb-1 block font-medium text-slate-600">原始来源链接（可选）</label>
              <input
                type="text"
                value={sourceUrl}
                onChange={(e) => setSourceUrl(e.target.value)}
                placeholder="https://jwb.sysu.edu.cn/..."
                className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 focus:border-sysu-600 focus:outline-none"
              />
            </div>
            <div>
              <label className="mb-1 block font-medium text-slate-600">通知版本/附件标识</label>
              <input
                type="text"
                value={noticeVersion}
                onChange={(e) => setNoticeVersion(e.target.value)}
                placeholder="如 2026秋通知 v1.0"
                className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 focus:border-sysu-600 focus:outline-none"
              />
            </div>
          </div>

          <div className="text-xs">
            <label className="mb-1 block font-medium text-slate-600">
              或直接粘贴通知正文文本
            </label>
            <textarea
              rows={9}
              value={rawText}
              onChange={(e) => setRawText(e.target.value)}
              placeholder="在此粘贴学校教务部或学院官网的国际交换选拔通知正文..."
              className="w-full rounded-lg border border-slate-300 p-2.5 font-mono text-xs leading-relaxed focus:border-sysu-600 focus:outline-none"
            />
          </div>

          <div className="flex flex-col gap-2 sm:flex-row">
            <button
              type="button"
              disabled={parseLoading}
              onClick={() =>
                void onParseNotice({
                  file: selectedFile,
                  rawText,
                  sourceUrl,
                  noticeVersion,
                  useCachedSample: false,
                })
              }
              className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg bg-sysu-600 px-3 py-2 text-xs font-semibold text-white hover:bg-sysu-700 disabled:opacity-60"
            >
              <Sparkles className="h-3.5 w-3.5" />
              {parseLoading ? "解析中..." : "执行实时 AI 结构化解析"}
            </button>

            <button
              type="button"
              disabled={parseLoading}
              onClick={() =>
                void onParseNotice({
                  useCachedSample: true,
                })
              }
              className="inline-flex items-center justify-center gap-1.5 rounded-lg border border-indigo-300 bg-indigo-50 px-3 py-2 text-xs font-semibold text-indigo-800 hover:bg-indigo-100 disabled:opacity-60"
            >
              加载预存样例解析结果
            </button>
          </div>
        </section>

        {/* Right: Structured Review & Evidence */}
        <section className="space-y-4 rounded-xl border border-slate-200 bg-white p-4 shadow-sm lg:col-span-7">
          <h2 className="text-sm font-semibold text-slate-900">
            结构化抽取结果、不确定项高亮与人工复核
          </h2>

          {!parseResult ? (
            <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50 p-10 text-center text-xs text-slate-500">
              请在左侧上传通知文件或粘贴正文后点击解析；若无 API Key，可直接点击
              <strong className="text-indigo-700">「加载预存样例解析结果」</strong>
              体验复核与会话比对流程。
            </div>
          ) : (
            <div className="space-y-4">
              {/* Parse Mode Banner */}
              <div
                className={`rounded-lg border p-3 text-xs ${
                  parseResult.mode === "LIVE_AI" && !parseResult.needs_manual_review
                    ? "border-emerald-200 bg-emerald-50 text-emerald-900"
                    : parseResult.mode === "CACHED_SAMPLE"
                      ? "border-indigo-200 bg-indigo-50 text-indigo-950"
                      : "border-amber-300 bg-amber-50 text-amber-950"
                }`}
              >
                <div className="flex flex-wrap items-center justify-between gap-2 font-semibold">
                  <span className="inline-flex items-center gap-1.5">
                    {parseResult.mode === "LIVE_AI" && !parseResult.needs_manual_review ? (
                      <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                    ) : parseResult.mode === "CACHED_SAMPLE" ? (
                      <Info className="h-4 w-4 text-indigo-600" />
                    ) : (
                      <AlertTriangle className="h-4 w-4 text-amber-600" />
                    )}
                    {parseResult.source_label}
                  </span>
                  <div className="flex items-center gap-2">
                    {parseResult.needs_manual_review && (
                      <span className="rounded-full bg-amber-200/80 px-2 py-0.5 text-[10px] font-bold text-amber-950">
                        需人工重点复核
                      </span>
                    )}
                    {parseResult.file_name && (
                      <span className="font-mono text-[11px] opacity-80">
                        {parseResult.file_name}
                      </span>
                    )}
                  </div>
                </div>
                <p className="mt-1.5 leading-relaxed">{parseResult.message}</p>
                {parseResult.needs_manual_review && (
                  <p className="mt-1.5 font-medium text-amber-900">
                    请重点人工复核：GPA 边界与分制、语言总分与写作小分、网申/语言截止日期；
                    逐条确认下方不确定项并修正表单后，再「确认人工复核并加入本次会话比对」。
                  </p>
                )}

                {parseResult.mode === "UNAVAILABLE_NO_KEY" && (
                  <button
                    type="button"
                    onClick={() => void onParseNotice({ useCachedSample: true })}
                    className="mt-2.5 inline-flex items-center gap-1 rounded-md bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700"
                  >
                    立即加载明确标注的预存样例解析结果
                  </button>
                )}
              </div>

              {parseResult.warnings.length > 0 && (
                <ul className="list-disc space-y-1 rounded-lg border border-slate-200 bg-slate-50 px-6 py-2.5 text-xs text-slate-600">
                  {parseResult.warnings.map((w, idx) => (
                    <li key={idx}>{w}</li>
                  ))}
                </ul>
              )}

              {/* Uncertain Fields Highlight */}
              {parseResult.uncertain_fields.length > 0 && (
                <div className="rounded-lg border border-amber-300 bg-amber-50/70 p-3 text-xs">
                  <div className="mb-2 flex items-center gap-1.5 font-semibold text-amber-900">
                    <AlertTriangle className="h-4 w-4 text-amber-600" />
                    待人工重点复核的不确定项 / 冲突条款（{parseResult.uncertain_fields.length} 项）
                  </div>
                  <div className="space-y-2">
                    {parseResult.uncertain_fields.map((item, idx) => (
                      <div
                        key={idx}
                        className="flex items-start justify-between gap-2 rounded border border-amber-200 bg-white p-2"
                      >
                        <div>
                          <code className="rounded bg-amber-100 px-1.5 py-0.5 text-[11px] font-semibold text-amber-900">
                            {item.field_path}
                          </code>
                          <p className="mt-1 text-slate-700">{item.reason}</p>
                        </div>
                        <RiskBadge level={item.severity} />
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* Manual Review Editable Form */}
              {draft && (
                <div className="space-y-3 rounded-lg border border-slate-200 bg-slate-50/50 p-3.5 text-xs">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="font-semibold text-slate-900">
                      人工复核表单（可直接修正抽取字段）
                    </div>
                    <code className="rounded bg-slate-200 px-1.5 py-0.5 text-[11px] text-slate-700">
                      {draft.project_id}
                    </code>
                  </div>

                  <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
                    <div>
                      <label className="mb-1 block font-medium text-slate-600">交换院校</label>
                      <input
                        type="text"
                        value={draft.university}
                        onChange={(e) => setDraft({ ...draft, university: e.target.value })}
                        className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5"
                      />
                    </div>
                    <div>
                      <label className="mb-1 block font-medium text-slate-600">国家/地区</label>
                      <input
                        type="text"
                        value={draft.country_region}
                        onChange={(e) => setDraft({ ...draft, country_region: e.target.value })}
                        className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5"
                      />
                    </div>

                    <div>
                      <label className="mb-1 block font-medium text-slate-600">交换学期</label>
                      <input
                        type="text"
                        value={draft.academic_term}
                        onChange={(e) => setDraft({ ...draft, academic_term: e.target.value })}
                        className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5"
                      />
                    </div>
                    <div>
                      <label className="mb-1 block font-medium text-slate-600">最低 GPA（4.0分制）</label>
                      <input
                        type="number"
                        step="0.1"
                        value={draft.gpa_requirement?.min_gpa ?? ""}
                        onChange={(e) =>
                          setDraft({
                            ...draft,
                            gpa_requirement: {
                              ...(draft.gpa_requirement ?? {
                                min_gpa: null,
                                scale: 4.0,
                                scale_label: "4.0分制",
                                raw_text: null,
                              }),
                              min_gpa: e.target.value === "" ? null : Number(e.target.value),
                            },
                          })
                        }
                        className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5"
                      />
                    </div>

                    <div>
                      <label className="mb-1 block font-medium text-slate-600">网申截止日期</label>
                      <input
                        type="date"
                        value={draft.application_deadline ?? ""}
                        onChange={(e) =>
                          setDraft({ ...draft, application_deadline: e.target.value || null })
                        }
                        className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5"
                      />
                    </div>
                    <div>
                      <label className="mb-1 block font-medium text-slate-600">是否允许补交语言</label>
                      <select
                        value={draft.allow_late_language}
                        onChange={(e) =>
                          setDraft({
                            ...draft,
                            allow_late_language: e.target.value as TriState,
                          })
                        }
                        className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5"
                      >
                        <option value="是">是</option>
                        <option value="否">否</option>
                        <option value="未知">未知</option>
                      </select>
                    </div>
                  </div>

                  {/* Language requirements (editable — most critical for vision-parsed docs) */}
                  <div>
                    <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2">
                      <label className="font-medium text-slate-600">
                        外语要求（可增删修正，重点复核总分与写作小分）
                      </label>
                      <button
                        type="button"
                        onClick={addLangReq}
                        className="rounded-md border border-dashed border-slate-300 bg-white px-2 py-0.5 text-[11px] font-medium text-slate-600 hover:border-sysu-600 hover:text-sysu-700"
                      >
                        + 添加语种
                      </button>
                    </div>
                    <div className="space-y-1.5">
                      {(draft.language_requirements ?? []).map((opt, index) => {
                        const matchedLang = LANG_OPTIONS.find(
                          (l) =>
                            l.value.toLowerCase() === (opt.test_type || "").trim().toLowerCase()
                        );
                        const selectValue = matchedLang ? matchedLang.value : opt.test_type;
                        const levelOpts = LANG_LEVEL_OPTIONS[selectValue];
                        return (
                        <div
                          key={index}
                          className="grid grid-cols-12 items-center gap-1.5 rounded-lg border border-slate-200 bg-white p-1.5"
                        >
                          <select
                            value={selectValue}
                            onChange={(e) => {
                              const nextType = e.target.value;
                              const nextLevels = LANG_LEVEL_OPTIONS[nextType];
                              updateLangReq(index, {
                                test_type: nextType,
                                min_total: nextLevels ? null : opt.min_total,
                                min_level: nextLevels
                                  ? (nextLevels[1]?.value ?? nextLevels[0]?.value ?? null)
                                  : null,
                                min_subscores: nextLevels ? {} : opt.min_subscores,
                              });
                            }}
                            aria-label="语种类型"
                            className="col-span-12 rounded-lg border border-slate-300 px-2 py-1.5 sm:col-span-4"
                          >
                            {!matchedLang && opt.test_type && (
                              <option value={opt.test_type}>{opt.test_type}</option>
                            )}
                            {LANG_OPTIONS.map((l) => (
                              <option key={l.value} value={l.value}>
                                {l.label}
                              </option>
                            ))}
                          </select>
                          {levelOpts ? (
                            <select
                              value={opt.min_level ?? ""}
                              aria-label="最低等级要求"
                              onChange={(e) =>
                                updateLangReq(index, {
                                  min_level: e.target.value || null,
                                  min_total: null,
                                })
                              }
                              className="col-span-10 w-full rounded-lg border border-slate-300 bg-white px-2 py-1.5 sm:col-span-6"
                            >
                              <option value="">请选择最低等级</option>
                              {levelOpts.map((lv) => (
                                <option key={lv.value} value={lv.value}>
                                  {lv.label}及以上
                                </option>
                              ))}
                            </select>
                          ) : (
                            <>
                              <input
                                type="number"
                                step="0.5"
                                min={0}
                                placeholder="总分最低"
                                aria-label="总分最低要求"
                                value={opt.min_total ?? ""}
                                onChange={(e) =>
                                  updateLangReq(index, {
                                    min_total:
                                      e.target.value === "" ? null : Number(e.target.value),
                                  })
                                }
                                className="col-span-5 w-full rounded-lg border border-slate-300 px-2 py-1.5 sm:col-span-3"
                              />
                              <input
                                type="number"
                                step="0.5"
                                min={0}
                                placeholder="写作最低"
                                aria-label="写作单项最低要求"
                                value={opt.min_subscores?.writing ?? ""}
                                onChange={(e) => {
                                  const nextSubscores = { ...(opt.min_subscores ?? {}) };
                                  if (e.target.value === "") {
                                    delete nextSubscores.writing;
                                  } else {
                                    nextSubscores.writing = Number(e.target.value);
                                  }
                                  updateLangReq(index, { min_subscores: nextSubscores });
                                }}
                                className="col-span-5 w-full rounded-lg border border-slate-300 px-2 py-1.5 sm:col-span-3"
                              />
                            </>
                          )}
                          <button
                            type="button"
                            onClick={() => removeLangReq(index)}
                            title="删除该语种要求"
                            className="col-span-2 rounded-md border border-slate-300 bg-white px-1 py-1.5 text-slate-500 hover:border-rose-300 hover:bg-rose-50 hover:text-rose-600 sm:col-span-2"
                          >
                            <X className="mx-auto h-3.5 w-3.5" />
                          </button>
                        </div>
                        );
                      })}
                      {!draft.language_requirements?.length && (
                        <p className="text-[11px] text-slate-400">
                          暂无外语要求条目，可点击「+ 添加语种」补录。
                        </p>
                      )}
                    </div>
                  </div>

                  <div>
                    <label className="mb-1 block font-medium text-slate-600">
                      冲突说明 / 复核备注（留空表示您已核实无冲突）
                    </label>
                    <textarea
                      rows={2}
                      value={draft.conflict_note ?? ""}
                      onChange={(e) =>
                        setDraft({ ...draft, conflict_note: e.target.value || null })
                      }
                      className="w-full rounded-lg border border-slate-300 bg-white p-2"
                    />
                  </div>

                  <EvidenceCard
                    projectId={draft.project_id}
                    evidence={draft.evidence}
                    missingReasons={draft.missing_reasons}
                    conflictNote={draft.conflict_note}
                    defaultOpen
                  />

                  <div className="pt-2">
                    <button
                      type="button"
                      onClick={() => void onAddSessionProject(draft)}
                      className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2.5 text-xs font-semibold text-white shadow-sm hover:bg-indigo-700"
                    >
                      <PlusCircle className="h-4 w-4" />
                      确认人工复核并加入本次会话比对（不写入公共库）
                    </button>
                  </div>
                </div>
              )}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
