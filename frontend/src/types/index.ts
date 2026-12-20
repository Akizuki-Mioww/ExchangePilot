/**
 * Unified TypeScript contracts strictly aligned with backend/schemas/*.py.
 * Any schema changes MUST be synchronized across backend/schemas/, docs/api_contract.md,
 * and this file.
 */

export type EligibilityStatus =
  | "ELIGIBLE"
  | "NOT_ELIGIBLE"
  | "NEEDS_VERIFICATION"
  | "NOT_APPLICABLE";

export type ProjectType = "校级" | "院级";

export type ApplicationStatus = "开放" | "截止" | "尚未开放" | "状态待核实";

export type TriState = "是" | "否" | "未知";

export type VerificationStatus =
  | "已人工核验"
  | "演示样例（非最终核验库）"
  | "AI待复核"
  | "存在冲突待核实";

export type RiskLevel = "HIGH" | "MEDIUM" | "LOW" | "UNKNOWN";

export interface EvidenceItem {
  quote: string | null;
  location: string | null;
  source_url: string | null;
  notice_version: string | null;
  is_missing: boolean;
  missing_reason: string | null;
  conflict_flag: boolean;
}

export interface EligibleStudentsRule {
  all_colleges: boolean;
  colleges: string[];
  majors: string[];
  grades: string[];
  raw_text: string | null;
}

export interface GpaRequirement {
  min_gpa: number | null;
  scale: number | null;
  scale_label: string | null;
  raw_text: string | null;
}

export interface LanguageOption {
  test_type: string;
  min_total: number | null;
  min_level?: string | null;
  min_subscores: Record<string, number>;
  raw_text: string | null;
}

export interface ExchangePeriod {
  start_ym: string | null;
  end_ym: string | null;
  raw_text: string | null;
}

export interface ProjectRecord {
  project_id: string;
  university: string;
  project_name: string | null;
  country_region: string;
  project_type: ProjectType;
  academic_term: string;
  eligible_students: EligibleStudentsRule | null;
  gpa_requirement: GpaRequirement | null;
  language_requirements: LanguageOption[] | null;
  application_deadline: string | null;
  language_deadline: string | null;
  required_documents: string[] | null;
  source_url: string | null;
  application_status: ApplicationStatus;
  allow_late_language: TriState;
  exchange_period: ExchangePeriod | null;
  is_historical_batch: TriState;
  conflict_note: string | null;
  evidence: Record<string, EvidenceItem[]>;
  missing_reasons: Record<string, string>;
  verification_status: VerificationStatus;
  verified_at: string | null;
  is_demo_fixture: boolean;
  is_session_only: boolean;
}

export interface ProjectListResponse {
  total: number;
  items: ProjectRecord[];
  contains_demo_fixtures: boolean;
  note: string;
}

export interface LanguageScore {
  test_type: string;
  total_score: number | null;
  level?: string | null;
  subscores: Record<string, number | null>;
  score_valid_until: string | null;
  is_estimated: boolean;
}

export interface StudentProfile {
  college: string;
  major: string;
  enrollment_year: number;
  grade: string;
  gpa: number | null;
  gpa_scale: number;
  language_scores: LanguageScore[];
  expected_exam_date: string | null;
  expected_score_release_date: string | null;
  target_term: string;
  preferred_regions: string[];
}

export interface RequirementCheckItem {
  dimension: string;
  label: string;
  status: EligibilityStatus;
  reason: string;
  gap_value: string | null;
  evidence_keys: string[];
  evidences: EvidenceItem[];
  missing_reason: string | null;
}

export interface ProjectEligibilityResult {
  project_id: string;
  university: string;
  project_name: string | null;
  country_region: string;
  project_type: ProjectType;
  academic_term: string;
  application_status: ApplicationStatus;
  is_historical_batch: TriState;
  verification_status: VerificationStatus;
  is_demo_fixture: boolean;
  is_session_only: boolean;
  overall_status: EligibilityStatus;
  summary: string;
  gaps: string[];
  verification_notes: string[];
  checks: RequirementCheckItem[];
  evidence: Record<string, EvidenceItem[]>;
  missing_reasons: Record<string, string>;
  conflict_note: string | null;
}

export interface CheckEligibilityResponse {
  results: ProjectEligibilityResult[];
  summary_counts: Record<EligibilityStatus, number>;
  evaluated_at: string;
  disclaimer: string;
}

export interface TimelineEvent {
  event_id: string;
  project_id: string | null;
  project_label: string;
  event_type:
    | "APPLICATION_DEADLINE"
    | "LANGUAGE_DEADLINE"
    | "EXPECTED_EXAM"
    | "EXPECTED_SCORE_RELEASE"
    | "SCORE_EXPIRY"
    | "EXCHANGE_START"
    | "EXCHANGE_END";
  date: string;
  title: string;
  risk_level: RiskLevel;
  note: string | null;
}

export interface TimelineConflict {
  conflict_id: string;
  conflict_type:
    | "SCORE_AFTER_DEADLINE"
    | "LATE_LANGUAGE_UNKNOWN"
    | "SCORE_EXPIRED"
    | "TERM_OVERLAP"
    | "MISSING_DATE"
    | "TIGHT_DEADLINE";
  severity: RiskLevel;
  project_ids: string[];
  title: string;
  detail: string;
  needs_verification: boolean;
  evidence_keys: string[];
}

export interface ProjectTimelineSummary {
  project_id: string;
  university: string;
  academic_term: string;
  application_deadline: string | null;
  language_deadline: string | null;
  allow_late_language: TriState;
  exchange_period: ExchangePeriod | null;
  is_historical_batch: TriState;
  risk_level: RiskLevel;
  risk_summary: string;
}

export interface CheckTimelineResponse {
  events: TimelineEvent[];
  conflicts: TimelineConflict[];
  project_timelines: ProjectTimelineSummary[];
  checked_at: string;
}

export interface WhatIfOverrides {
  gpa?: number | null;
  gpa_scale?: number | null;
  language_test_type?: string | null;
  language_total_score?: number | null;
  language_level?: string | null;
  language_subscores?: Record<string, number> | null;
  expected_exam_date?: string | null;
  expected_score_release_date?: string | null;
}

export interface SimulationProjectDiff {
  project_id: string;
  university: string;
  before_status: EligibilityStatus;
  after_status: EligibilityStatus;
  newly_eligible: boolean;
  status_changed: boolean;
  resolved_gaps: string[];
  remaining_gaps: string[];
  after_result: ProjectEligibilityResult;
}

export interface SimulateResponse {
  simulated_profile: StudentProfile;
  diffs: SimulationProjectDiff[];
  newly_eligible_ids: string[];
  before_summary_counts: Record<EligibilityStatus, number>;
  after_summary_counts: Record<EligibilityStatus, number>;
  timeline_after: CheckTimelineResponse;
}

export interface UncertainFieldItem {
  field_path: string;
  reason: string;
  severity: RiskLevel;
}

export interface ParseNoticeResponse {
  mode: "LIVE_AI" | "CACHED_SAMPLE" | "UNAVAILABLE_NO_KEY" | "DOCUMENT_ERROR";
  is_live_ai: boolean;
  is_cached_sample: boolean;
  source_label: string;
  message: string;
  file_name: string | null;
  extracted_text_preview: string | null;
  draft_project: ProjectRecord | null;
  needs_manual_review: boolean;
  uncertain_fields: UncertainFieldItem[];
  warnings: string[];
}

export interface PlanItem {
  item_id: string;
  title: string;
  detail: string;
  project_id: string | null;
  suggested_due_date: string | null;
  priority: "HIGH" | "MEDIUM" | "LOW";
  source_tag: string;
  evidence_refs: string[];
}

export interface GeneratePlanResponse {
  mode: "LIVE_AI" | "RULE_BASED_NO_KEY";
  mode_label: string;
  overview: string;
  source_facts: PlanItem[];
  ai_inferences: PlanItem[];
  items_to_verify: PlanItem[];
  disclaimer: string;
  generated_at: string;
}

export interface EvidenceVerificationItem {
  field_path: string;
  label: string;
  status: "VERIFIED" | "MISSING_ANNOTATED" | "CONFLICT_PRESERVED" | "UNVERIFIED";
  has_evidence: boolean;
  has_missing_annotation: boolean;
  evidence_count: number;
  note: string;
}

export interface VerifyEvidenceResponse {
  project_id: string;
  passed: boolean;
  coverage_ratio: number;
  total_checked: number;
  verified_count: number;
  missing_annotated_count: number;
  unverified_count: number;
  conflict_count: number;
  items: EvidenceVerificationItem[];
  summary: string;
}

export interface HealthResponse {
  status: string;
  app: string;
  version: string;
  db_projects_count: number;
  static_ready: boolean;
  ai_online: boolean;
  mode: "ONLINE_AI" | "NO_KEY_DEMO";
  mode_label: string;
  model: string | null;
  disclaimer: string;
}

export interface SampleNoticeFixture {
  file_name: string;
  source_label: string;
  source_url: string;
  notice_version: string;
  raw_text: string;
}

export interface RuntimeAIConfig {
  apiKey: string;
  baseUrl: string;
  model: string;
}

export interface ProjectFilterState {
  region: string;
  projectType: string;
  applicationStatus: string;
  isHistoricalBatch: string;
  keyword: string;
}

export interface AgentMessage {
  role: "user" | "assistant";
  content: string;
}

export interface ToolCallTraceItem {
  step: number;
  tool_name: string;
  arguments_summary: string;
  result_summary: string;
  elapsed_ms: number;
  ok: boolean;
}

export interface AgentChatRequest {
  profile: StudentProfile;
  messages: AgentMessage[];
  session_projects: ProjectRecord[];
  project_ids?: string[] | null;
}

export interface AgentChatResponse {
  mode: "LIVE_AI" | "UNAVAILABLE_NO_KEY" | "ERROR";
  mode_label: string;
  reply: string;
  tool_trace: ToolCallTraceItem[];
  steps_used: number;
  max_steps_reached: boolean;
  model: string | null;
  disclaimer: string;
  generated_at: string;
}

export interface FeishuNotifyRequest {
  webhook_url: string;
  title?: string | null;
  profile_summary?: string | null;
  conflicts: TimelineConflict[];
  project_timelines: ProjectTimelineSummary[];
  only_high_risk?: boolean;
  what_if_enabled?: boolean;
}

export interface FeishuNotifyResponse {
  ok: boolean;
  status_code: number | null;
  sent_alerts_count: number;
  sent_projects_count: number;
  message: string;
  sent_at: string;
}

export type PublicFetchStatus =
  | "OK"
  | "AUTH_REQUIRED"
  | "BLOCKED_DOMAIN"
  | "FETCH_ERROR";

export type JwxtSessionStatus =
  | "STARTING"
  | "WAITING_LOGIN"
  | "SEARCHING_NOTICE"
  | "WAITING_USER_OPEN_NOTICE"
  | "COMPLETED"
  | "CANCELLED"
  | "TIMEOUT"
  | "ERROR"
  | "DEPENDENCY_MISSING";

export interface FetchedAttachment {
  name: string;
  url: string;
  file_type: string | null;
}

export interface FetchPublicUrlRequest {
  url: string;
}

export interface FetchPublicUrlResponse {
  status: PublicFetchStatus;
  title: string | null;
  published_date: string | null;
  source_url: string;
  raw_text: string | null;
  attachments: FetchedAttachment[];
  fetched_count: number;
  warnings: string[];
  message: string;
  compliance_note: string;
}

export interface JwxtFetchedNoticeItem {
  title: string | null;
  published_date: string | null;
  source_url: string | null;
  raw_text: string;
  attachments: FetchedAttachment[];
  warnings: string[];
  captured_at: string;
}

export interface JwxtStartSessionRequest {
  entry_url?: string | null;
  section_keyword?: string;
  notice_keywords?: string[];
  timeout_seconds?: number;
  max_items?: number | null;
  keep_open_after_capture?: boolean;
  auto_locate?: boolean;
}

export interface JwxtSessionResponse {
  session_id: string | null;
  status: JwxtSessionStatus;
  entry_url: string;
  current_url: string | null;
  title: string | null;
  published_date: string | null;
  source_url: string | null;
  raw_text: string | null;
  attachments: FetchedAttachment[];
  fetched_items: JwxtFetchedNoticeItem[];
  fetched_count: number;
  max_items: number | null;
  keep_open_after_capture: boolean;
  warnings: string[];
  message: string;
  compliance_note: string;
  install_hint: string | null;
  can_capture_current: boolean;
  browser_closed: boolean;
  updated_at: string;
}

export type ActiveTab = "workbench" | "parser" | "timeline";
