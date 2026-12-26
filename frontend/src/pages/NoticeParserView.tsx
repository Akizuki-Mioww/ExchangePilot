import { useEffect, useMemo, useRef, useState, type DragEvent } from "react";
import {
  AlertTriangle,
  ArrowRight,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  ClipboardPaste,
  Copy,
  Download,
  ExternalLink,
  FileText,
  FileUp,
  Globe,
  Info,
  Loader2,
  Paperclip,
  PlusCircle,
  ShieldCheck,
  Sparkles,
  Square,
  X,
} from "lucide-react";
import { EvidenceCard } from "../components/EvidenceCard";
import { RiskBadge } from "../components/StatusBadge";
import { fieldPathLabel } from "../constants/fieldLabels";
import { LANG_LEVEL_OPTIONS, LANG_OPTIONS, SUBSCORE_FIELDS } from "../constants/languages";
import {
  cancelJwxtSession,
  captureJwxtCurrent,
  fetchPublicNoticeUrl,
  fetchSampleNotice,
  finishJwxtSession,
  getJwxtSession,
  startJwxtSession,
} from "../services/api";
import type {
  ApplicationStatus,
  EligibleStudentsRule,
  FetchedAttachment,
  FetchPublicUrlResponse,
  JwxtFetchedNoticeItem,
  JwxtSessionResponse,
  LanguageOption,
  ParseNoticeResponse,
  ProjectRecord,
  ProjectType,
  SampleNoticeFixture,
  TriState,
} from "../types";

const GRADE_QUICK_OPTIONS = ["大一", "大二", "大三", "大四"] as const;

function splitListInput(raw: string): string[] {
  return raw
    .split(/[、,，;；/]+/)
    .map((s) => s.trim())
    .filter(Boolean);
}

function scaleLabelFor(scale: number | null): string | null {
  if (scale === 4) return "4.0分制";
  if (scale === 5) return "5.0分制";
  if (scale === 100) return "百分制";
  return null;
}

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

const DEFAULT_JWXT_ENTRY_URL = "https://jwxt.sysu.edu.cn/";
const DEFAULT_JWXT_SECTION_KEYWORD = "学生交流公告 / 教务部公告";
const DEFAULT_JWXT_NOTICE_KEYWORDS = "交换、交流、选派、赴境外、赴国（境）外";

const JWXT_TERMINAL_STATUSES = new Set([
  "COMPLETED",
  "CANCELLED",
  "TIMEOUT",
  "ERROR",
  "DEPENDENCY_MISSING",
]);

function buildNoticeVersionTag(
  publishedDate: string | null,
  title: string | null,
  fallbackLabel: string
): string {
  const cleanTitle = (title ?? "").trim();
  const shortTitle =
    cleanTitle.length > 26 ? `${cleanTitle.slice(0, 26)}…` : cleanTitle;
  if (publishedDate && shortTitle) return `${publishedDate} · ${shortTitle}`;
  if (publishedDate) return `${publishedDate} ${fallbackLabel}`;
  if (shortTitle) return shortTitle;
  return fallbackLabel;
}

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
  onAddSessionProject: (
    project: ProjectRecord,
    options?: { stayOnParser?: boolean }
  ) => Promise<void>;
  onGoToWorkbench?: () => void;
}

export function NoticeParserView({
  sampleNotice,
  setSampleNotice,
  parseResult,
  parseLoading,
  aiOnline,
  onParseNotice,
  onAddSessionProject,
  onGoToWorkbench,
}: NoticeParserViewProps) {
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [isDraggingFile, setIsDraggingFile] = useState<boolean>(false);
  const [pastedImageHint, setPastedImageHint] = useState<boolean>(false);
  const [imagePreviewUrl, setImagePreviewUrl] = useState<string | null>(null);
  const [fileValidationError, setFileValidationError] = useState<string | null>(null);
  const [rawText, setRawText] = useState<string>(sampleNotice?.raw_text ?? "");
  const [sourceUrl, setSourceUrl] = useState<string>(sampleNotice?.source_url ?? "");
  const [noticeVersion, setNoticeVersion] = useState<string>(
    sampleNotice?.notice_version ?? ""
  );
  const [draft, setDraft] = useState<ProjectRecord | null>(
    parseResult?.draft_project ?? null
  );
  const [collegesInput, setCollegesInput] = useState<string>(
    (parseResult?.draft_project?.eligible_students?.colleges ?? []).join("、")
  );
  const [majorsInput, setMajorsInput] = useState<string>(
    (parseResult?.draft_project?.eligible_students?.majors ?? []).join("、")
  );
  const [gradesInput, setGradesInput] = useState<string>(
    (parseResult?.draft_project?.eligible_students?.grades ?? []).join("、")
  );

  // Fetched notice result metadata & attachments (from interactive JWXT capture)
  const [fetchedAttachments, setFetchedAttachments] = useState<FetchedAttachment[]>([]);
  const [fetchedComplianceNote, setFetchedComplianceNote] = useState<string | null>(null);
  const [fetchedMetaLabel, setFetchedMetaLabel] = useState<string | null>(null);

  // Module B: Interactive JWXT local popup self-login state
  const [jwxtExpanded, setJwxtExpanded] = useState<boolean>(false);
  const [jwxtShowConfig, setJwxtShowConfig] = useState<boolean>(false);
  const [jwxtEntryUrl, setJwxtEntryUrl] = useState<string>(DEFAULT_JWXT_ENTRY_URL);
  const [jwxtSectionKeyword, setJwxtSectionKeyword] = useState<string>(
    DEFAULT_JWXT_SECTION_KEYWORD
  );
  const [jwxtKeywordsInput, setJwxtKeywordsInput] = useState<string>(
    DEFAULT_JWXT_NOTICE_KEYWORDS
  );
  const [jwxtSession, setJwxtSession] = useState<JwxtSessionResponse | null>(null);
  const [jwxtActionLoading, setJwxtActionLoading] = useState<boolean>(false);
  const [jwxtError, setJwxtError] = useState<string | null>(null);
  const [copiedInstallHint, setCopiedInstallHint] = useState<boolean>(false);
  const [activeJwxtItemIndex, setActiveJwxtItemIndex] = useState<number>(0);
  const [addedJwxtIndices, setAddedJwxtIndices] = useState<number[]>([]);
  const [lastParsedSignature, setLastParsedSignature] = useState<string | null>(null);
  const appliedJwxtCaptureKeyRef = useRef<string | null>(null);

  // Module A (Fallback): Public SYSU notice URL fetch (zero extra dependencies)
  const [publicUrlExpanded, setPublicUrlExpanded] = useState<boolean>(false);
  const [publicUrlInput, setPublicUrlInput] = useState<string>("");
  const [publicFetchLoading, setPublicFetchLoading] = useState<boolean>(false);
  const [publicFetchResult, setPublicFetchResult] =
    useState<FetchPublicUrlResponse | null>(null);
  const [publicFetchError, setPublicFetchError] = useState<string | null>(null);

  const currentInputSignature = useMemo(() => {
    if (selectedFile) {
      return `file:${selectedFile.name}:${selectedFile.size}:${selectedFile.lastModified}`;
    }
    const trimmed = rawText.trim();
    return `text:${trimmed.length}:${trimmed.slice(0, 120)}:${trimmed.slice(-40)}`;
  }, [selectedFile, rawText]);

  const isDraftStale = Boolean(
    parseResult &&
      !parseLoading &&
      lastParsedSignature !== null &&
      lastParsedSignature !== currentInputSignature
  );

  // Manage object URL lifecycle for image file / clipboard screenshot previews
  useEffect(() => {
    if (!selectedFile || !selectedFile.type.startsWith("image/")) {
      setImagePreviewUrl(null);
      return;
    }
    const url = URL.createObjectURL(selectedFile);
    setImagePreviewUrl(url);
    return () => {
      URL.revokeObjectURL(url);
    };
  }, [selectedFile]);

  const loadJwxtItemIntoForm = (
    item: {
      title: string | null;
      published_date: string | null;
      source_url: string | null;
      raw_text: string;
      attachments: FetchedAttachment[];
    },
    complianceNote: string,
    totalCount: number,
    indexOneBased?: number
  ) => {
    setSelectedFile(null);
    setFileValidationError(null);
    setRawText(item.raw_text);
    if (item.source_url) {
      setSourceUrl(item.source_url);
    }
    setNoticeVersion(
      buildNoticeVersionTag(item.published_date, item.title, "教务系统拉取")
    );
    setFetchedAttachments(item.attachments ?? []);
    setFetchedComplianceNote(complianceNote);
    const seqSuffix =
      totalCount > 1 && indexOneBased ? `（当前载入第 ${indexOneBased} / ${totalCount} 条）` : "";
    setFetchedMetaLabel(
      `教务系统弹窗自登录已拉取 ${totalCount} 条${seqSuffix}` +
        (item.published_date ? ` · 发布于 ${item.published_date}` : "")
    );
  };

  useEffect(() => {
    if (sampleNotice) {
      setRawText(sampleNotice.raw_text);
      setSourceUrl(sampleNotice.source_url);
      setNoticeVersion(sampleNotice.notice_version);
    }
  }, [sampleNotice]);

  // Poll active JWXT interactive session until terminal status
  useEffect(() => {
    const sid = jwxtSession?.session_id;
    if (!sid || JWXT_TERMINAL_STATUSES.has(jwxtSession.status)) {
      return;
    }
    let cancelled = false;
    const timer = window.setInterval(() => {
      void (async () => {
        try {
          const latest = await getJwxtSession(sid);
          if (!cancelled) {
            setJwxtSession(latest);
          }
        } catch (err) {
          if (!cancelled) {
            setJwxtError(err instanceof Error ? err.message : "查询教务拉取进度失败");
          }
        }
      })();
    }, 1200);

    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [jwxtSession?.session_id, jwxtSession?.status]);

  // Auto-backfill form whenever a new notice is captured (both during continuous capture and on completion)
  useEffect(() => {
    if (!jwxtSession?.session_id || !jwxtSession.raw_text || jwxtSession.fetched_count <= 0) {
      return;
    }
    const latestIdx = Math.max(0, (jwxtSession.fetched_items?.length ?? 1) - 1);
    const captureKey = `${jwxtSession.session_id}:${jwxtSession.fetched_count}:${jwxtSession.title ?? ""}:${jwxtSession.raw_text.slice(0, 48)}`;
    if (appliedJwxtCaptureKeyRef.current === captureKey) {
      return;
    }
    appliedJwxtCaptureKeyRef.current = captureKey;
    setActiveJwxtItemIndex(latestIdx);
    loadJwxtItemIntoForm(
      {
        title: jwxtSession.title,
        published_date: jwxtSession.published_date,
        source_url: jwxtSession.source_url,
        raw_text: jwxtSession.raw_text,
        attachments: jwxtSession.attachments ?? [],
      },
      jwxtSession.compliance_note,
      jwxtSession.fetched_count,
      latestIdx + 1
    );
  }, [jwxtSession]);

  const handleStartJwxtSession = async (overrideEntryUrl?: string) => {
    const targetUrl = (overrideEntryUrl ?? jwxtEntryUrl).trim() || DEFAULT_JWXT_ENTRY_URL;
    if (overrideEntryUrl) {
      setJwxtEntryUrl(targetUrl);
    }
    setJwxtExpanded(true);
    setJwxtActionLoading(true);
    setJwxtError(null);
    appliedJwxtCaptureKeyRef.current = null;
    setActiveJwxtItemIndex(0);
    setAddedJwxtIndices([]);
    try {
      const kwList = splitListInput(jwxtKeywordsInput);
      const resp = await startJwxtSession({
        entry_url: targetUrl,
        section_keyword: jwxtSectionKeyword.trim() || DEFAULT_JWXT_SECTION_KEYWORD,
        notice_keywords:
          kwList.length > 0 ? kwList : splitListInput(DEFAULT_JWXT_NOTICE_KEYWORDS),
        timeout_seconds: 600,
        max_items: null,
        keep_open_after_capture: true,
        auto_locate: true,
      });
      setJwxtSession(resp);
    } catch (err) {
      setJwxtError(err instanceof Error ? err.message : "启动教务系统弹窗失败");
    } finally {
      setJwxtActionLoading(false);
    }
  };

  const handleCaptureJwxtCurrent = async () => {
    if (!jwxtSession?.session_id) return;
    setJwxtActionLoading(true);
    setJwxtError(null);
    try {
      const resp = await captureJwxtCurrent(jwxtSession.session_id, true);
      setJwxtSession(resp);
    } catch (err) {
      setJwxtError(err instanceof Error ? err.message : "读取当前页面失败");
    } finally {
      setJwxtActionLoading(false);
    }
  };

  const handleFinishJwxtSession = async () => {
    if (!jwxtSession?.session_id) return;
    setJwxtActionLoading(true);
    setJwxtError(null);
    try {
      const resp = await finishJwxtSession(jwxtSession.session_id);
      setJwxtSession(resp);
    } catch (err) {
      setJwxtError(err instanceof Error ? err.message : "关闭教务窗口失败");
    } finally {
      setJwxtActionLoading(false);
    }
  };

  const handleSelectJwxtFetchedItem = (item: JwxtFetchedNoticeItem, idx: number) => {
    setActiveJwxtItemIndex(idx);
    loadJwxtItemIntoForm(
      item,
      jwxtSession?.compliance_note ??
        "本次由用户本机自主登录后读取公告，不收集或保存 NetID 账号、密码与 Cookie，绝不写入公共项目库。",
      jwxtSession?.fetched_items?.length ?? jwxtSession?.fetched_count ?? 1,
      idx + 1
    );
  };

  const handleCancelJwxtSession = async () => {
    if (!jwxtSession?.session_id) return;
    setJwxtActionLoading(true);
    setJwxtError(null);
    try {
      const resp = await cancelJwxtSession(jwxtSession.session_id);
      setJwxtSession(resp);
    } catch (err) {
      setJwxtError(err instanceof Error ? err.message : "取消拉取会话失败");
    } finally {
      setJwxtActionLoading(false);
    }
  };

  const handleCopyInstallHint = async (hint: string) => {
    try {
      await navigator.clipboard.writeText(hint);
      setCopiedInstallHint(true);
      window.setTimeout(() => setCopiedInstallHint(false), 2000);
    } catch {
      // Clipboard may be unavailable in restricted contexts; command remains selectable.
    }
  };

  const handleFetchPublicUrl = async () => {
    const trimmed = publicUrlInput.trim();
    if (!trimmed) {
      setPublicFetchError("请先输入中大公开通知网页链接（如 https://lingnan.sysu.edu.cn/article/...）。");
      setPublicFetchResult(null);
      return;
    }
    setPublicFetchLoading(true);
    setPublicFetchError(null);
    setPublicFetchResult(null);
    try {
      const resp = await fetchPublicNoticeUrl(trimmed);
      setPublicFetchResult(resp);
      if (resp.status === "OK" && resp.raw_text) {
        setSelectedFile(null);
        setPastedImageHint(false);
        setFileValidationError(null);
        setRawText(resp.raw_text);
        if (resp.source_url) {
          setSourceUrl(resp.source_url);
        }
        setNoticeVersion(
          buildNoticeVersionTag(resp.published_date, resp.title, "公开网页提取")
        );
        setFetchedAttachments(resp.attachments ?? []);
        setFetchedComplianceNote(resp.compliance_note);
        setFetchedMetaLabel(
          "公开官网链接已合规提取 1 条" +
            (resp.published_date ? ` · 发布于 ${resp.published_date}` : "")
        );
      }
    } catch (err) {
      setPublicFetchError(err instanceof Error ? err.message : "提取公开网页通知失败");
    } finally {
      setPublicFetchLoading(false);
    }
  };

  const isJwxtActive = Boolean(
    jwxtSession && !JWXT_TERMINAL_STATUSES.has(jwxtSession.status)
  );

  useEffect(() => {
    const nextDraft = parseResult?.draft_project ?? null;
    setDraft(nextDraft);
    setCollegesInput((nextDraft?.eligible_students?.colleges ?? []).join("、"));
    setMajorsInput((nextDraft?.eligible_students?.majors ?? []).join("、"));
    setGradesInput((nextDraft?.eligible_students?.grades ?? []).join("、"));
  }, [parseResult]);

  const updateEligibleStudents = (patch: Partial<EligibleStudentsRule>) => {
    if (!draft) return;
    const base: EligibleStudentsRule = draft.eligible_students ?? {
      all_colleges: false,
      colleges: [],
      majors: [],
      grades: [],
      raw_text: null,
    };
    setDraft({
      ...draft,
      eligible_students: {
        ...base,
        ...patch,
      },
    });
  };

  const toggleGradeQuickChip = (grade: string) => {
    if (!draft) return;
    const current = draft.eligible_students?.grades ?? [];
    const next = current.includes(grade)
      ? current.filter((g) => g !== grade)
      : [...current, grade];
    setGradesInput(next.join("、"));
    updateEligibleStudents({ grades: next });
  };

  const handleLoadSampleNoticeText = async () => {
    const fixture = await fetchSampleNotice();
    setSampleNotice(fixture);
    setSelectedFile(null);
    setFileValidationError(null);
    setRawText(fixture.raw_text);
    setSourceUrl(fixture.source_url);
    setNoticeVersion(fixture.notice_version);
  };

  const handleFileChange = (file: File | null, fromClipboard = false) => {
    if (!file) {
      setSelectedFile(null);
      setPastedImageHint(false);
      setFileValidationError(null);
      return;
    }

    const ext = getFileExtension(file.name);
    if (ext === ".xls") {
      setSelectedFile(null);
      setPastedImageHint(false);
      setFileValidationError("暂不支持旧版 .xls 格式，请先另存为 .xlsx 后重新上传。");
      return;
    }

    if (
      !ALLOWED_UPLOAD_EXTENSIONS.includes(
        ext as (typeof ALLOWED_UPLOAD_EXTENSIONS)[number]
      )
    ) {
      setSelectedFile(null);
      setPastedImageHint(false);
      setFileValidationError(
        `不支持的文件格式「${ext || "无后缀"}」，仅允许上传：${ALLOWED_UPLOAD_EXTENSIONS.join(" / ")}。`
      );
      return;
    }

    setFileValidationError(null);
    setSelectedFile(file);
    setPastedImageHint(fromClipboard);
  };

  // Global Ctrl+V clipboard screenshot paste while on View 2 (only intercepts image items, never normal text paste)
  useEffect(() => {
    const onWindowPaste = (event: ClipboardEvent) => {
      const items = event.clipboardData?.items;
      if (!items) return;
      for (let i = 0; i < items.length; i += 1) {
        const item = items[i];
        if (!item || !item.type.startsWith("image/")) continue;
        const blob = item.getAsFile();
        if (!blob) continue;
        event.preventDefault();
        const extMap: Record<string, string> = {
          "image/png": ".png",
          "image/jpeg": ".jpg",
          "image/webp": ".webp",
        };
        const ext = extMap[item.type.toLowerCase()] ?? ".png";
        const now = new Date();
        const stamp = [
          now.getFullYear(),
          String(now.getMonth() + 1).padStart(2, "0"),
          String(now.getDate()).padStart(2, "0"),
          "_",
          String(now.getHours()).padStart(2, "0"),
          String(now.getMinutes()).padStart(2, "0"),
          String(now.getSeconds()).padStart(2, "0"),
        ].join("");
        const namedFile = new File([blob], `clipboard_notice_${stamp}${ext}`, {
          type: blob.type || "image/png",
          lastModified: Date.now(),
        });
        handleFileChange(namedFile, true);
        return;
      }
    };
    window.addEventListener("paste", onWindowPaste);
    return () => {
      window.removeEventListener("paste", onWindowPaste);
    };
  }, []);

  const handleDropFile = (event: DragEvent<HTMLLabelElement>) => {
    event.preventDefault();
    event.stopPropagation();
    setIsDraggingFile(false);
    const dropped = event.dataTransfer?.files?.[0] ?? null;
    if (dropped) {
      handleFileChange(dropped, false);
    }
  };

  const triggerLiveParse = async () => {
    setLastParsedSignature(currentInputSignature);
    await onParseNotice({
      file: selectedFile,
      rawText,
      sourceUrl,
      noticeVersion,
      useCachedSample: false,
    });
  };

  const triggerCachedSampleParse = async () => {
    setLastParsedSignature("cached-sample");
    await onParseNotice({
      useCachedSample: true,
    });
  };

  const jwxtItems = jwxtSession?.fetched_items ?? [];
  const nextPendingJwxtIdx = useMemo(() => {
    if (jwxtItems.length <= 1) return -1;
    const addedSet = new Set(addedJwxtIndices);
    for (let i = activeJwxtItemIndex + 1; i < jwxtItems.length; i += 1) {
      if (!addedSet.has(i)) return i;
    }
    for (let i = 0; i < activeJwxtItemIndex; i += 1) {
      if (!addedSet.has(i)) return i;
    }
    return -1;
  }, [jwxtItems, addedJwxtIndices, activeJwxtItemIndex]);

  const labelForJwxtItem = (item: JwxtFetchedNoticeItem, idx: number): string => {
    const fallbackLine =
      (item.raw_text || "")
        .split(/\r?\n/)
        .map((s) => s.trim())
        .find(
          (s) =>
            s.length >= 6 &&
            !/^(?:发布|发表|来源|作者|日期|时间|附件|\d{4}[-/.年])/.test(s)
        ) ?? "";
    return (item.title || fallbackLine || `通知 ${idx + 1}`).slice(0, 22);
  };

  const handleConfirmAndNext = async (targetDraft: ProjectRecord) => {
    const curIdx = activeJwxtItemIndex;
    const nextIdx = nextPendingJwxtIdx;
    await onAddSessionProject(targetDraft, { stayOnParser: true });
    if (jwxtItems.length > 0 && curIdx >= 0 && curIdx < jwxtItems.length) {
      setAddedJwxtIndices((prev) => (prev.includes(curIdx) ? prev : [...prev, curIdx]));
    }
    if (nextIdx >= 0 && jwxtItems[nextIdx]) {
      handleSelectJwxtFetchedItem(jwxtItems[nextIdx], nextIdx);
      window.scrollTo({ top: 0, behavior: "smooth" });
    }
  };

  const handleConfirmAndGoWorkbench = async (targetDraft: ProjectRecord) => {
    const curIdx = activeJwxtItemIndex;
    if (jwxtItems.length > 0 && curIdx >= 0 && curIdx < jwxtItems.length) {
      setAddedJwxtIndices((prev) => (prev.includes(curIdx) ? prev : [...prev, curIdx]));
    }
    await onAddSessionProject(targetDraft);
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
      <div className="surface-card rounded-2xl px-4 py-3.5">
        <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
          <div className="font-semibold text-slate-900">
            新通知解析与人工复核（确认后仅用于本次会话比对，不会改动公共项目库）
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
              : "未配置 API Key · 可先加载预存样例体验，配置后支持实时 AI 解析"}
          </span>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        {/* Left: Upload / Paste Notice */}
        <section className="surface-card space-y-4 rounded-2xl p-4 sm:p-5 lg:col-span-5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="flex items-center gap-1.5 text-sm font-semibold text-slate-900">
              <FileUp className="h-4 w-4 shrink-0 text-sysu-600" />
              上传或粘贴新通知
            </h2>
            <button
              type="button"
              onClick={handleLoadSampleNoticeText}
              className="shrink-0 whitespace-nowrap rounded-lg border border-sysu-600/30 bg-sysu-50 px-2.5 py-1 text-xs font-medium text-sysu-700 hover:bg-sysu-100"
            >
              填入样例通知文本
            </button>
          </div>

          <label
            onDragEnter={(e) => {
              e.preventDefault();
              e.stopPropagation();
              setIsDraggingFile(true);
            }}
            onDragOver={(e) => {
              e.preventDefault();
              e.stopPropagation();
              if (!isDraggingFile) setIsDraggingFile(true);
            }}
            onDragLeave={(e) => {
              e.preventDefault();
              e.stopPropagation();
              if (!e.currentTarget.contains(e.relatedTarget as Node | null)) {
                setIsDraggingFile(false);
              }
            }}
            onDrop={handleDropFile}
            className={`flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed px-4 py-6 text-center transition-colors duration-150 ${
              isDraggingFile
                ? "border-sysu-600 bg-sysu-50/80 ring-2 ring-sysu-500/25"
                : "border-slate-300/90 bg-slate-50/70 hover:border-sysu-600/70 hover:bg-sysu-50/40"
            }`}
          >
            <FileText
              className={`h-7 w-7 ${isDraggingFile ? "text-sysu-600" : "text-slate-400"}`}
            />
            <span className="mt-2 text-xs font-semibold text-slate-700">
              {isDraggingFile
                ? "松开鼠标即可上传该通知文件"
                : selectedFile
                  ? `已选择文件：${selectedFile.name}`
                  : "点击选择、拖拽文件至此，或直接 Ctrl+V 粘贴截图"}
            </span>
            <span className="mt-1 text-[11px] leading-relaxed text-slate-500">
              支持 PDF、Word、Excel（.xlsx）、TXT 及常见图片；图片与扫描件识别后请重点核对 GPA、语言小分和截止日期
            </span>
            <input
              type="file"
              accept={ACCEPT_FILE_EXTENSIONS}
              className="hidden"
              onChange={(e) => {
                const file = e.target.files?.[0] ?? null;
                handleFileChange(file, false);
                e.target.value = "";
              }}
            />
          </label>

          {selectedFile && (
            <div className="space-y-2 rounded-lg border border-sysu-200 bg-sysu-50/60 px-3 py-2 text-xs text-sysu-900">
              <div className="flex items-center justify-between gap-2">
                <span className="inline-flex min-w-0 items-center gap-1.5 truncate font-mono text-[11px]">
                  {pastedImageHint && (
                    <span className="inline-flex shrink-0 items-center gap-0.5 rounded bg-sysu-600 px-1.5 py-0.5 font-sans text-[10px] font-semibold text-white">
                      <ClipboardPaste className="h-2.5 w-2.5" />
                      剪贴板截图
                    </span>
                  )}
                  <span className="truncate">待解析文件：{selectedFile.name}</span>
                </span>
                <button
                  type="button"
                  onClick={() => handleFileChange(null)}
                  className="ml-2 inline-flex shrink-0 items-center gap-0.5 rounded px-1.5 py-0.5 text-[11px] font-medium text-slate-600 hover:bg-white hover:text-slate-900"
                >
                  <X className="h-3 w-3" />
                  清除
                </button>
              </div>
              {imagePreviewUrl && (
                <div className="flex items-center gap-2.5 rounded-md border border-sysu-200/80 bg-white/90 p-1.5">
                  <img
                    src={imagePreviewUrl}
                    alt="待解析截图预览"
                    className="h-14 w-20 shrink-0 rounded object-cover ring-1 ring-slate-200"
                  />
                  <span className="text-[11px] leading-relaxed text-slate-600">
                    已就绪，可直接点击下方「执行实时 AI 结构化解析」进行视觉识别与结构化抽取。
                  </span>
                </div>
              )}
            </div>
          )}

          {fileValidationError && (
            <div className="flex items-start gap-2 rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-900">
              <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-600" />
              <span>{fileValidationError}</span>
            </div>
          )}

          <div className="space-y-2.5 text-xs">
            {/* Lightweight Collapsible Module B Card: Local Interactive JWXT Fetch */}
            <div className="rounded-xl border border-slate-200/90 bg-slate-50/75">
              <button
                type="button"
                aria-expanded={jwxtExpanded}
                onClick={() => setJwxtExpanded((prev) => !prev)}
                className="flex w-full items-center justify-between gap-2 px-3 py-2.5 text-left hover:bg-slate-100/70"
              >
                <div className="min-w-0 space-y-1">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="text-xs font-semibold text-slate-800">
                      教务系统弹窗自登录拉取
                    </span>
                    {isJwxtActive && (
                      <span className="inline-flex items-center gap-1 rounded-full bg-sysu-100 px-2 py-0.5 text-[10px] font-semibold text-sysu-800">
                        <Loader2 className="h-2.5 w-2.5 animate-spin" />
                        进行中{jwxtSession && jwxtSession.fetched_count > 0 ? ` · 已读 ${jwxtSession.fetched_count} 条` : ""}
                      </span>
                    )}
                  </div>
                  <div className="inline-flex items-center gap-1 rounded-md bg-white px-2 py-0.5 text-[10px] font-medium text-emerald-800 ring-1 ring-emerald-200/80">
                    <ShieldCheck className="h-3 w-3 shrink-0 text-emerald-600" />
                    不收集密码 · 本机弹出官方页自登录 · 支持不限次连续读取 · 仅限本次会话
                  </div>
                </div>
                <span className="shrink-0 text-slate-400">
                  {jwxtExpanded ? (
                    <ChevronUp className="h-4 w-4" />
                  ) : (
                    <ChevronDown className="h-4 w-4" />
                  )}
                </span>
              </button>

              {jwxtExpanded && (
                <div className="space-y-2.5 border-t border-slate-200/80 bg-white/75 px-3 py-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <p className="text-[11px] leading-relaxed text-slate-600">
                      会在本机弹出临时无痕窗口供您手动登录 NetID；读取后窗口保持开启，可连续切换读取多条公告，用完点关窗即可清空登录态。
                    </p>
                    <button
                      type="button"
                      onClick={() => setJwxtShowConfig((prev) => !prev)}
                      className="shrink-0 text-[11px] font-medium text-sysu-700 hover:underline"
                    >
                      {jwxtShowConfig ? "收起入口与关键词设置" : "修改入口链接与关键词"}
                    </button>
                  </div>

                  {jwxtShowConfig && (
                    <div className="grid grid-cols-1 gap-2 rounded-lg border border-slate-200 bg-slate-50/80 p-2.5 text-[11px]">
                      <div>
                        <label className="mb-0.5 block font-medium text-slate-600">
                          教务系统入口链接（仅放行 *.sysu.edu.cn）
                        </label>
                        <input
                          type="text"
                          value={jwxtEntryUrl}
                          onChange={(e) => setJwxtEntryUrl(e.target.value)}
                          placeholder={DEFAULT_JWXT_ENTRY_URL}
                          className="w-full rounded-md border border-slate-300 bg-white px-2 py-1 text-xs focus:border-sysu-600 focus:outline-none"
                        />
                      </div>
                      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                        <div>
                          <label className="mb-0.5 block font-medium text-slate-600">
                            优先公告栏目名称
                          </label>
                          <input
                            type="text"
                            value={jwxtSectionKeyword}
                            onChange={(e) => setJwxtSectionKeyword(e.target.value)}
                            placeholder={DEFAULT_JWXT_SECTION_KEYWORD}
                            className="w-full rounded-md border border-slate-300 bg-white px-2 py-1 text-xs focus:border-sysu-600 focus:outline-none"
                          />
                        </div>
                        <div>
                          <label className="mb-0.5 block font-medium text-slate-600">
                            标题匹配关键词（顿号分隔）
                          </label>
                          <input
                            type="text"
                            value={jwxtKeywordsInput}
                            onChange={(e) => setJwxtKeywordsInput(e.target.value)}
                            placeholder={DEFAULT_JWXT_NOTICE_KEYWORDS}
                            className="w-full rounded-md border border-slate-300 bg-white px-2 py-1 text-xs focus:border-sysu-600 focus:outline-none"
                          />
                        </div>
                      </div>
                    </div>
                  )}

                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      disabled={jwxtActionLoading || isJwxtActive}
                      onClick={() => void handleStartJwxtSession()}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-slate-800 px-3 py-1.5 text-xs font-semibold text-white hover:bg-slate-900 disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      {jwxtActionLoading && !isJwxtActive ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <ExternalLink className="h-3.5 w-3.5" />
                      )}
                      弹窗登录并拉取通知
                    </button>

                    {isJwxtActive && (
                      <>
                        <button
                          type="button"
                          disabled={jwxtActionLoading}
                          onClick={() => void handleCaptureJwxtCurrent()}
                          className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                            jwxtSession?.status === "WAITING_USER_OPEN_NOTICE"
                              ? "bg-sysu-600 text-white shadow-sm hover:bg-sysu-700"
                              : "border border-sysu-600/40 bg-sysu-50 text-sysu-800 hover:bg-sysu-100"
                          } disabled:opacity-50`}
                        >
                          <FileText className="h-3.5 w-3.5" />
                          读取当前已打开页面
                        </button>

                        {jwxtSession && jwxtSession.fetched_count > 0 ? (
                          <button
                            type="button"
                            disabled={jwxtActionLoading}
                            onClick={() => void handleFinishJwxtSession()}
                            className="inline-flex items-center gap-1 rounded-lg border border-emerald-300 bg-emerald-50 px-2.5 py-1.5 text-xs font-semibold text-emerald-800 hover:bg-emerald-100 disabled:opacity-50"
                          >
                            <Check className="h-3 w-3" />
                            完成并关闭窗口
                          </button>
                        ) : (
                          <button
                            type="button"
                            disabled={jwxtActionLoading}
                            onClick={() => void handleCancelJwxtSession()}
                            className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-600 hover:border-rose-300 hover:bg-rose-50 hover:text-rose-700 disabled:opacity-50"
                          >
                            <Square className="h-3 w-3" />
                            取消
                          </button>
                        )}
                      </>
                    )}
                  </div>

                  {jwxtError && (
                    <div className="flex items-start gap-1.5 rounded-lg border border-rose-200 bg-rose-50 px-2.5 py-2 text-[11px] text-rose-800">
                      <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-rose-600" />
                      <span>{jwxtError}</span>
                    </div>
                  )}

                  {jwxtSession && (
                    <div
                      className={`space-y-2 rounded-lg border p-2.5 text-[11px] ${
                        jwxtSession.status === "COMPLETED"
                          ? "border-emerald-200 bg-emerald-50/80 text-emerald-950"
                          : jwxtSession.status === "DEPENDENCY_MISSING" ||
                              jwxtSession.status === "WAITING_USER_OPEN_NOTICE"
                            ? "border-amber-300 bg-amber-50/80 text-amber-950"
                            : jwxtSession.status === "ERROR" || jwxtSession.status === "TIMEOUT"
                              ? "border-rose-200 bg-rose-50/80 text-rose-900"
                              : "border-sysu-200 bg-sysu-50/60 text-slate-800"
                      }`}
                    >
                      {/* 3-Step Live Progress Indicator */}
                      {jwxtSession.status !== "DEPENDENCY_MISSING" &&
                        jwxtSession.status !== "CANCELLED" &&
                        jwxtSession.status !== "ERROR" && (
                          <div className="flex flex-wrap items-center gap-1.5 text-[10px] font-semibold">
                            {[
                              {
                                label: "1. 等待本机登录",
                                active:
                                  jwxtSession.status === "STARTING" ||
                                  jwxtSession.status === "WAITING_LOGIN",
                                done:
                                  jwxtSession.status === "SEARCHING_NOTICE" ||
                                  jwxtSession.status === "WAITING_USER_OPEN_NOTICE" ||
                                  jwxtSession.status === "COMPLETED",
                              },
                              {
                                label:
                                  jwxtSession.fetched_count > 0
                                    ? `2. 连续读取通知（已读 ${jwxtSession.fetched_count} 条）`
                                    : "2. 定位并读取通知",
                                active:
                                  jwxtSession.status === "SEARCHING_NOTICE" ||
                                  jwxtSession.status === "WAITING_USER_OPEN_NOTICE",
                                done: jwxtSession.status === "COMPLETED",
                              },
                              {
                                label: "3. 结束并已关窗",
                                active: false,
                                done: jwxtSession.status === "COMPLETED",
                              },
                            ].map((step) => (
                              <span
                                key={step.label}
                                className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 ${
                                  step.done
                                    ? "bg-emerald-600 text-white"
                                    : step.active
                                      ? "bg-sysu-700 text-white"
                                      : "bg-white/80 text-slate-400 ring-1 ring-slate-200"
                                }`}
                              >
                                {step.done ? (
                                  <Check className="h-2.5 w-2.5" />
                                ) : step.active ? (
                                  <Loader2 className="h-2.5 w-2.5 animate-spin" />
                                ) : null}
                                {step.label}
                              </span>
                            ))}
                          </div>
                        )}

                      <p className="leading-relaxed">{jwxtSession.message}</p>

                      {jwxtSession.fetched_items && jwxtSession.fetched_items.length > 1 && (
                        <div className="space-y-1 rounded-md border border-slate-200/80 bg-white/85 p-2">
                          <div className="text-[10px] font-semibold text-slate-600">
                            本次已读取 {jwxtSession.fetched_items.length} 条通知（点击切换填入下方解析框）：
                          </div>
                          <div className="flex flex-wrap gap-1.5">
                            {jwxtSession.fetched_items.map((item, idx) => {
                              const isSelected = idx === activeJwxtItemIndex;
                              const isAdded = addedJwxtIndices.includes(idx);
                              const shortTitle = labelForJwxtItem(item, idx);
                              return (
                                <button
                                  key={`${item.captured_at}-${idx}`}
                                  type="button"
                                  onClick={() => handleSelectJwxtFetchedItem(item, idx)}
                                  className={`inline-flex items-center gap-1 rounded-md px-2 py-1 text-[10px] font-medium transition ${
                                    isSelected
                                      ? "bg-sysu-600 text-white shadow-sm"
                                      : isAdded
                                        ? "bg-emerald-50 text-emerald-800 ring-1 ring-emerald-200 hover:bg-emerald-100"
                                        : "bg-slate-100 text-slate-700 hover:bg-sysu-50 hover:text-sysu-800"
                                  }`}
                                >
                                  <span>#{idx + 1}</span>
                                  {isAdded && <Check className="h-2.5 w-2.5 shrink-0" />}
                                  <span className="max-w-[160px] truncate">{shortTitle}</span>
                                </button>
                              );
                            })}
                          </div>
                        </div>
                      )}

                      {jwxtSession.warnings.length > 0 && (
                        <ul className="list-disc space-y-0.5 pl-4 text-[11px] opacity-90">
                          {jwxtSession.warnings.map((w, idx) => (
                            <li key={idx}>{w}</li>
                          ))}
                        </ul>
                      )}

                      {jwxtSession.status === "DEPENDENCY_MISSING" &&
                        jwxtSession.install_hint && (
                          <div className="space-y-1.5">
                            <div className="flex items-center justify-between gap-2 rounded-md border border-amber-300/80 bg-white px-2.5 py-1.5 font-mono text-[11px] text-slate-800">
                              <code className="truncate">{jwxtSession.install_hint}</code>
                              <button
                                type="button"
                                onClick={() =>
                                  void handleCopyInstallHint(jwxtSession.install_hint!)
                                }
                                className="inline-flex shrink-0 items-center gap-1 rounded bg-amber-100 px-2 py-0.5 font-sans text-[10px] font-semibold text-amber-950 hover:bg-amber-200"
                              >
                                {copiedInstallHint ? (
                                  <>
                                    <Check className="h-3 w-3" />
                                    已复制
                                  </>
                                ) : (
                                  <>
                                    <Copy className="h-3 w-3" />
                                    复制安装命令
                                  </>
                                )}
                              </button>
                            </div>
                            <div className="flex flex-wrap items-center justify-between gap-1 text-[10px] text-amber-900">
                              <span>
                                若为无需登录的学院官网通知，可直接免装依赖使用下方备选通道：
                              </span>
                              <button
                                type="button"
                                onClick={() => setPublicUrlExpanded(true)}
                                className="font-semibold text-sysu-700 underline hover:text-sysu-900"
                              >
                                展开公开官网链接提取
                              </button>
                            </div>
                          </div>
                        )}
                    </div>
                  )}

                  {/* Secondary Fallback (Module A): Public SYSU URL Fetch */}
                  <div className="border-t border-dashed border-slate-200 pt-2.5">
                    <button
                      type="button"
                      aria-expanded={publicUrlExpanded}
                      onClick={() => setPublicUrlExpanded((prev) => !prev)}
                      className="flex w-full items-center justify-between gap-2 rounded-lg px-1.5 py-1 text-left text-[11px] font-medium text-slate-600 hover:bg-slate-100/80 hover:text-slate-900"
                    >
                      <span className="inline-flex items-center gap-1.5">
                        <Globe className="h-3.5 w-3.5 shrink-0 text-slate-400" />
                        <span>备选：公开学院官网链接免登录提取（无需 Playwright）</span>
                      </span>
                      <span className="shrink-0 text-slate-400">
                        {publicUrlExpanded ? (
                          <ChevronUp className="h-3.5 w-3.5" />
                        ) : (
                          <ChevronDown className="h-3.5 w-3.5" />
                        )}
                      </span>
                    </button>

                    {publicUrlExpanded && (
                      <div className="mt-2 space-y-2 rounded-lg border border-slate-200/90 bg-slate-50/75 p-2.5">
                        <p className="text-[10px] leading-relaxed text-slate-500">
                          适用于无需 NetID 登录的公开中大官网通知（仅放行 <code className="font-mono">*.sysu.edu.cn</code>，单次限 1 条，不自动下载附件）。
                        </p>
                        <div className="flex flex-col gap-1.5 sm:flex-row">
                          <input
                            type="url"
                            value={publicUrlInput}
                            onChange={(e) => setPublicUrlInput(e.target.value)}
                            onKeyDown={(e) => {
                              if (e.key === "Enter") {
                                e.preventDefault();
                                void handleFetchPublicUrl();
                              }
                            }}
                            placeholder="https://lingnan.sysu.edu.cn/article/..."
                            className="min-w-0 flex-1 rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs focus:border-sysu-600 focus:outline-none"
                          />
                          <button
                            type="button"
                            disabled={publicFetchLoading}
                            onClick={() => void handleFetchPublicUrl()}
                            className="inline-flex shrink-0 items-center justify-center gap-1 rounded-md border border-sysu-600/35 bg-white px-3 py-1.5 text-xs font-semibold text-sysu-700 hover:bg-sysu-50 disabled:cursor-not-allowed disabled:opacity-50"
                          >
                            {publicFetchLoading ? (
                              <Loader2 className="h-3.5 w-3.5 animate-spin" />
                            ) : (
                              <Globe className="h-3.5 w-3.5" />
                            )}
                            提取正文
                          </button>
                        </div>

                        {publicFetchError && (
                          <div className="flex items-start gap-1.5 rounded-md border border-rose-200 bg-rose-50 px-2.5 py-1.5 text-[11px] text-rose-800">
                            <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-rose-600" />
                            <span>{publicFetchError}</span>
                          </div>
                        )}

                        {publicFetchResult && publicFetchResult.status !== "OK" && (
                          <div
                            className={`space-y-1.5 rounded-md border px-2.5 py-2 text-[11px] ${
                              publicFetchResult.status === "AUTH_REQUIRED"
                                ? "border-amber-300 bg-amber-50/85 text-amber-950"
                                : "border-rose-200 bg-rose-50/85 text-rose-900"
                            }`}
                          >
                            <div className="flex items-start gap-1.5">
                              <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                              <span className="leading-relaxed">{publicFetchResult.message}</span>
                            </div>
                            {publicFetchResult.status === "AUTH_REQUIRED" && (
                              <button
                                type="button"
                                disabled={jwxtActionLoading || isJwxtActive}
                                onClick={() =>
                                  void handleStartJwxtSession(
                                    publicFetchResult.source_url || publicUrlInput.trim()
                                  )
                                }
                                className="inline-flex items-center gap-1 rounded-md bg-slate-800 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-slate-900 disabled:opacity-50"
                              >
                                <ExternalLink className="h-3 w-3" />
                                改用上方教务弹窗自登录拉取
                              </button>
                            )}
                          </div>
                        )}

                        {publicFetchResult && publicFetchResult.status === "OK" && (
                          <div className="space-y-1 rounded-md border border-emerald-200 bg-emerald-50/85 px-2.5 py-1.5 text-[11px] text-emerald-900">
                            <div className="flex items-start gap-1.5">
                              <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-600" />
                              <span>
                                已提取「{publicFetchResult.title || "公开通知"}」并回填至下方原文框，可直接点击「执行实时 AI 结构化解析」。
                              </span>
                            </div>
                            {publicFetchResult.warnings.length > 0 && (
                              <ul className="list-disc space-y-0.5 pl-5 text-[10px] text-emerald-800">
                                {publicFetchResult.warnings.map((w, idx) => (
                                  <li key={idx}>{w}</li>
                                ))}
                              </ul>
                            )}
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                </div>
              )}
            </div>

            {fetchedComplianceNote && (
              <div className="space-y-2 rounded-xl border border-emerald-200 bg-emerald-50/75 p-3 text-xs text-emerald-950">
                <div className="flex items-start justify-between gap-2">
                  <span className="inline-flex items-start gap-1.5 font-semibold leading-snug text-emerald-900">
                    <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" />
                    <span>{fetchedMetaLabel ?? "通知已提取并回填下方解析框"}</span>
                  </span>
                  <button
                    type="button"
                    onClick={() => {
                      setFetchedComplianceNote(null);
                      setFetchedAttachments([]);
                      setFetchedMetaLabel(null);
                    }}
                    className="shrink-0 rounded p-0.5 text-emerald-700 hover:bg-emerald-100"
                    title="收起提示"
                  >
                    <X className="h-3.5 w-3.5" />
                  </button>
                </div>
                <p className="text-[11px] leading-relaxed text-emerald-800">
                  {fetchedComplianceNote}
                </p>
                {fetchedAttachments.length > 0 && (
                  <div className="rounded-lg border border-emerald-200/90 bg-white/90 p-2.5">
                    <div className="mb-1.5 flex items-center gap-1.5 text-[11px] font-semibold text-slate-800">
                      <Paperclip className="h-3.5 w-3.5 text-sysu-600" />
                      原文官方附件链接参考（{fetchedAttachments.length} 项 · 仅展示链接，不自动批量下载）
                    </div>
                    <ul className="space-y-1">
                      {fetchedAttachments.map((att, idx) => (
                        <li
                          key={`${att.url}-${idx}`}
                          className="flex items-center justify-between gap-2 text-[11px]"
                        >
                          <a
                            href={att.url}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="inline-flex min-w-0 items-center gap-1 font-medium text-sysu-700 hover:underline"
                          >
                            <Download className="h-3 w-3 shrink-0" />
                            <span className="truncate">{att.name}</span>
                          </a>
                          {att.file_type && (
                            <span className="shrink-0 rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[10px] text-slate-500">
                              {att.file_type}
                            </span>
                          )}
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
              </div>
            )}

            <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
              <div>
                <label className="mb-1 block font-medium text-slate-600">原始来源链接（可选）</label>
                <input
                  type="text"
                  value={sourceUrl}
                  onChange={(e) => setSourceUrl(e.target.value)}
                  placeholder="https://jwxt.sysu.edu.cn/..."
                  className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 focus:border-sysu-600 focus:outline-none"
                />
              </div>
              <div>
                <label className="mb-1 block font-medium text-slate-600">通知版本/附件标识</label>
                <input
                  type="text"
                  value={noticeVersion}
                  onChange={(e) => setNoticeVersion(e.target.value)}
                  placeholder="如 2026秋通知 v1.0（拉取后自动回填）"
                  className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 focus:border-sysu-600 focus:outline-none"
                />
              </div>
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
              onClick={() => void triggerLiveParse()}
              className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg bg-sysu-600 px-3 py-2 text-xs font-semibold text-white hover:bg-sysu-700 disabled:opacity-60"
            >
              <Sparkles className="h-3.5 w-3.5" />
              {parseLoading ? "解析中..." : "执行实时 AI 结构化解析"}
            </button>

            <button
              type="button"
              disabled={parseLoading}
              onClick={() => void triggerCachedSampleParse()}
              className="inline-flex items-center justify-center gap-1.5 rounded-lg border border-indigo-300 bg-indigo-50 px-3 py-2 text-xs font-semibold text-indigo-800 hover:bg-indigo-100 disabled:opacity-60"
            >
              加载预存样例解析结果
            </button>
          </div>
        </section>

        {/* Right: Structured Review & Evidence */}
        <section className="surface-card space-y-4 rounded-2xl p-4 sm:p-5 lg:col-span-7">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-sm font-semibold text-slate-900">
              结构化抽取结果、不确定项高亮与人工复核
            </h2>
            {addedJwxtIndices.length > 0 && onGoToWorkbench && (
              <button
                type="button"
                onClick={onGoToWorkbench}
                className="inline-flex items-center gap-1 rounded-lg border border-indigo-200 bg-indigo-50 px-2.5 py-1 text-[11px] font-semibold text-indigo-800 hover:bg-indigo-100"
              >
                已加入 {addedJwxtIndices.length} 条 · 前往视图 1 比对
                <ArrowRight className="h-3 w-3" />
              </button>
            )}
          </div>

          {isDraftStale && (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-300 bg-amber-50/90 px-3.5 py-2.5 text-xs text-amber-950">
              <div className="flex items-start gap-2">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
                <span>
                  左侧待解析内容已切换或更新，下方仍为上一份通知的解析草稿——请重新解析后再确认加入会话。
                </span>
              </div>
              <button
                type="button"
                disabled={parseLoading}
                onClick={() => void triggerLiveParse()}
                className="inline-flex shrink-0 items-center gap-1 rounded-lg bg-sysu-600 px-3 py-1.5 text-[11px] font-semibold text-white hover:bg-sysu-700 disabled:opacity-60"
              >
                <Sparkles className="h-3 w-3" />
                立即解析当前原文
              </button>
            </div>
          )}

          {!parseResult ? (
            <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50 p-10 text-center text-xs text-slate-500">
              在左侧上传文件、拉取教务通知或粘贴正文后即可开始解析；暂未配置 API Key 时，可直接点击
              <strong className="text-indigo-700">「加载预存样例解析结果」</strong>
              体验复核与会话比对。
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
                      加载预存样例（演示数据）体验复核流程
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

              {/* Uncertain Fields Highlight (100% Chinese field titles — U01-03) */}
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
                        className="flex items-start justify-between gap-2 rounded border border-amber-200 bg-white p-2.5"
                      >
                        <div>
                          <span className="inline-block rounded bg-amber-100 px-2 py-0.5 text-[11px] font-semibold text-amber-950">
                            {fieldPathLabel(item.field_path)}
                          </span>
                          <p className="mt-1 leading-relaxed text-slate-700">{item.reason}</p>
                        </div>
                        <RiskBadge level={item.severity} />
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* Manual Review Editable Form (Complete fields — U01-03) */}
              {draft && (
                <div className="space-y-4 rounded-lg border border-slate-200 bg-slate-50/50 p-3.5 text-xs">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="font-semibold text-slate-900">
                      人工复核表单（可直接修正全部关键抽取字段）
                    </div>
                    <span className="rounded bg-slate-200/80 px-2 py-0.5 text-[11px] font-medium text-slate-700">
                      项目编号：{draft.project_id}
                    </span>
                  </div>

                  {/* Group 1: Basic Info & Batch */}
                  <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
                    <div>
                      <label className="mb-1 block font-medium text-slate-600">交换院校</label>
                      <input
                        type="text"
                        value={draft.university}
                        onChange={(e) => setDraft({ ...draft, university: e.target.value })}
                        className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 focus:border-sysu-600 focus:outline-none"
                      />
                    </div>
                    <div>
                      <label className="mb-1 block font-medium text-slate-600">国家/地区</label>
                      <input
                        type="text"
                        value={draft.country_region}
                        onChange={(e) => setDraft({ ...draft, country_region: e.target.value })}
                        className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 focus:border-sysu-600 focus:outline-none"
                      />
                    </div>

                    <div>
                      <label className="mb-1 block font-medium text-slate-600">交换学期</label>
                      <input
                        type="text"
                        placeholder="如 2026秋"
                        value={draft.academic_term}
                        onChange={(e) => setDraft({ ...draft, academic_term: e.target.value })}
                        className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 focus:border-sysu-600 focus:outline-none"
                      />
                    </div>
                    <div className="grid grid-cols-2 gap-2">
                      <div>
                        <label className="mb-1 block font-medium text-slate-600">项目层级</label>
                        <select
                          value={draft.project_type}
                          onChange={(e) =>
                            setDraft({ ...draft, project_type: e.target.value as ProjectType })
                          }
                          className="w-full rounded-lg border border-slate-300 bg-white px-2 py-1.5 focus:border-sysu-600 focus:outline-none"
                        >
                          <option value="校级">校级</option>
                          <option value="院级">院级</option>
                        </select>
                      </div>
                      <div>
                        <label className="mb-1 block font-medium text-slate-600">是否历史批次</label>
                        <select
                          value={draft.is_historical_batch}
                          onChange={(e) =>
                            setDraft({
                              ...draft,
                              is_historical_batch: e.target.value as TriState,
                            })
                          }
                          className="w-full rounded-lg border border-slate-300 bg-white px-2 py-1.5 focus:border-sysu-600 focus:outline-none"
                        >
                          <option value="否">否（当期）</option>
                          <option value="是">是（历史）</option>
                          <option value="未知">未知</option>
                        </select>
                      </div>
                    </div>
                  </div>

                  {/* Group 2: Eligible Students (All Colleges / Colleges / Majors / Grades) */}
                  <div className="space-y-2.5 rounded-xl border border-slate-200 bg-white p-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="font-semibold text-slate-800">
                        适用对象（学院 / 专业 / 年级）
                      </span>
                      <label className="inline-flex cursor-pointer items-center gap-1.5 text-[11px] font-medium text-slate-700">
                        <input
                          type="checkbox"
                          checked={Boolean(draft.eligible_students?.all_colleges)}
                          onChange={(e) => {
                            const checked = e.target.checked;
                            updateEligibleStudents({
                              all_colleges: checked,
                              ...(checked ? { colleges: [] } : {}),
                            });
                            if (checked) setCollegesInput("");
                          }}
                          className="h-3.5 w-3.5 accent-sysu-700"
                        />
                        全校各学院开放
                      </label>
                    </div>

                    <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
                      <div>
                        <label className="mb-1 block font-medium text-slate-600">
                          适用学院（多个用顿号/逗号分隔）
                        </label>
                        <input
                          type="text"
                          disabled={Boolean(draft.eligible_students?.all_colleges)}
                          placeholder={
                            draft.eligible_students?.all_colleges
                              ? "已勾选全校开放，无需限定学院"
                              : "如 岭南学院、旅游学院"
                          }
                          value={collegesInput}
                          onChange={(e) => {
                            setCollegesInput(e.target.value);
                            updateEligibleStudents({
                              all_colleges: false,
                              colleges: splitListInput(e.target.value),
                            });
                          }}
                          className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 disabled:bg-slate-100 disabled:text-slate-400 focus:border-sysu-600 focus:outline-none"
                        />
                      </div>
                      <div>
                        <label className="mb-1 block font-medium text-slate-600">
                          适用专业（留空表示不限专业）
                        </label>
                        <input
                          type="text"
                          placeholder="如 金融学、经济学（可留空）"
                          value={majorsInput}
                          onChange={(e) => {
                            setMajorsInput(e.target.value);
                            updateEligibleStudents({
                              majors: splitListInput(e.target.value),
                            });
                          }}
                          className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 focus:border-sysu-600 focus:outline-none"
                        />
                      </div>
                      <div className="sm:col-span-2">
                        <div className="mb-1 flex flex-wrap items-center justify-between gap-1.5">
                          <label className="font-medium text-slate-600">
                            适用年级 / 届别（可点选或手动输入如 2024级、2025级）
                          </label>
                          <div className="flex items-center gap-1">
                            {GRADE_QUICK_OPTIONS.map((g) => {
                              const active = (draft.eligible_students?.grades ?? []).includes(g);
                              return (
                                <button
                                  key={g}
                                  type="button"
                                  aria-pressed={active}
                                  onClick={() => toggleGradeQuickChip(g)}
                                  className={`rounded border px-1.5 py-0.5 text-[10px] font-medium transition-colors ${
                                    active
                                      ? "border-sysu-600 bg-sysu-600 text-white"
                                      : "border-slate-200 bg-slate-50 text-slate-600 hover:border-sysu-500"
                                  }`}
                                >
                                  {g}
                                </button>
                              );
                            })}
                          </div>
                        </div>
                        <input
                          type="text"
                          placeholder="如 大二、大三 或 2024级、2025级（留空表示不限年级）"
                          value={gradesInput}
                          onChange={(e) => {
                            setGradesInput(e.target.value);
                            updateEligibleStudents({
                              grades: splitListInput(e.target.value),
                            });
                          }}
                          className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 focus:border-sysu-600 focus:outline-none"
                        />
                      </div>
                    </div>
                  </div>

                  {/* Group 3: GPA Requirement & Scale */}
                  <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
                    <div>
                      <label className="mb-1 block font-medium text-slate-600">最低 GPA 要求</label>
                      <input
                        type="number"
                        step="0.05"
                        min={0}
                        max={100}
                        placeholder="留空表示原文未注明"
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
                        className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 focus:border-sysu-600 focus:outline-none"
                      />
                    </div>
                    <div>
                      <label className="mb-1 block font-medium text-slate-600">GPA 分制</label>
                      <select
                        value={
                          draft.gpa_requirement?.scale != null
                            ? String(draft.gpa_requirement.scale)
                            : ""
                        }
                        onChange={(e) => {
                          const nextScale = e.target.value === "" ? null : Number(e.target.value);
                          setDraft({
                            ...draft,
                            gpa_requirement: {
                              ...(draft.gpa_requirement ?? {
                                min_gpa: null,
                                scale: nextScale,
                                scale_label: scaleLabelFor(nextScale),
                                raw_text: null,
                              }),
                              scale: nextScale,
                              scale_label: scaleLabelFor(nextScale),
                            },
                          });
                        }}
                        className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 focus:border-sysu-600 focus:outline-none"
                      >
                        <option value="4">4.0 分制</option>
                        <option value="5">5.0 分制</option>
                        <option value="100">百分制（100 分制）</option>
                        <option value="">原文未注明分制</option>
                      </select>
                    </div>
                  </div>

                  {/* Group 4: Deadlines, Late Policy & Exchange Period */}
                  <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
                    <div>
                      <label className="mb-1 block font-medium text-slate-600">网申截止日期</label>
                      <input
                        type="date"
                        value={draft.application_deadline ?? ""}
                        onChange={(e) =>
                          setDraft({ ...draft, application_deadline: e.target.value || null })
                        }
                        className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 focus:border-sysu-600 focus:outline-none"
                      />
                    </div>
                    <div>
                      <label className="mb-1 block font-medium text-slate-600">
                        语言成绩截止日期
                      </label>
                      <input
                        type="date"
                        value={draft.language_deadline ?? ""}
                        onChange={(e) =>
                          setDraft({ ...draft, language_deadline: e.target.value || null })
                        }
                        className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 focus:border-sysu-600 focus:outline-none"
                      />
                    </div>

                    <div>
                      <label className="mb-1 block font-medium text-slate-600">
                        是否允许补交语言成绩
                      </label>
                      <select
                        value={draft.allow_late_language}
                        onChange={(e) =>
                          setDraft({
                            ...draft,
                            allow_late_language: e.target.value as TriState,
                          })
                        }
                        className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 focus:border-sysu-600 focus:outline-none"
                      >
                        <option value="是">是（允许补交）</option>
                        <option value="否">否（不允许补交）</option>
                        <option value="未知">未知（待核实）</option>
                      </select>
                    </div>
                    <div>
                      <label className="mb-1 block font-medium text-slate-600">申请开放状态</label>
                      <select
                        value={draft.application_status}
                        onChange={(e) =>
                          setDraft({
                            ...draft,
                            application_status: e.target.value as ApplicationStatus,
                          })
                        }
                        className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 focus:border-sysu-600 focus:outline-none"
                      >
                        <option value="开放">开放</option>
                        <option value="截止">截止</option>
                        <option value="尚未开放">尚未开放</option>
                        <option value="状态待核实">状态待核实</option>
                      </select>
                    </div>

                    <div>
                      <label className="mb-1 block font-medium text-slate-600">
                        交换开始年月（YYYY-MM）
                      </label>
                      <input
                        type="month"
                        value={draft.exchange_period?.start_ym ?? ""}
                        onChange={(e) =>
                          setDraft({
                            ...draft,
                            exchange_period: {
                              start_ym: e.target.value || null,
                              end_ym: draft.exchange_period?.end_ym ?? null,
                              raw_text: draft.exchange_period?.raw_text ?? null,
                            },
                          })
                        }
                        className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 focus:border-sysu-600 focus:outline-none"
                      />
                    </div>
                    <div>
                      <label className="mb-1 block font-medium text-slate-600">
                        交换结束年月（YYYY-MM）
                      </label>
                      <input
                        type="month"
                        value={draft.exchange_period?.end_ym ?? ""}
                        onChange={(e) =>
                          setDraft({
                            ...draft,
                            exchange_period: {
                              start_ym: draft.exchange_period?.start_ym ?? null,
                              end_ym: e.target.value || null,
                              raw_text: draft.exchange_period?.raw_text ?? null,
                            },
                          })
                        }
                        className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 focus:border-sysu-600 focus:outline-none"
                      />
                    </div>
                  </div>

                  {/* Group 5: Language requirements with full 4 subscores (listening/reading/writing/speaking) */}
                  <div>
                    <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2">
                      <label className="font-medium text-slate-600">
                        外语要求（可增删修正，完整支持总分与听说读写四项小分）
                      </label>
                      <button
                        type="button"
                        onClick={addLangReq}
                        className="rounded-md border border-dashed border-slate-300 bg-white px-2 py-0.5 text-[11px] font-medium text-slate-600 hover:border-sysu-600 hover:text-sysu-700"
                      >
                        + 添加语种
                      </button>
                    </div>
                    <div className="space-y-2">
                      {(draft.language_requirements ?? []).map((opt, index) => {
                        const matchedLang = LANG_OPTIONS.find(
                          (l) =>
                            l.value.toLowerCase() === (opt.test_type || "").trim().toLowerCase()
                        );
                        const selectValue = matchedLang ? matchedLang.value : opt.test_type;
                        const levelOpts = LANG_LEVEL_OPTIONS[selectValue];
                        const showFourSubscores =
                          !levelOpts &&
                          (selectValue === "IELTS" ||
                            selectValue === "TOEFL" ||
                            Object.keys(opt.min_subscores ?? {}).length > 0);
                        return (
                          <div
                            key={index}
                            className="space-y-2 rounded-lg border border-slate-200 bg-white p-2.5"
                          >
                            <div className="grid grid-cols-12 items-center gap-1.5">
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
                                className="col-span-12 rounded-lg border border-slate-300 px-2 py-1.5 sm:col-span-5"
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
                                  className="col-span-10 w-full rounded-lg border border-slate-300 bg-white px-2 py-1.5 sm:col-span-5"
                                >
                                  <option value="">请选择最低等级</option>
                                  {levelOpts.map((lv) => (
                                    <option key={lv.value} value={lv.value}>
                                      {lv.label}及以上
                                    </option>
                                  ))}
                                </select>
                              ) : (
                                <input
                                  type="number"
                                  step={selectValue === "IELTS" ? "0.5" : "1"}
                                  min={0}
                                  placeholder="总分最低要求"
                                  aria-label="总分最低要求"
                                  value={opt.min_total ?? ""}
                                  onChange={(e) =>
                                    updateLangReq(index, {
                                      min_total:
                                        e.target.value === "" ? null : Number(e.target.value),
                                    })
                                  }
                                  className="col-span-10 w-full rounded-lg border border-slate-300 px-2.5 py-1.5 sm:col-span-5"
                                />
                              )}
                              <button
                                type="button"
                                onClick={() => removeLangReq(index)}
                                title="删除该语种要求"
                                className="col-span-2 rounded-md border border-slate-300 bg-white px-1 py-1.5 text-slate-500 hover:border-rose-300 hover:bg-rose-50 hover:text-rose-600"
                              >
                                <X className="mx-auto h-3.5 w-3.5" />
                              </button>
                            </div>

                            {showFourSubscores && (
                              <div className="grid grid-cols-2 gap-1.5 sm:grid-cols-4">
                                {SUBSCORE_FIELDS.map((sub) => (
                                  <div key={sub.k}>
                                    <label className="mb-0.5 block text-[10px] font-medium text-slate-500">
                                      {sub.label}最低
                                    </label>
                                    <input
                                      type="number"
                                      step={selectValue === "IELTS" ? "0.5" : "1"}
                                      min={0}
                                      placeholder="不限"
                                      aria-label={`${selectValue} ${sub.label}单项最低要求`}
                                      value={opt.min_subscores?.[sub.k] ?? ""}
                                      onChange={(e) => {
                                        const nextSubscores = { ...(opt.min_subscores ?? {}) };
                                        if (e.target.value === "") {
                                          delete nextSubscores[sub.k];
                                        } else {
                                          nextSubscores[sub.k] = Number(e.target.value);
                                        }
                                        updateLangReq(index, { min_subscores: nextSubscores });
                                      }}
                                      className="w-full rounded-md border border-slate-300 px-2 py-1 text-xs focus:border-sysu-600 focus:outline-none"
                                    />
                                  </div>
                                ))}
                              </div>
                            )}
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
                      className="w-full rounded-lg border border-slate-300 bg-white p-2 focus:border-sysu-600 focus:outline-none"
                    />
                  </div>

                  <EvidenceCard
                    projectId={draft.project_id}
                    projectRecord={draft}
                    evidence={draft.evidence}
                    missingReasons={draft.missing_reasons}
                    conflictNote={draft.conflict_note}
                    defaultOpen
                  />

                  <div className="flex flex-col gap-2 pt-2 sm:flex-row">
                    {nextPendingJwxtIdx >= 0 ? (
                      <>
                        <button
                          type="button"
                          onClick={() => void handleConfirmAndNext(draft)}
                          className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2.5 text-xs font-semibold text-white shadow-sm hover:bg-indigo-700"
                        >
                          <PlusCircle className="h-4 w-4 shrink-0" />
                          <span className="truncate">
                            加入会话并载入下一条（#{nextPendingJwxtIdx + 1}{" "}
                            {labelForJwxtItem(jwxtItems[nextPendingJwxtIdx], nextPendingJwxtIdx)}）
                          </span>
                        </button>
                        <button
                          type="button"
                          onClick={() => void handleConfirmAndGoWorkbench(draft)}
                          className="inline-flex shrink-0 items-center justify-center gap-1 rounded-lg border border-indigo-300 bg-indigo-50 px-3.5 py-2.5 text-xs font-semibold text-indigo-800 hover:bg-indigo-100"
                        >
                          加入并去视图 1
                          <ArrowRight className="h-3.5 w-3.5" />
                        </button>
                      </>
                    ) : (
                      <button
                        type="button"
                        onClick={() => void handleConfirmAndGoWorkbench(draft)}
                        className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2.5 text-xs font-semibold text-white shadow-sm hover:bg-indigo-700"
                      >
                        <PlusCircle className="h-4 w-4" />
                        确认无误，加入本次比对（仅本次会话有效）
                      </button>
                    )}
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
