import { useState } from "react";
import {
  Bot,
  CalendarClock,
  FileSearch,
  KeyRound,
  LayoutDashboard,
  Sparkles,
  Wifi,
  WifiOff,
} from "lucide-react";
import { AgentDrawer } from "./components/AgentDrawer";
import { RuntimeConfigModal } from "./components/RuntimeConfigModal";
import { useExchangePilot } from "./hooks/useExchangePilot";
import { NoticeParserView } from "./pages/NoticeParserView";
import { TimelinePlanView } from "./pages/TimelinePlanView";
import { WorkbenchView } from "./pages/WorkbenchView";
import type { ActiveTab } from "./types";

const TABS: Array<{ id: ActiveTab; label: string; shortLabel: string; icon: React.ReactNode }> = [
  {
    id: "workbench",
    label: "核验与模拟工作台",
    shortLabel: "核验与模拟",
    icon: <LayoutDashboard className="h-4 w-4" />,
  },
  {
    id: "parser",
    label: "新通知 AI 解析与复核",
    shortLabel: "通知解析",
    icon: <FileSearch className="h-4 w-4" />,
  },
  {
    id: "timeline",
    label: "排期时间轴与 AI 规划报告",
    shortLabel: "排期与规划",
    icon: <CalendarClock className="h-4 w-4" />,
  },
];

export default function App() {
  const [configModalOpen, setConfigModalOpen] = useState(false);
  const [agentDrawerOpen, setAgentDrawerOpen] = useState(false);
  const state = useExchangePilot();

  const activeProfile =
    state.whatIfEnabled && state.simulation
      ? state.simulation.simulated_profile
      : state.profile;
  const activeSummaryCounts =
    state.whatIfEnabled && state.simulation
      ? state.simulation.after_summary_counts
      : (state.eligibility?.summary_counts ?? null);
  const activeEligibilityResults =
    state.whatIfEnabled && state.simulation
      ? state.simulation.diffs.map((d) => d.after_result)
      : (state.eligibility?.results ?? []);
  const activeTimeline =
    state.whatIfEnabled && state.simulation
      ? state.simulation.timeline_after
      : state.timeline;

  return (
    <div className="min-h-screen text-slate-900 print-root">
      {/* Frosted Top Navigation Shell */}
      <header className="no-print sticky top-0 z-40 border-b border-slate-900/[0.06] bg-white/85 backdrop-blur-md">
        <div className="mx-auto max-w-7xl px-4 py-3 sm:px-6">
          <div className="flex flex-wrap items-center justify-between gap-3">
            {/* Brand Lockup */}
            <div className="flex items-center gap-3">
              <img
                src="/logo.png"
                alt="ExchangePilot Logo"
                className="h-9 w-9 shrink-0 rounded-xl object-contain shadow-sm ring-1 ring-slate-900/[0.08]"
              />
              <div>
                <h1 className="text-[15px] font-bold tracking-[-0.02em] text-slate-950">
                  ExchangePilot
                </h1>
                <p className="text-[11px] text-slate-500">
                  中山大学本科国际交换项目条件核验与排期工作台
                </p>
              </div>
            </div>

            {/* Utility Action Cluster */}
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={() => void state.handleLoadSampleBundle()}
                disabled={state.loading}
                className="inline-flex items-center gap-1.5 rounded-lg border border-sysu-600/25 bg-sysu-50/90 px-3 py-1.5 text-xs font-semibold text-sysu-800 hover:border-sysu-600/40 hover:bg-sysu-100/80 disabled:opacity-50"
              >
                <Sparkles className="h-3.5 w-3.5 text-sysu-600" />
                一键填入样例档案 & 样例通知
              </button>

              <button
                type="button"
                onClick={() => setAgentDrawerOpen(true)}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200/90 bg-white px-3 py-1.5 text-xs font-semibold text-slate-800 shadow-[0_1px_2px_rgba(15,23,42,0.05)] hover:border-sysu-600/40 hover:bg-sysu-50/60 hover:text-sysu-800"
                title="打开可选 AI 工具调用助手抽屉（不影响左侧确定性工作台）"
              >
                <Bot className="h-3.5 w-3.5 text-sysu-600" />
                AI 助手（工具调用）
              </button>

              <button
                type="button"
                onClick={() => setConfigModalOpen(true)}
                className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs font-medium ${
                  state.health?.ai_online
                    ? "border-emerald-200/90 bg-emerald-50/80 text-emerald-800 hover:bg-emerald-100/80"
                    : "border-amber-200/90 bg-amber-50/80 text-amber-800 hover:bg-amber-100/80"
                }`}
                title="点击配置仅内存生效的运行时 API Key"
              >
                {state.health?.ai_online ? (
                  <Wifi className="h-3.5 w-3.5 text-emerald-600" />
                ) : (
                  <WifiOff className="h-3.5 w-3.5 text-amber-600" />
                )}
                <span>{state.health?.mode_label ?? "检测运行模式..."}</span>
                <KeyRound className="h-3 w-3 opacity-65" />
              </button>
            </div>
          </div>

          {/* Segmented 3-View Navigation */}
          <nav className="mt-3 flex overflow-x-auto pb-0.5" aria-label="核心视图切换">
            <div className="inline-flex items-center gap-1 rounded-xl bg-slate-100/90 p-1 ring-1 ring-inset ring-slate-900/[0.05]">
              {TABS.map((tab) => {
                const active = state.activeTab === tab.id;
                return (
                  <button
                    key={tab.id}
                    type="button"
                    onClick={() => state.setActiveTab(tab.id)}
                    className={`inline-flex shrink-0 items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-semibold ${
                      active
                        ? "bg-white text-sysu-800 shadow-[0_1px_3px_rgba(15,23,42,0.08),0_0_0_1px_rgba(15,23,42,0.05)]"
                        : "text-slate-600 hover:text-slate-900"
                    }`}
                  >
                    <span className={active ? "text-sysu-600" : "text-slate-400"}>
                      {tab.icon}
                    </span>
                    <span className="hidden sm:inline">{tab.label}</span>
                    <span className="sm:hidden">{tab.shortLabel}</span>
                    {tab.id === "workbench" && state.sessionProjects.length > 0 && (
                      <span
                        title={`当前已加入 ${state.sessionProjects.length} 条本次会话临时项目`}
                        className="ml-0.5 rounded-full bg-indigo-600 px-1.5 py-0.2 text-[10px] font-bold leading-4 text-white"
                      >
                        +{state.sessionProjects.length}
                      </span>
                    )}
                  </button>
                );
              })}
            </div>
          </nav>
        </div>
      </header>

      {/* Main Content */}
      <main className="print-main mx-auto max-w-7xl px-4 py-6 sm:px-6">
        {state.error && (
          <div className="no-print mb-4 flex items-center justify-between rounded-xl border border-rose-200 bg-rose-50/90 px-4 py-2.5 text-xs text-rose-800 shadow-sm">
            <span>错误提示：{state.error}</span>
            <button
              type="button"
              onClick={() => state.setError(null)}
              className="rounded px-2 py-0.5 font-semibold hover:bg-rose-100"
            >
              关闭
            </button>
          </div>
        )}

        {state.activeTab === "workbench" && (
          <WorkbenchView
            profile={state.profile}
            setProfile={state.setProfile}
            onSelectDemoPreset={(presetId) => void state.handleSelectDemoPreset(presetId)}
            filters={state.filters}
            setFilters={state.setFilters}
            projects={state.projects}
            projectsNote={state.projectsNote}
            sessionProjects={state.sessionProjects}
            eligibility={state.eligibility}
            simulation={state.simulation}
            whatIfEnabled={state.whatIfEnabled}
            whatIfOverrides={state.whatIfOverrides}
            setWhatIfOverrides={state.setWhatIfOverrides}
            evidenceChecks={state.evidenceChecks}
            loading={state.loading}
            onApplyEvaluation={state.handleApplyEvaluation}
            onRunSimulation={state.handleRunSimulation}
            onResetSimulation={state.handleResetSimulation}
            onRemoveSessionProject={state.handleRemoveSessionProject}
            onClearSessionProjects={() => void state.handleClearSessionProjects()}
            onResetProfile={() => void state.handleResetProfile()}
            onVerifyEvidence={state.handleVerifyEvidence}
            onGoToParser={() => state.setActiveTab("parser")}
          />
        )}

        {state.activeTab === "parser" && (
          <NoticeParserView
            sampleNotice={state.sampleNotice}
            setSampleNotice={state.setSampleNotice}
            parseResult={state.parseResult}
            parseLoading={state.parseLoading}
            aiOnline={Boolean(state.health?.ai_online)}
            onParseNotice={state.handleParseNotice}
            onAddSessionProject={state.handleAddSessionProject}
            onGoToWorkbench={() => state.setActiveTab("workbench")}
          />
        )}

        {state.activeTab === "timeline" && (
          <TimelinePlanView
            timeline={activeTimeline}
            plan={state.plan}
            profile={activeProfile}
            summaryCounts={activeSummaryCounts}
            eligibilityResults={activeEligibilityResults}
            planLoading={state.planLoading}
            whatIfEnabled={state.whatIfEnabled}
            onRefreshPlan={state.handleGeneratePlan}
          />
        )}
      </main>

      {/* Floating Non-Shifting Toast (Sonner-style) */}
      {state.toast && (
        <div
          role="status"
          aria-live="polite"
          className="no-print ui-toast fixed bottom-5 right-5 z-50 flex max-w-sm items-center gap-2.5 rounded-xl border border-slate-900/[0.08] bg-white/95 px-4 py-3 text-xs font-medium text-slate-900 backdrop-blur-md"
        >
          <span className="h-2 w-2 shrink-0 rounded-full bg-emerald-500" />
          <span className="leading-snug">{state.toast}</span>
        </div>
      )}

      <AgentDrawer
        open={agentDrawerOpen}
        onClose={() => setAgentDrawerOpen(false)}
        profile={activeProfile}
        sessionProjects={state.sessionProjects}
        runtimeConfig={state.runtimeConfig}
        aiOnline={Boolean(state.health?.ai_online)}
        onOpenRuntimeConfig={() => setConfigModalOpen(true)}
      />

      <RuntimeConfigModal
        open={configModalOpen}
        config={state.runtimeConfig}
        onClose={() => setConfigModalOpen(false)}
        onSave={(cfg) => void state.handleSaveRuntimeConfig(cfg)}
      />
    </div>
  );
}
