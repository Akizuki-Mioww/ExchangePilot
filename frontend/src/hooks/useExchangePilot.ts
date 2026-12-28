import { useCallback, useEffect, useState } from "react";
import {
  DEFAULT_DEMO_PRESET,
  DEMO_PROFILE_PRESETS,
  SAMPLE_BUNDLE_PRESET,
  formatLocalDateOffset,
} from "../constants/demoProfiles";
import {
  checkEligibility,
  checkTimeline,
  fetchHealth,
  fetchProjects,
  fetchSampleNotice,
  generatePlan,
  parseNotice,
  simulateConditions,
  verifyEvidence,
} from "../services/api";
import type {
  ActiveTab,
  CheckEligibilityResponse,
  CheckTimelineResponse,
  GeneratePlanResponse,
  HealthResponse,
  ParseNoticeResponse,
  ProjectFilterState,
  ProjectRecord,
  RuntimeAIConfig,
  SampleNoticeFixture,
  SimulateResponse,
  StudentProfile,
  VerifyEvidenceResponse,
  WhatIfOverrides,
} from "../types";

const DEFAULT_EXAM_DATE = formatLocalDateOffset(0);
const DEFAULT_RELEASE_DATE = formatLocalDateOffset(14);

const STORAGE_PROFILE_KEY = "exchangepilot:v3:profile";
const STORAGE_SESSION_PROJECTS_KEY = "exchangepilot:v1:session_projects";

const INITIAL_PROFILE: StudentProfile = DEFAULT_DEMO_PRESET.buildProfile(
  DEFAULT_EXAM_DATE,
  DEFAULT_RELEASE_DATE
);

const INITIAL_WHAT_IF: WhatIfOverrides = DEFAULT_DEMO_PRESET.buildDefaultWhatIf(
  DEFAULT_RELEASE_DATE
);

function loadStoredProfile(): StudentProfile | null {
  try {
    if (typeof window === "undefined" || !window.localStorage) return null;
    const raw = window.localStorage.getItem(STORAGE_PROFILE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<StudentProfile> | null;
    if (
      !parsed ||
      typeof parsed !== "object" ||
      typeof parsed.college !== "string" ||
      typeof parsed.major !== "string" ||
      typeof parsed.gpa_scale !== "number" ||
      !Array.isArray(parsed.language_scores)
    ) {
      return null;
    }
    return {
      ...INITIAL_PROFILE,
      ...parsed,
      language_scores: parsed.language_scores,
      preferred_regions: Array.isArray(parsed.preferred_regions)
        ? parsed.preferred_regions
        : INITIAL_PROFILE.preferred_regions,
    };
  } catch {
    return null;
  }
}

function saveStoredProfile(next: StudentProfile): void {
  try {
    if (typeof window === "undefined" || !window.localStorage) return;
    window.localStorage.setItem(STORAGE_PROFILE_KEY, JSON.stringify(next));
  } catch {
    // Ignore storage quota or private browsing restrictions gracefully
  }
}

function loadStoredSessionProjects(): ProjectRecord[] {
  try {
    if (typeof window === "undefined" || !window.localStorage) return [];
    const raw = window.localStorage.getItem(STORAGE_SESSION_PROJECTS_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed
      .filter(
        (item): item is ProjectRecord =>
          Boolean(item) &&
          typeof item === "object" &&
          typeof (item as ProjectRecord).project_id === "string" &&
          typeof (item as ProjectRecord).university === "string"
      )
      .map((item) => ({ ...item, is_session_only: true }));
  } catch {
    return [];
  }
}

function saveStoredSessionProjects(items: ProjectRecord[]): void {
  try {
    if (typeof window === "undefined" || !window.localStorage) return;
    if (items.length === 0) {
      window.localStorage.removeItem(STORAGE_SESSION_PROJECTS_KEY);
    } else {
      window.localStorage.setItem(STORAGE_SESSION_PROJECTS_KEY, JSON.stringify(items));
    }
  } catch {
    // Ignore storage quota or private browsing restrictions gracefully
  }
}

const INITIAL_FILTERS: ProjectFilterState = {
  region: "",
  projectType: "",
  applicationStatus: "",
  isHistoricalBatch: "",
  keyword: "",
};

export function useExchangePilot() {
  const [activeTab, setActiveTab] = useState<ActiveTab>("workbench");
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [runtimeConfig, setRuntimeConfig] = useState<RuntimeAIConfig>({
    apiKey: "",
    baseUrl: "",
    model: "",
  });

  const [profile, setProfileState] = useState<StudentProfile>(
    () => loadStoredProfile() ?? INITIAL_PROFILE
  );
  const [filters, setFilters] = useState<ProjectFilterState>(INITIAL_FILTERS);
  const [projects, setProjects] = useState<ProjectRecord[]>([]);
  const [sessionProjects, setSessionProjects] = useState<ProjectRecord[]>(() =>
    loadStoredSessionProjects()
  );
  const [projectsNote, setProjectsNote] = useState<string>("");

  const [eligibility, setEligibility] = useState<CheckEligibilityResponse | null>(null);
  const [simulation, setSimulation] = useState<SimulateResponse | null>(null);
  const [whatIfEnabled, setWhatIfEnabled] = useState<boolean>(false);
  const [whatIfOverrides, setWhatIfOverrides] = useState<WhatIfOverrides>(INITIAL_WHAT_IF);

  const setProfile = useCallback((next: StudentProfile) => {
    setProfileState(next);
    saveStoredProfile(next);
  }, []);

  const [timeline, setTimeline] = useState<CheckTimelineResponse | null>(null);
  const [plan, setPlan] = useState<GeneratePlanResponse | null>(null);

  const [sampleNotice, setSampleNotice] = useState<SampleNoticeFixture | null>(null);
  const [parseResult, setParseResult] = useState<ParseNoticeResponse | null>(null);
  const [evidenceChecks, setEvidenceChecks] = useState<Record<string, VerifyEvidenceResponse>>({});

  const [loading, setLoading] = useState<boolean>(false);
  const [parseLoading, setParseLoading] = useState<boolean>(false);
  const [planLoading, setPlanLoading] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);

  const showToast = useCallback((msg: string) => {
    setToast(msg);
    window.setTimeout(() => {
      setToast((prev) => (prev === msg ? null : prev));
    }, 3600);
  }, []);

  const refreshHealth = useCallback(async (cfg?: RuntimeAIConfig) => {
    try {
      const data = await fetchHealth(cfg ?? runtimeConfig);
      setHealth(data);
    } catch (e) {
      setError(e instanceof Error ? e.message : "后端服务连接失败");
    }
  }, [runtimeConfig]);

  const runCorePipeline = useCallback(
    async (
      targetProfile: StudentProfile,
      targetFilters: ProjectFilterState,
      targetSessionProjects: ProjectRecord[],
      simActive: boolean,
      overrides: WhatIfOverrides
    ) => {
      setLoading(true);
      setError(null);
      try {
        const listResp = await fetchProjects(targetFilters);
        setProjects(listResp.items);
        setProjectsNote(listResp.note);

        const filteredIds = [
          ...listResp.items.map((p) => p.project_id),
          ...targetSessionProjects.map((p) => p.project_id),
        ];

        const [evalResp, tlResp] = await Promise.all([
          checkEligibility(targetProfile, targetSessionProjects, filteredIds),
          checkTimeline(targetProfile, targetSessionProjects, filteredIds),
        ]);
        setEligibility(evalResp);
        setTimeline(tlResp);
        setPlan(null);

        if (simActive) {
          const simResp = await simulateConditions(
            targetProfile,
            overrides,
            targetSessionProjects,
            filteredIds
          );
          setSimulation(simResp);
        } else {
          setSimulation(null);
        }
      } catch (e) {
        setError(e instanceof Error ? e.message : "核验请求失败");
      } finally {
        setLoading(false);
      }
    },
    []
  );

  // Initial bootstrap: restore cached anonymized profile & session projects if available
  useEffect(() => {
    let active = true;
    (async () => {
      try {
        const h = await fetchHealth();
        if (!active) return;
        const examDate = formatLocalDateOffset(0);
        const releaseDate = formatLocalDateOffset(14);
        const restoredProfile = loadStoredProfile();
        const restoredSession = loadStoredSessionProjects();
        const initialProfile =
          restoredProfile ?? DEFAULT_DEMO_PRESET.buildProfile(examDate, releaseDate);
        const initialWhatIf = DEFAULT_DEMO_PRESET.buildDefaultWhatIf(releaseDate);
        setHealth(h);
        setProfileState(initialProfile);
        setSessionProjects(restoredSession);
        setWhatIfOverrides(initialWhatIf);
        await runCorePipeline(
          initialProfile,
          INITIAL_FILTERS,
          restoredSession,
          false,
          initialWhatIf
        );
      } catch (e) {
        if (active) {
          setError(e instanceof Error ? e.message : "初始化失败，请确认后端服务已启动");
        }
      }
    })();
    return () => {
      active = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleSelectDemoPreset = useCallback(
    async (presetId: string) => {
      const preset = DEMO_PROFILE_PRESETS.find((item) => item.id === presetId);
      if (!preset) return;
      const examDate = formatLocalDateOffset(0);
      const releaseDate = formatLocalDateOffset(14);
      const nextProfile = preset.buildProfile(examDate, releaseDate);
      const nextWhatIf = preset.buildDefaultWhatIf(releaseDate);
      setProfileState(nextProfile);
      saveStoredProfile(nextProfile);
      setWhatIfEnabled(false);
      setSimulation(null);
      setWhatIfOverrides(nextWhatIf);
      await runCorePipeline(nextProfile, filters, sessionProjects, false, nextWhatIf);
      showToast(`已切换示例档案：${preset.label}`);
    },
    [filters, sessionProjects, runCorePipeline, showToast]
  );

  const handleResetProfile = useCallback(async () => {
    const examDate = formatLocalDateOffset(0);
    const releaseDate = formatLocalDateOffset(14);
    const defaultProfile = DEFAULT_DEMO_PRESET.buildProfile(examDate, releaseDate);
    const defaultWhatIf = DEFAULT_DEMO_PRESET.buildDefaultWhatIf(releaseDate);
    try {
      window.localStorage?.removeItem(STORAGE_PROFILE_KEY);
    } catch {
      // Ignore storage errors
    }
    setProfileState(defaultProfile);
    setWhatIfEnabled(false);
    setSimulation(null);
    setWhatIfOverrides(defaultWhatIf);
    await runCorePipeline(defaultProfile, filters, sessionProjects, false, defaultWhatIf);
    showToast("已重置为默认脱敏档案（岭南学院 2025 级大二 · 雅思 6.0）");
  }, [filters, sessionProjects, runCorePipeline, showToast]);

  const handleApplyEvaluation = useCallback(async () => {
    await runCorePipeline(profile, filters, sessionProjects, whatIfEnabled, whatIfOverrides);
  }, [profile, filters, sessionProjects, whatIfEnabled, whatIfOverrides, runCorePipeline]);

  const handleRunSimulation = useCallback(
    async (nextOverrides: WhatIfOverrides) => {
      setWhatIfEnabled(true);
      setWhatIfOverrides(nextOverrides);
      await runCorePipeline(profile, filters, sessionProjects, true, nextOverrides);
    },
    [profile, filters, sessionProjects, runCorePipeline]
  );

  const handleResetSimulation = useCallback(async () => {
    setWhatIfEnabled(false);
    setSimulation(null);
    await runCorePipeline(profile, filters, sessionProjects, false, whatIfOverrides);
  }, [profile, filters, sessionProjects, whatIfOverrides, runCorePipeline]);

  const handleGeneratePlan = useCallback(async () => {
    setPlanLoading(true);
    setError(null);
    try {
      const targetProfile =
        whatIfEnabled && simulation ? simulation.simulated_profile : profile;
      const filteredIds = [
        ...projects.map((p) => p.project_id),
        ...sessionProjects.map((p) => p.project_id),
      ];
      const [tlResp, planResp] = await Promise.all([
        checkTimeline(targetProfile, sessionProjects, filteredIds),
        generatePlan(targetProfile, sessionProjects, runtimeConfig, filteredIds),
      ]);
      setTimeline(tlResp);
      setPlan(planResp);
    } catch (e) {
      setError(e instanceof Error ? e.message : "生成规划报告失败");
    } finally {
      setPlanLoading(false);
    }
  }, [profile, projects, sessionProjects, runtimeConfig, whatIfEnabled, simulation]);

  // Auto-refresh plan when switching into View 3 if not yet loaded
  useEffect(() => {
    if (activeTab === "timeline" && !plan && !planLoading) {
      void handleGeneratePlan();
    }
  }, [activeTab, plan, planLoading, handleGeneratePlan]);

  const handleLoadSampleBundle = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const examDate = formatLocalDateOffset(0);
      const releaseDate = formatLocalDateOffset(14);
      const demoProfile = SAMPLE_BUNDLE_PRESET.buildProfile(examDate, releaseDate);
      const demoWhatIf = SAMPLE_BUNDLE_PRESET.buildDefaultWhatIf(releaseDate);
      const [noticeFixture, cachedParse] = await Promise.all([
        fetchSampleNotice(),
        parseNotice({ useCachedSample: true }),
      ]);
      setProfileState(demoProfile);
      saveStoredProfile(demoProfile);
      setFilters(INITIAL_FILTERS);
      setSampleNotice(noticeFixture);
      setParseResult(cachedParse);
      setWhatIfEnabled(false);
      setSimulation(null);
      setWhatIfOverrides(demoWhatIf);
      await runCorePipeline(demoProfile, INITIAL_FILTERS, sessionProjects, false, demoWhatIf);
      showToast("已一键填入样例档案（岭南学院 2025 级大二 · 雅思 6.0）并预载香港大学 2027 秋样例通知");
    } catch (e) {
      setError(e instanceof Error ? e.message : "加载样例数据失败");
    } finally {
      setLoading(false);
    }
  }, [runCorePipeline, sessionProjects, showToast]);

  const handleParseNotice = useCallback(
    async (opts: {
      file?: File | null;
      rawText?: string;
      sourceUrl?: string;
      noticeVersion?: string;
      useCachedSample?: boolean;
    }) => {
      setParseLoading(true);
      setError(null);
      try {
        const res = await parseNotice({
          ...opts,
          runtimeConfig,
        });
        setParseResult(res);
      } catch (e) {
        setError(e instanceof Error ? e.message : "解析通知失败");
      } finally {
        setParseLoading(false);
      }
    },
    [runtimeConfig]
  );

  const handleAddSessionProject = useCallback(
    async (
      reviewedProject: ProjectRecord,
      options?: { stayOnParser?: boolean }
    ) => {
      const tagged: ProjectRecord = {
        ...reviewedProject,
        is_session_only: true,
      };
      const nextSession = [
        ...sessionProjects.filter((p) => p.project_id !== tagged.project_id),
        tagged,
      ];
      setSessionProjects(nextSession);
      saveStoredSessionProjects(nextSession);
      setPlan(null);
      await runCorePipeline(profile, filters, nextSession, whatIfEnabled, whatIfOverrides);
      if (!options?.stayOnParser) {
        setActiveTab("workbench");
      }
      showToast(`已将「${tagged.university}」加入本次会话比对（未写入公共库）`);
    },
    [profile, filters, sessionProjects, whatIfEnabled, whatIfOverrides, runCorePipeline, showToast]
  );

  const handleRemoveSessionProject = useCallback(
    async (projectId: string) => {
      const nextSession = sessionProjects.filter((p) => p.project_id !== projectId);
      setSessionProjects(nextSession);
      saveStoredSessionProjects(nextSession);
      setPlan(null);
      await runCorePipeline(profile, filters, nextSession, whatIfEnabled, whatIfOverrides);
      showToast("已移除本次会话临时项目");
    },
    [profile, filters, sessionProjects, whatIfEnabled, whatIfOverrides, runCorePipeline, showToast]
  );

  const handleClearSessionProjects = useCallback(async () => {
    setSessionProjects([]);
    saveStoredSessionProjects([]);
    setPlan(null);
    await runCorePipeline(profile, filters, [], whatIfEnabled, whatIfOverrides);
    showToast("已清空全部本次会话临时项目");
  }, [profile, filters, whatIfEnabled, whatIfOverrides, runCorePipeline, showToast]);

  const handleVerifyEvidence = useCallback(
    async (projectId: string) => {
      try {
        const sessionMatch = sessionProjects.find((p) => p.project_id === projectId);
        const resp = await verifyEvidence(
          sessionMatch ? { project: sessionMatch } : { project_id: projectId }
        );
        setEvidenceChecks((prev) => ({ ...prev, [projectId]: resp }));
      } catch (e) {
        setError(e instanceof Error ? e.message : "证据校验请求失败");
      }
    },
    [sessionProjects]
  );

  const handleSaveRuntimeConfig = useCallback(
    async (cfg: RuntimeAIConfig) => {
      setRuntimeConfig(cfg);
      await refreshHealth(cfg);
      showToast(
        cfg.apiKey.trim()
          ? "已启用内存级运行时 API Key（不落盘、不写入源码）"
          : "已清除运行时 API Key，恢复默认检测模式"
      );
    },
    [refreshHealth, showToast]
  );

  return {
    activeTab,
    setActiveTab,
    health,
    runtimeConfig,
    handleSaveRuntimeConfig,
    profile,
    setProfile,
    handleSelectDemoPreset,
    filters,
    setFilters,
    projects,
    projectsNote,
    sessionProjects,
    eligibility,
    simulation,
    whatIfEnabled,
    whatIfOverrides,
    setWhatIfOverrides,
    timeline,
    plan,
    sampleNotice,
    setSampleNotice,
    parseResult,
    evidenceChecks,
    loading,
    parseLoading,
    planLoading,
    error,
    setError,
    toast,
    handleApplyEvaluation,
    handleRunSimulation,
    handleResetSimulation,
    handleGeneratePlan,
    handleLoadSampleBundle,
    handleParseNotice,
    handleAddSessionProject,
    handleRemoveSessionProject,
    handleClearSessionProjects,
    handleResetProfile,
    handleVerifyEvidence,
  };
}
