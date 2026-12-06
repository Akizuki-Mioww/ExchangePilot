import { useState } from "react";
import {
  Bot,
  CalendarClock,
  Compass,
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

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900 print-root">
      {/* Fixed Top Bar */}
      <header className="no-print sticky top-0 z-40 border-b border-slate-200 bg-white/95 backdrop-blur">
        <div className="mx-auto max-w-7xl px-4 py-2.5 sm:px-6">
          <div className="flex flex-wrap items-center justify-between gap-3">
            {/* Brand */}
            <div className="flex items-center gap-2.5">
              <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-sysu-700 text-white shadow-sm">
                <Compass className="h-5 w-5" />
              </div>
              <div>
                <div className="flex items-center gap-2">
                  <h1 className="text-base font-bold tracking-tight text-slate-900">
                    ExchangePilot
                  </h1>
                  <span className="hidden rounded bg-sysu-50 px-1.5 py-0.5 text-[10px] font-semibold text-sysu-700 sm:inline">
                    SYSU P0 工作台
                  </span>
                </div>
                <p className="text-[11px] text-slate-500">
                  中山大学本科国际交换项目条件核验与排期工作台
                </p>
              </div>
            </div>

            {/* Quick Sample Button & Runtime Status */}
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={() => void state.handleLoadSampleBundle()}
                disabled={state.loading}
                className="inline-flex items-center gap-1.5 rounded-lg border border-sysu-600/30 bg-sysu-50 px-3 py-1.5 text-xs font-semibold text-sysu-700 transition hover:bg-sysu-100 disabled:opacity-60"
              >
                <Sparkles className="h-3.5 w-3.5" />
                一键填入样例档案 & 样例通知
              </button>

              <button
                type="button"
                onClick={() => setAgentDrawerOpen(true)}
                className="inline-flex items-center gap-1.5 rounded-lg border border-sysu-600/40 bg-white px-3 py-1.5 text-xs font-semibold text-sysu-800 shadow-sm transition hover:bg-sysu-50"
                title="打开可选 AI 工具调用助手抽屉（不影响左侧确定性工作台）"
              >
                <Bot className="h-3.5 w-3.5 text-sysu-700" />
                AI 助手（工具调用）
              </button>

              <button
                type="button"
                onClick={() => setConfigModalOpen(true)}
                className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs font-medium transition ${
                  state.health?.ai_online
                    ? "border-emerald-200 bg-emerald-50 text-emerald-800 hover:bg-emerald-100"
                    : "border-amber-200 bg-amber-50 text-amber-800 hover:bg-amber-100"
                }`}
                title="点击配置仅内存生效的运行时 API Key"
              >
                {state.health?.ai_online ? (
                  <Wifi className="h-3.5 w-3.5 text-emerald-600" />
                ) : (
                  <WifiOff className="h-3.5 w-3.5 text-amber-600" />
                )}
                <span>{state.health?.mode_label ?? "检测运行模式..."}</span>
                <KeyRound className="h-3 w-3 opacity-70" />
              </button>
            </div>
          </div>

          {/* 3-View Navigation Tabs */}
          <nav className="mt-2.5 flex gap-1 overflow-x-auto pb-0.5" aria-label="核心视图切换">
            {TABS.map((tab) => {
              const active = state.activeTab === tab.id;
              return (
                <button
                  key={tab.id}
                  type="button"
                  onClick={() => state.setActiveTab(tab.id)}
                  className={`inline-flex shrink-0 items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-semibold transition ${
                    active
                      ? "bg-sysu-700 text-white shadow-sm"
                      : "text-slate-600 hover:bg-slate-100 hover:text-slate-900"
                  }`}
                >
                  {tab.icon}
                  <span className="hidden sm:inline">{tab.label}</span>
                  <span className="sm:hidden">{tab.shortLabel}</span>
                </button>
              );
            })}
          </nav>
        </div>
      </header>

      {/* Main Content */}
      <main className="print-main mx-auto max-w-7xl px-4 py-5 sm:px-6">
        {state.error && (
          <div className="no-print mb-4 flex items-center justify-between rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs text-rose-800">
            <span>错误提示：{state.error}</span>
            <button
              type="button"
              onClick={() => state.setError(null)}
              className="font-semibold underline"
            >
              关闭
            </button>
          </div>
        )}

        {state.toast && (
          <div className="no-print mb-4 rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs font-medium text-emerald-900">
            {state.toast}
          </div>
        )}

        {state.activeTab === "workbench" && (
          <WorkbenchView
            profile={state.profile}
            setProfile={state.setProfile}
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
            onVerifyEvidence={state.handleVerifyEvidence}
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
          />
        )}

        {state.activeTab === "timeline" && (
          <TimelinePlanView
            timeline={state.timeline}
            plan={state.plan}
            profile={activeProfile}
            summaryCounts={activeSummaryCounts}
            planLoading={state.planLoading}
            whatIfEnabled={state.whatIfEnabled}
            onRefreshPlan={state.handleGeneratePlan}
          />
        )}
      </main>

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
