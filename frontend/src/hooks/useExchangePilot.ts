import { useCallback, useEffect, useState } from "react";
import {
  checkEligibility,
  checkTimeline,
  fetchDefaultProfile,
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

function formatLocalDateOffset(daysOffset: number): string {
  const d = new Date();
  d.setDate(d.getDate() + daysOffset);
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

const GRADE_OFFSETS: Record<string, number> = {
  大一: 0,
  大二: 1,
  大三: 2,
  大四: 3,
  大五: 4,
};

function enrollmentYearForGrade(grade: string): number {
  const now = new Date();
  // Academic year flips in September: e.g. Dec 2026 -> 大一=2026, 大二=2025, 大三=2024, 大四=2023
  const freshmanYear = now.getMonth() + 1 >= 9 ? now.getFullYear() : now.getFullYear() - 1;
  return freshmanYear - (GRADE_OFFSETS[grade] ?? 1);
}

const DEFAULT_EXAM_DATE = formatLocalDateOffset(0);
const DEFAULT_RELEASE_DATE = formatLocalDateOffset(14);

const INITIAL_PROFILE: StudentProfile = {
  college: "岭南学院",
  major: "金融学",
  enrollment_year: enrollmentYearForGrade("大二"),
  grade: "大二",
  gpa: 3.2,
  gpa_scale: 4.0,
  language_scores: [
    {
      test_type: "IELTS",
      total_score: 6.0,
      subscores: { listening: 6.0, reading: 6.5, writing: 5.5, speaking: 6.0 },
      score_valid_until: "2027-08-31",
      is_estimated: false,
    },
  ],
  expected_exam_date: DEFAULT_EXAM_DATE,
  expected_score_release_date: DEFAULT_RELEASE_DATE,
  target_term: "2026秋",
  preferred_regions: ["新加坡", "英国", "欧洲"],
};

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

  const [profile, setProfile] = useState<StudentProfile>(INITIAL_PROFILE);
  const [filters, setFilters] = useState<ProjectFilterState>(INITIAL_FILTERS);
  const [projects, setProjects] = useState<ProjectRecord[]>([]);
  const [sessionProjects, setSessionProjects] = useState<ProjectRecord[]>([]);
  const [projectsNote, setProjectsNote] = useState<string>("");

  const [eligibility, setEligibility] = useState<CheckEligibilityResponse | null>(null);
  const [simulation, setSimulation] = useState<SimulateResponse | null>(null);
  const [whatIfEnabled, setWhatIfEnabled] = useState<boolean>(false);
  const [whatIfOverrides, setWhatIfOverrides] = useState<WhatIfOverrides>({
    gpa: 3.5,
    language_test_type: "IELTS",
    language_total_score: 6.5,
    language_subscores: { writing: 6.0 },
    expected_score_release_date: DEFAULT_RELEASE_DATE,
  });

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

  // Initial bootstrap
  useEffect(() => {
    let active = true;
    (async () => {
      try {
        const [h, defProfile] = await Promise.all([
          fetchHealth(),
          fetchDefaultProfile(),
        ]);
        if (!active) return;
        const todayProfile: StudentProfile = {
          ...defProfile,
          enrollment_year: enrollmentYearForGrade(defProfile.grade),
          expected_exam_date: formatLocalDateOffset(0),
          expected_score_release_date: formatLocalDateOffset(14),
        };
        setHealth(h);
        setProfile(todayProfile);
        await runCorePipeline(todayProfile, INITIAL_FILTERS, [], false, whatIfOverrides);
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
      const [defProfile, noticeFixture, cachedParse] = await Promise.all([
        fetchDefaultProfile(),
        fetchSampleNotice(),
        parseNotice({ useCachedSample: true }),
      ]);
      setProfile(defProfile);
      setFilters(INITIAL_FILTERS);
      setSampleNotice(noticeFixture);
      setParseResult(cachedParse);
      setWhatIfEnabled(false);
      setSimulation(null);
      await runCorePipeline(defProfile, INITIAL_FILTERS, sessionProjects, false, whatIfOverrides);
      showToast("已一键填入岭南学院样例档案，并预载样例通知与解析草稿！");
    } catch (e) {
      setError(e instanceof Error ? e.message : "加载样例数据失败");
    } finally {
      setLoading(false);
    }
  }, [runCorePipeline, sessionProjects, whatIfOverrides, showToast]);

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
    async (reviewedProject: ProjectRecord) => {
      const tagged: ProjectRecord = {
        ...reviewedProject,
        is_session_only: true,
      };
      const nextSession = [
        ...sessionProjects.filter((p) => p.project_id !== tagged.project_id),
        tagged,
      ];
      setSessionProjects(nextSession);
      setPlan(null);
      await runCorePipeline(profile, filters, nextSession, whatIfEnabled, whatIfOverrides);
      setActiveTab("workbench");
      showToast(`已将「${tagged.university}」加入本次会话比对（未写入公共库）`);
    },
    [profile, filters, sessionProjects, whatIfEnabled, whatIfOverrides, runCorePipeline, showToast]
  );

  const handleRemoveSessionProject = useCallback(
    async (projectId: string) => {
      const nextSession = sessionProjects.filter((p) => p.project_id !== projectId);
      setSessionProjects(nextSession);
      setPlan(null);
      await runCorePipeline(profile, filters, nextSession, whatIfEnabled, whatIfOverrides);
      showToast("已移除本次会话临时项目");
    },
    [profile, filters, sessionProjects, whatIfEnabled, whatIfOverrides, runCorePipeline, showToast]
  );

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
    handleVerifyEvidence,
  };
}
