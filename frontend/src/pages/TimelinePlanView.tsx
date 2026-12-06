import { useMemo, useState } from "react";
import {
  AlertTriangle,
  BellRing,
  CalendarClock,
  CalendarPlus,
  CheckCircle2,
  ClipboardCheck,
  Copy,
  Download,
  HelpCircle,
  Loader2,
  Lock,
  Printer,
  RefreshCw,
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
  StudentProfile,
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

function buildMarkdownReport(
  timeline: CheckTimelineResponse | null,
  plan: GeneratePlanResponse | null,
  whatIfEnabled: boolean,
  profile?: StudentProfile | null,
  summaryCounts?: Record<EligibilityStatus, number> | null
): string {
  const lines: string[] = [];
  lines.push("# ExchangePilot 排期与规划报告");
  lines.push("");
  lines.push(`> 生成时间：${new Date().toLocaleString("zh-CN")}`);
  if (plan) lines.push(`> 规划模式：${plan.mode_label}`);
  if (whatIfEnabled) lines.push("> 说明：本报告基于 What-if 模拟档案计算。");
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

  lines.push("## 一、出分冲突与学期重叠预警");
  if (timeline && timeline.conflicts.length > 0) {
    for (const c of timeline.conflicts) {
      lines.push(
        `- **[${c.severity}] ${c.title}**（${CONFLICT_TYPE_LABELS[c.conflict_type] || c.conflict_type}）`
      );
      lines.push(`  - ${c.detail}`);
      if (c.needs_verification) lines.push("  - 该项需人工进一步核实。");
    }
  } else {
    lines.push("暂未检测到预计出分晚于截止或同批学期重叠冲突。");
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
      lines.push("当前无此类条目。");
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
          <p className="py-4 text-center text-slate-400">当前无此类条目。</p>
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
                  {item.priority}
                </span>
              </div>
              <p className="mt-1.5 leading-relaxed text-slate-600">{item.detail}</p>
              <div className="mt-2 flex flex-wrap items-center justify-between gap-1 text-[11px] text-slate-500">
                <span className="rounded bg-white px-1.5 py-0.5 border border-slate-200">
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
  planLoading,
  whatIfEnabled,
  onRefreshPlan,
}: TimelinePlanViewProps) {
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
  const hasReport = Boolean(timeline || plan);
  const exportableEventCount = useMemo(
    () => countExportableTimelineEvents(timeline?.events ?? []),
    [timeline]
  );
  const highRiskConflictsCount = useMemo(
    () =>
      (timeline?.conflicts ?? []).filter((c) => c.severity === "HIGH").length,
    [timeline]
  );

  const handleCopyMarkdown = async () => {
    const markdown = buildMarkdownReport(
      timeline,
      plan,
      whatIfEnabled,
      profile,
      summaryCounts
    );
    try {
      await navigator.clipboard.writeText(markdown);
    } catch {
      // Fallback for browsers/contexts without clipboard API permission.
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
      timeline,
      plan,
      whatIfEnabled,
      profile,
      summaryCounts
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
    const res = downloadTimelineIcs(timeline?.events ?? [], {
      profile,
      whatIfEnabled,
    });
    if (res.exportedCount === 0) {
      setIcsFeedback("当前无可导出的有效日期节点");
    } else {
      setIcsFeedback(
        `已导出 ${res.exportedCount} 个日期节点（含 ${res.alarmCount} 条截止提醒）`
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
        conflicts: timeline?.conflicts ?? [],
        project_timelines: timeline?.project_timelines ?? [],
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
              ? "当前排期与规划基于 What-if 模拟档案计算；日期比较与学期重叠全部由确定性程序执行。"
              : "基于当前个人申请档案与项目截止日、补交规则、交换起止年月自动计算。"}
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
            title="将排期、冲突预警与三栏清单复制为 Markdown"
            className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:border-sysu-600 hover:text-sysu-700 disabled:opacity-50"
          >
            <Copy className="h-3.5 w-3.5" />
            {copied ? "已复制" : "复制 Markdown"}
          </button>
          <button
            type="button"
            onClick={handleDownloadMarkdown}
            disabled={!hasReport}
            title="下载 Markdown 报告文件（.md）"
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
                ? `导出 ${exportableEventCount} 个有效排期节点至 RFC 5545 日历文件（截止日自动附带提前 7 天与提前 3 天提醒）`
                : "当前排期时间线暂无可导出的有效日期节点"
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
            title="调用浏览器原生打印面板，离线保存或打印为 A4 PDF 报告"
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
            disabled={!timeline}
            title="可选：将当前高风险排期预警推送到飞书自定义机器人（仅内存使用 Webhook，不落盘）"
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

      {icsFeedback && (
        <div className="no-print rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2 text-xs font-medium text-emerald-900">
          {icsFeedback}（可导入 Apple 日历 / Outlook / 飞书日历）
        </div>
      )}

      {/* Section 1: Conflicts & Overlap Alerts */}
      <section className="surface-card print-card rounded-2xl p-4 sm:p-5">
        <div className="mb-3 flex items-center justify-between">
          <h3 className="flex items-center gap-1.5 text-sm font-semibold text-slate-900">
            <AlertTriangle className="h-4 w-4 text-amber-600" />
            出分冲突与学期重叠预警（{timeline?.conflicts.length ?? 0} 条）
          </h3>
        </div>

        {!timeline || timeline.conflicts.length === 0 ? (
          <div className="print-avoid-break flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-xs text-emerald-900">
            <CheckCircle2 className="h-4 w-4 text-emerald-600" />
            <span>暂未检测到预计出分晚于截止或同批学期重叠冲突。</span>
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
            {timeline.conflicts.map((c) => (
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
        )}
      </section>

      {/* Section 2: Project Deadlines Table + Chronological Timeline */}
      <div className="print-two-col-stack grid grid-cols-1 gap-5 lg:grid-cols-12">
        <section className="surface-card print-card rounded-2xl p-4 sm:p-5 lg:col-span-7">
          <h3 className="mb-3 text-sm font-semibold text-slate-900">
            各项目关键时间与补交政策一览
          </h3>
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
                {(timeline?.project_timelines ?? []).map((pt) => (
                  <tr key={pt.project_id} className="align-top">
                    <td className="py-2.5 pr-3">
                      <div className="font-semibold text-slate-900">{pt.university}</div>
                      <div className="text-[11px] text-slate-500">{pt.academic_term}</div>
                    </td>
                    <td className="py-2.5 pr-3 font-mono tabular-nums whitespace-nowrap text-slate-700">
                      {pt.application_deadline ?? "未知"}
                      {pt.language_deadline && (
                        <div className="text-[10px] text-slate-500">
                          语言：{pt.language_deadline}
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
        </section>

        <section className="surface-card print-card rounded-2xl p-4 sm:p-5 lg:col-span-5">
          <h3 className="mb-3 text-sm font-semibold text-slate-900">
            合并排期时间线（按日期排序）
          </h3>
          <ol className="relative space-y-3 border-l-2 border-slate-200 pl-4 text-xs">
            {(timeline?.events ?? []).map((ev) => (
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
                </div>
                <div className="mt-0.5 font-medium text-slate-800">{ev.title}</div>
                {ev.note && <div className="text-[11px] text-slate-500">{ev.note}</div>}
              </li>
            ))}
          </ol>
        </section>
      </div>

      {/* Section 3: Strict Three-Column Action Plan */}
      <section className="space-y-3">
        {plan?.overview && (
          <div className="print-avoid-break rounded-xl border border-sysu-600/20 bg-sysu-50/60 px-4 py-3 text-xs text-sysu-800">
            <strong>总体规划摘要：</strong>
            {plan.overview}
          </div>
        )}

        <div className="print-plan-grid grid grid-cols-1 gap-4 lg:grid-cols-3">
          <PlanColumn
            title="原文事实"
            subtitle="严格来自确定性规则核验与原文日期记录"
            items={plan?.source_facts ?? []}
            headerClass="border-emerald-200 bg-emerald-50 text-emerald-950"
            icon={<ClipboardCheck className="h-4 w-4 text-emerald-700" />}
          />

          <PlanColumn
            title="AI 推断"
            subtitle={
              plan?.mode === "LIVE_AI"
                ? "在线大模型生成的优先级与备考建议（不修改硬核验结论）"
                : "无 Key 模式下由确定性规则模板生成并明确标注"
            }
            items={plan?.ai_inferences ?? []}
            headerClass="border-indigo-200 bg-indigo-50 text-indigo-950"
            icon={<Sparkles className="h-4 w-4 text-indigo-700" />}
          />

          <PlanColumn
            title="待核实项"
            subtitle="历史批次、原文缺失字段、未知补交规则与条款冲突"
            items={plan?.items_to_verify ?? []}
            headerClass="border-amber-200 bg-amber-50 text-amber-950"
            icon={<HelpCircle className="h-4 w-4 text-amber-700" />}
          />
        </div>

        <div className="print-disclaimer flex items-center gap-1.5 text-[11px] text-slate-500">
          <ShieldCheck className="h-3.5 w-3.5 shrink-0 text-sysu-600" />
          <span>
            {plan?.disclaimer ??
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
                  仅推送高风险（HIGH）预警（当前共 <strong>{highRiskConflictsCount}</strong> 条高风险 / 全部{" "}
                  <strong>{timeline?.conflicts.length ?? 0}</strong> 条冲突预警）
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
