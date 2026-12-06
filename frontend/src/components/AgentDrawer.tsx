import { useEffect, useRef, useState, type ReactNode } from "react";
import {
  AlertCircle,
  Bot,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Clock,
  KeyRound,
  Loader2,
  Send,
  ShieldCheck,
  Sparkles,
  Trash2,
  WifiOff,
  Wrench,
  X,
} from "lucide-react";
import { sendAgentChat } from "../services/api";
import type {
  AgentChatResponse,
  AgentMessage,
  ProjectRecord,
  RuntimeAIConfig,
  StudentProfile,
  ToolCallTraceItem,
} from "../types";

interface AgentDrawerProps {
  open: boolean;
  onClose: () => void;
  profile: StudentProfile;
  sessionProjects: ProjectRecord[];
  runtimeConfig: RuntimeAIConfig;
  aiOnline: boolean;
  onOpenRuntimeConfig: () => void;
}

interface ChatTurn {
  id: string;
  role: "user" | "assistant";
  content: string;
  mode?: AgentChatResponse["mode"];
  modeLabel?: string;
  toolTrace?: ToolCallTraceItem[];
  stepsUsed?: number;
  maxStepsReached?: boolean;
  model?: string | null;
}

const EXAMPLE_PROMPTS: string[] = [
  "帮我找欧洲且无冲突的项目",
  "如果雅思写作提到 6.0 会多出哪些机会？",
  "查一下春田学院 2025 秋为什么有冲突？",
  "结合我的意向地区，给一个无学期重叠的多志愿排序建议",
];

const TOOL_NAME_LABELS: Record<string, string> = {
  search_projects: "项目库检索",
  check_eligibility: "四态规则核验",
  check_timeline: "排期与重叠检测",
  simulate_what_if: "What-if 情景模拟",
  get_project_evidence: "原文证据回溯",
};

function renderInlineMarkdown(text: string): ReactNode[] {
  const tokens = text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g);
  return tokens.map((tok, i) => {
    if (tok.startsWith("**") && tok.endsWith("**") && tok.length > 4) {
      return (
        <strong key={i} className="font-semibold text-slate-900">
          {tok.slice(2, -2)}
        </strong>
      );
    }
    if (tok.startsWith("`") && tok.endsWith("`") && tok.length > 2) {
      return (
        <code
          key={i}
          className="rounded bg-slate-100 px-1 py-0.5 font-mono text-[11px] text-sysu-800"
        >
          {tok.slice(1, -1)}
        </code>
      );
    }
    return tok;
  });
}

function FormattedReply({ content }: { content: string }) {
  const lines = content.replace(/\r\n/g, "\n").split("\n");
  const blocks: ReactNode[] = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i].trimEnd();
    const trimmed = line.trim();

    if (!trimmed) {
      i += 1;
      continue;
    }

    // Markdown table block
    if (
      trimmed.startsWith("|") &&
      i + 1 < lines.length &&
      /^\|[\s:|-]+\|?$/.test(lines[i + 1].trim())
    ) {
      const parseCells = (row: string) =>
        row
          .trim()
          .replace(/^\|/, "")
          .replace(/\|$/, "")
          .split("|")
          .map((c) => c.trim());
      const headers = parseCells(trimmed);
      i += 2;
      const rows: string[][] = [];
      while (i < lines.length && lines[i].trim().startsWith("|")) {
        rows.push(parseCells(lines[i]));
        i += 1;
      }
      blocks.push(
        <div key={`tbl-${i}`} className="my-2 overflow-x-auto rounded-lg border border-slate-200">
          <table className="w-full border-collapse text-left text-[11px]">
            <thead>
              <tr className="border-b border-slate-200 bg-slate-50 text-slate-700">
                {headers.map((h, idx) => (
                  <th key={idx} className="px-2.5 py-1.5 font-semibold">
                    {renderInlineMarkdown(h)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {rows.map((r, rIdx) => (
                <tr key={rIdx}>
                  {r.map((cell, cIdx) => (
                    <td key={cIdx} className="px-2.5 py-1.5 align-top text-slate-700">
                      {renderInlineMarkdown(cell)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
      continue;
    }

    // Heading
    const headingMatch = /^(#{1,4})\s+(.+)$/.exec(trimmed);
    if (headingMatch) {
      blocks.push(
        <div
          key={`h-${i}`}
          className="mt-2.5 mb-1 font-bold text-slate-900 first:mt-0"
        >
          {renderInlineMarkdown(headingMatch[2])}
        </div>
      );
      i += 1;
      continue;
    }

    // Bullet / numbered list block
    if (/^([-*•]|\d+\.)\s+/.test(trimmed)) {
      const items: string[] = [];
      while (i < lines.length && /^([-*•]|\d+\.)\s+/.test(lines[i].trim())) {
        items.push(lines[i].trim().replace(/^([-*•]|\d+\.)\s+/, ""));
        i += 1;
      }
      blocks.push(
        <ul key={`ul-${i}`} className="my-1 list-disc space-y-1 pl-4 text-slate-700">
          {items.map((item, idx) => (
            <li key={idx} className="leading-relaxed">
              {renderInlineMarkdown(item)}
            </li>
          ))}
        </ul>
      );
      continue;
    }

    // Plain paragraph line
    blocks.push(
      <p key={`p-${i}`} className="my-1 leading-relaxed text-slate-800">
        {renderInlineMarkdown(trimmed)}
      </p>
    );
    i += 1;
  }

  return <div className="break-words text-xs">{blocks}</div>;
}

function ToolTracePanel({
  trace,
  defaultOpen = true,
}: {
  trace: ToolCallTraceItem[];
  defaultOpen?: boolean;
}) {
  const [expanded, setExpanded] = useState(defaultOpen);
  const totalMs = trace.reduce((acc, item) => acc + item.elapsed_ms, 0);

  return (
    <div className="mt-2.5 overflow-hidden rounded-lg border border-slate-200 bg-slate-50/90">
      <button
        type="button"
        onClick={() => setExpanded((v) => !v)}
        className="flex w-full items-center justify-between gap-2 px-3 py-2 text-left text-[11px] font-semibold text-slate-700 hover:bg-slate-100/80"
      >
        <span className="inline-flex items-center gap-1.5 tabular-nums">
          <Wrench className="h-3.5 w-3.5 text-sysu-700" />
          工具调用轨迹（调用 {trace.length} 次确定性工具 · 共 {totalMs} ms）
        </span>
        {expanded ? (
          <ChevronUp className="h-3.5 w-3.5 shrink-0 text-slate-500" />
        ) : (
          <ChevronDown className="h-3.5 w-3.5 shrink-0 text-slate-500" />
        )}
      </button>

      {expanded && (
        <ol className="divide-y divide-slate-200 border-t border-slate-200 bg-white px-3 py-1.5 text-[11px]">
          {trace.map((item) => (
            <li key={`${item.step}-${item.tool_name}`} className="py-2">
              <div className="flex flex-wrap items-center justify-between gap-1.5">
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="rounded bg-sysu-50 px-1.5 py-0.5 font-mono text-[10px] font-bold text-sysu-800">
                    #{item.step}
                  </span>
                  <span className="font-semibold text-slate-900">
                    {TOOL_NAME_LABELS[item.tool_name] ?? item.tool_name}
                  </span>
                  <code className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] text-slate-600">
                    {item.tool_name}
                  </code>
                </div>
                <div className="flex items-center gap-2">
                  <span
                    className={`inline-flex items-center gap-0.5 rounded-full px-1.5 py-0.5 text-[10px] font-medium ${
                      item.ok
                        ? "bg-emerald-50 text-emerald-800"
                        : "bg-rose-50 text-rose-700"
                    }`}
                  >
                    {item.ok ? (
                      <CheckCircle2 className="h-3 w-3" />
                    ) : (
                      <AlertCircle className="h-3 w-3" />
                    )}
                    {item.ok ? "成功" : "未命中/异常"}
                  </span>
                  <span className="inline-flex items-center gap-0.5 font-mono text-[10px] text-slate-500">
                    <Clock className="h-2.5 w-2.5" />
                    {item.elapsed_ms} ms
                  </span>
                </div>
              </div>
              <div className="mt-1 space-y-0.5 leading-snug text-slate-600">
                <div>
                  <span className="font-medium text-slate-700">入参：</span>
                  {item.arguments_summary}
                </div>
                <div>
                  <span className="font-medium text-slate-700">确定性返回：</span>
                  {item.result_summary}
                </div>
              </div>
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}

export function AgentDrawer({
  open,
  onClose,
  profile,
  sessionProjects,
  runtimeConfig,
  aiOnline,
  onOpenRuntimeConfig,
}: AgentDrawerProps) {
  const [turns, setTurns] = useState<ChatTurn[]>([]);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const endRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, onClose]);

  useEffect(() => {
    if (open) {
      endRef.current?.scrollIntoView({ behavior: "smooth" });
    }
  }, [turns, sending, open]);

  if (!open) return null;

  const handleSend = async (overrideText?: string) => {
    const content = (overrideText ?? input).trim();
    if (!content || sending) return;

    const userTurn: ChatTurn = {
      id: `user-${Date.now()}`,
      role: "user",
      content,
    };
    const nextTurns = [...turns, userTurn];
    setTurns(nextTurns);
    if (!overrideText) setInput("");
    setSending(true);

    try {
      const apiMessages: AgentMessage[] = nextTurns
        .slice(-12)
        .map((t) => ({ role: t.role, content: t.content }));

      const resp = await sendAgentChat({
        profile,
        messages: apiMessages,
        sessionProjects,
        runtimeConfig,
      });

      const assistantTurn: ChatTurn = {
        id: `assistant-${Date.now()}`,
        role: "assistant",
        content: resp.reply,
        mode: resp.mode,
        modeLabel: resp.mode_label,
        toolTrace: resp.tool_trace,
        stepsUsed: resp.steps_used,
        maxStepsReached: resp.max_steps_reached,
        model: resp.model,
      };
      setTurns((prev) => [...prev, assistantTurn]);
    } catch (err) {
      const message = err instanceof Error ? err.message : "请求失败，请检查本地后端服务。";
      setTurns((prev) => [
        ...prev,
        {
          id: `err-${Date.now()}`,
          role: "assistant",
          content: `调用 AI 助手接口失败：${message}。您可直接使用左侧确定性工作台进行核验与排期。`,
          mode: "ERROR",
          modeLabel: "请求异常",
          toolTrace: [],
        },
      ]);
    } finally {
      setSending(false);
    }
  };

  return (
    <div
      className="no-print ui-backdrop fixed inset-0 z-50 flex justify-end bg-slate-900/35 backdrop-blur-[2px]"
      role="dialog"
      aria-modal="true"
      aria-labelledby="agent-drawer-title"
      onClick={onClose}
    >
      <aside
        className="ui-drawer-panel flex h-full w-full max-w-xl flex-col border-l border-slate-200/90 bg-white"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Drawer Header */}
        <div className="flex items-center justify-between gap-2 border-b border-slate-200/80 bg-slate-50/90 px-4 py-3.5">
          <div className="flex items-center gap-2.5">
            <img
              src="/logo.png"
              alt="ExchangePilot"
              className="h-8 w-8 shrink-0 rounded-lg object-contain shadow-sm ring-1 ring-slate-900/[0.08]"
            />
            <div>
              <h2
                id="agent-drawer-title"
                className="flex items-center gap-1.5 text-sm font-bold text-slate-900"
              >
                AI 助手（工具调用）
                <span className="rounded bg-sysu-50 px-1.5 py-0.5 text-[10px] font-semibold text-sysu-700">
                  Native Function Calling
                </span>
              </h2>
              <p className="text-[11px] text-slate-500">
                AI 调工具 · 程序做判定（所有数值、四态核验与原文证据均由确定性工具执行）
              </p>
            </div>
          </div>

          <div className="flex items-center gap-1.5">
            {turns.length > 0 && (
              <button
                type="button"
                onClick={() => setTurns([])}
                disabled={sending}
                title="清空当前对话记录"
                className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2 py-1 text-xs text-slate-600 hover:border-rose-300 hover:text-rose-700 disabled:opacity-50"
              >
                <Trash2 className="h-3.5 w-3.5" />
                清空
              </button>
            )}
            <button
              type="button"
              onClick={onClose}
              aria-label="关闭 AI 助手抽屉"
              className="rounded-lg border border-slate-200 bg-white p-1.5 text-slate-500 hover:bg-slate-100 hover:text-slate-800"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        {/* No-Key Offline Notice Banner */}
        {!aiOnline && (
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-amber-200 bg-amber-50 px-4 py-2.5 text-xs text-amber-950">
            <div className="flex items-start gap-2">
              <WifiOff className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
              <span>
                当前处于无 Key 离线模式，可在右上角配置运行时 Key 启用对话助手；左侧确定性工作台全量可用。
              </span>
            </div>
            <button
              type="button"
              onClick={onOpenRuntimeConfig}
              className="inline-flex shrink-0 items-center gap-1 rounded-md border border-amber-300 bg-white px-2.5 py-1 text-[11px] font-semibold text-amber-900 hover:bg-amber-100"
            >
              <KeyRound className="h-3 w-3" />
              配置运行时 Key
            </button>
          </div>
        )}

        {/* Anonymized Profile Context Strip */}
        <div className="border-b border-slate-200 bg-slate-50/60 px-4 py-2 text-[11px] text-slate-600">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <span className="font-semibold text-slate-800">当前档案：</span>
            <span>
              {profile.college} · {profile.major} · {profile.enrollment_year} 级（{profile.grade}）
            </span>
            <span>·</span>
            <span>
              GPA {profile.gpa != null ? `${profile.gpa}/${profile.gpa_scale}` : "未填"}
            </span>
            <span>·</span>
            <span>目标 {profile.target_term}</span>
            {profile.preferred_regions.length > 0 && (
              <>
                <span>·</span>
                <span>意向地区：{profile.preferred_regions.join(" / ")}</span>
              </>
            )}
            {sessionProjects.length > 0 && (
              <span className="rounded bg-indigo-100 px-1.5 py-0.5 text-[10px] font-semibold text-indigo-800">
                含 {sessionProjects.length} 个会话临时项目
              </span>
            )}
          </div>
        </div>

        {/* Chat Thread */}
        <div className="flex-1 space-y-4 overflow-y-auto px-4 py-4">
          {/* Welcome + One-click Example Prompts */}
          <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3.5">
            <div className="flex items-center gap-1.5 text-xs font-semibold text-slate-800">
              <Sparkles className="h-3.5 w-3.5 text-sysu-700" />
              一键示例提问（自动调度 5 个确定性后端工具）
            </div>
            <div className="mt-2.5 flex flex-wrap gap-2">
              {EXAMPLE_PROMPTS.map((q) => (
                <button
                  key={q}
                  type="button"
                  onClick={() => void handleSend(q)}
                  disabled={sending}
                  className="rounded-lg border border-sysu-600/25 bg-white px-2.5 py-1.5 text-left text-xs text-slate-700 transition hover:border-sysu-600 hover:bg-sysu-50 hover:text-sysu-800 disabled:opacity-50"
                >
                  {q}
                </button>
              ))}
            </div>
          </div>

          {turns.map((turn, idx) => (
            <div
              key={turn.id}
              className={`flex ${turn.role === "user" ? "justify-end" : "justify-start"}`}
            >
              {turn.role === "user" ? (
                <div className="max-w-[85%] rounded-2xl rounded-tr-sm bg-sysu-700 px-3.5 py-2.5 text-xs leading-relaxed text-white shadow-sm">
                  {turn.content}
                </div>
              ) : (
                <div className="w-full max-w-[96%] rounded-2xl rounded-tl-sm border border-slate-200 bg-white p-3.5 shadow-sm">
                  <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2 text-[11px]">
                    <span className="inline-flex items-center gap-1 font-semibold text-slate-800">
                      <Bot className="h-3.5 w-3.5 text-sysu-700" />
                      ExchangePilot 助手
                    </span>
                    {turn.modeLabel && (
                      <span
                        className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${
                          turn.mode === "LIVE_AI"
                            ? "bg-emerald-50 text-emerald-800"
                            : turn.mode === "UNAVAILABLE_NO_KEY"
                              ? "bg-amber-50 text-amber-800"
                              : "bg-rose-50 text-rose-800"
                        }`}
                      >
                        {turn.modeLabel}
                      </span>
                    )}
                  </div>

                  <FormattedReply content={turn.content} />

                  {turn.maxStepsReached && (
                    <div className="mt-2 rounded-md border border-amber-200 bg-amber-50 px-2.5 py-1.5 text-[11px] text-amber-900">
                      已触发最大工具调用步数上限（防死循环保护），以上结论已基于已获取的确定性工具结果安全收口。
                    </div>
                  )}

                  {turn.toolTrace && turn.toolTrace.length > 0 && (
                    <ToolTracePanel
                      trace={turn.toolTrace}
                      defaultOpen={idx === turns.length - 1}
                    />
                  )}
                </div>
              )}
            </div>
          ))}

          {sending && (
            <div className="flex items-center gap-2 rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-xs text-slate-600">
              <Loader2 className="h-4 w-4 animate-spin text-sysu-700" />
              <span>正在调度确定性工具核验与排期引擎，请稍候...</span>
            </div>
          )}

          <div ref={endRef} />
        </div>

        {/* Input Footer */}
        <div className="border-t border-slate-200 bg-white px-4 py-3">
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void handleSend();
            }}
            className="flex items-end gap-2"
          >
            <textarea
              rows={2}
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  void handleSend();
                }
              }}
              placeholder="输入你的交换申请问题（Enter 发送，Shift+Enter 换行）..."
              disabled={sending}
              className="flex-1 resize-none rounded-xl border border-slate-300 px-3 py-2 text-xs text-slate-900 placeholder:text-slate-400 focus:border-sysu-600 focus:outline-none disabled:bg-slate-50"
            />
            <button
              type="submit"
              disabled={sending || !input.trim()}
              className="inline-flex h-[54px] shrink-0 items-center justify-center gap-1.5 rounded-xl bg-sysu-700 px-4 text-xs font-semibold text-white shadow-sm transition hover:bg-sysu-800 disabled:cursor-not-allowed disabled:opacity-50"
            >
              <Send className="h-3.5 w-3.5" />
              发送
            </button>
          </form>

          <div className="mt-2 flex items-center gap-1.5 text-[10px] text-slate-500">
            <ShieldCheck className="h-3.5 w-3.5 shrink-0 text-sysu-600" />
            <span>
              系统只提供资格核验与决策辅助，不代表学校官方审核结果，不预测最终录取概率。
            </span>
          </div>
        </div>
      </aside>
    </div>
  );
}
