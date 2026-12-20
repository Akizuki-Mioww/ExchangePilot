import type {
  AgentChatResponse,
  AgentMessage,
  CheckEligibilityResponse,
  CheckTimelineResponse,
  FeishuNotifyRequest,
  FeishuNotifyResponse,
  FetchPublicUrlResponse,
  GeneratePlanResponse,
  HealthResponse,
  JwxtSessionResponse,
  JwxtStartSessionRequest,
  ParseNoticeResponse,
  ProjectFilterState,
  ProjectListResponse,
  ProjectRecord,
  RuntimeAIConfig,
  SampleNoticeFixture,
  SimulateResponse,
  StudentProfile,
  VerifyEvidenceResponse,
  WhatIfOverrides,
} from "../types";

function buildRuntimeHeaders(runtimeConfig?: RuntimeAIConfig): Record<string, string> {
  const headers: Record<string, string> = {};
  if (runtimeConfig?.apiKey?.trim()) {
    headers["X-LLM-API-Key"] = runtimeConfig.apiKey.trim();
  }
  if (runtimeConfig?.baseUrl?.trim()) {
    headers["X-LLM-Base-Url"] = runtimeConfig.baseUrl.trim();
  }
  if (runtimeConfig?.model?.trim()) {
    headers["X-LLM-Model"] = runtimeConfig.model.trim();
  }
  return headers;
}

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, init);
  if (!response.ok) {
    const errText = await response.text();
    throw new Error(`HTTP ${response.status}: ${errText || response.statusText}`);
  }
  return (await response.json()) as T;
}

export async function fetchHealth(runtimeConfig?: RuntimeAIConfig): Promise<HealthResponse> {
  return requestJson<HealthResponse>("/api/health", {
    headers: buildRuntimeHeaders(runtimeConfig),
  });
}

export async function fetchProjects(filters?: Partial<ProjectFilterState>): Promise<ProjectListResponse> {
  const params = new URLSearchParams();
  if (filters?.region) params.set("region", filters.region);
  if (filters?.projectType) params.set("project_type", filters.projectType);
  if (filters?.applicationStatus) params.set("application_status", filters.applicationStatus);
  if (filters?.isHistoricalBatch) params.set("is_historical_batch", filters.isHistoricalBatch);
  if (filters?.keyword) params.set("keyword", filters.keyword);
  const qs = params.toString();
  return requestJson<ProjectListResponse>(`/api/projects${qs ? `?${qs}` : ""}`);
}

export async function fetchDefaultProfile(): Promise<StudentProfile> {
  return requestJson<StudentProfile>("/api/fixtures/default-profile");
}

export async function fetchSampleNotice(): Promise<SampleNoticeFixture> {
  return requestJson<SampleNoticeFixture>("/api/fixtures/sample-notice");
}

export async function checkEligibility(
  profile: StudentProfile,
  sessionProjects: ProjectRecord[],
  projectIds?: string[]
): Promise<CheckEligibilityResponse> {
  return requestJson<CheckEligibilityResponse>("/api/check-eligibility", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      profile,
      project_ids: projectIds ?? null,
      session_projects: sessionProjects,
    }),
  });
}

export async function simulateConditions(
  baseProfile: StudentProfile,
  overrides: WhatIfOverrides,
  sessionProjects: ProjectRecord[],
  projectIds?: string[]
): Promise<SimulateResponse> {
  return requestJson<SimulateResponse>("/api/simulate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      base_profile: baseProfile,
      overrides,
      project_ids: projectIds ?? null,
      session_projects: sessionProjects,
    }),
  });
}

export async function checkTimeline(
  profile: StudentProfile,
  sessionProjects: ProjectRecord[],
  projectIds?: string[]
): Promise<CheckTimelineResponse> {
  return requestJson<CheckTimelineResponse>("/api/check-timeline", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      profile,
      project_ids: projectIds ?? null,
      session_projects: sessionProjects,
    }),
  });
}

export async function generatePlan(
  profile: StudentProfile,
  sessionProjects: ProjectRecord[],
  runtimeConfig?: RuntimeAIConfig,
  projectIds?: string[]
): Promise<GeneratePlanResponse> {
  return requestJson<GeneratePlanResponse>("/api/generate-plan", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...buildRuntimeHeaders(runtimeConfig),
    },
    body: JSON.stringify({
      profile,
      project_ids: projectIds ?? null,
      session_projects: sessionProjects,
    }),
  });
}

export async function parseNotice(options: {
  file?: File | null;
  rawText?: string;
  sourceUrl?: string;
  noticeVersion?: string;
  useCachedSample?: boolean;
  runtimeConfig?: RuntimeAIConfig;
}): Promise<ParseNoticeResponse> {
  const headers = buildRuntimeHeaders(options.runtimeConfig);

  if (options.file) {
    const form = new FormData();
    form.append("file", options.file);
    if (options.rawText) form.append("raw_text", options.rawText);
    if (options.sourceUrl) form.append("source_url", options.sourceUrl);
    if (options.noticeVersion) form.append("notice_version", options.noticeVersion);
    form.append("use_cached_sample", options.useCachedSample ? "true" : "false");
    return requestJson<ParseNoticeResponse>("/api/parse-notice", {
      method: "POST",
      headers,
      body: form,
    });
  }

  return requestJson<ParseNoticeResponse>("/api/parse-notice", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...headers,
    },
    body: JSON.stringify({
      raw_text: options.rawText || null,
      source_url: options.sourceUrl || null,
      notice_version: options.noticeVersion || null,
      use_cached_sample: Boolean(options.useCachedSample),
    }),
  });
}

export async function verifyEvidence(
  target: { project_id?: string; project?: ProjectRecord }
): Promise<VerifyEvidenceResponse> {
  return requestJson<VerifyEvidenceResponse>("/api/verify-evidence", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(target),
  });
}

export async function sendAgentChat(options: {
  profile: StudentProfile;
  messages: AgentMessage[];
  sessionProjects: ProjectRecord[];
  runtimeConfig?: RuntimeAIConfig;
  projectIds?: string[] | null;
}): Promise<AgentChatResponse> {
  return requestJson<AgentChatResponse>("/api/agent/chat", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...buildRuntimeHeaders(options.runtimeConfig),
    },
    body: JSON.stringify({
      profile: options.profile,
      messages: options.messages,
      session_projects: options.sessionProjects,
      project_ids: options.projectIds ?? null,
    }),
  });
}

export async function notifyFeishu(
  payload: FeishuNotifyRequest
): Promise<FeishuNotifyResponse> {
  const response = await fetch("/api/notify/feishu", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!response.ok) {
    let detail = response.statusText;
    try {
      const errBody = (await response.json()) as { detail?: string };
      if (errBody?.detail) detail = errBody.detail;
    } catch {
      const txt = await response.text();
      if (txt) detail = txt;
    }
    throw new Error(detail || `HTTP ${response.status}`);
  }
  return (await response.json()) as FeishuNotifyResponse;
}

async function requestJsonWithDetail<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, init);
  if (!response.ok) {
    let detail = response.statusText;
    try {
      const errBody = (await response.json()) as { detail?: string };
      if (errBody?.detail) detail = errBody.detail;
    } catch {
      const txt = await response.text();
      if (txt) detail = txt;
    }
    throw new Error(detail || `HTTP ${response.status}`);
  }
  return (await response.json()) as T;
}

export async function fetchPublicNoticeUrl(url: string): Promise<FetchPublicUrlResponse> {
  return requestJsonWithDetail<FetchPublicUrlResponse>("/api/notices/fetch-public-url", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ url }),
  });
}

export async function startJwxtSession(
  payload: JwxtStartSessionRequest
): Promise<JwxtSessionResponse> {
  return requestJsonWithDetail<JwxtSessionResponse>("/api/notices/jwxt/start-session", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function getJwxtSession(sessionId: string): Promise<JwxtSessionResponse> {
  return requestJsonWithDetail<JwxtSessionResponse>(
    `/api/notices/jwxt/session/${encodeURIComponent(sessionId)}`
  );
}

export async function captureJwxtCurrent(
  sessionId: string,
  keepOpen?: boolean
): Promise<JwxtSessionResponse> {
  const init: RequestInit =
    keepOpen === undefined
      ? { method: "POST" }
      : {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ keep_open: keepOpen }),
        };
  return requestJsonWithDetail<JwxtSessionResponse>(
    `/api/notices/jwxt/capture-current/${encodeURIComponent(sessionId)}`,
    init
  );
}

export async function finishJwxtSession(sessionId: string): Promise<JwxtSessionResponse> {
  return requestJsonWithDetail<JwxtSessionResponse>(
    `/api/notices/jwxt/finish/${encodeURIComponent(sessionId)}`,
    { method: "POST" }
  );
}

export async function cancelJwxtSession(sessionId: string): Promise<JwxtSessionResponse> {
  return requestJsonWithDetail<JwxtSessionResponse>(
    `/api/notices/jwxt/cancel/${encodeURIComponent(sessionId)}`,
    { method: "POST" }
  );
}
