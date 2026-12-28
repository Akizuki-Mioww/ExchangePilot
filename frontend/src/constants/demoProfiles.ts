import type { StudentProfile, WhatIfOverrides } from "../types";

export interface DemoProfilePreset {
  id: string;
  label: string;
  shortLabel: string;
  badge: string;
  description: string;
  buildProfile: (examDate: string, releaseDate: string) => StudentProfile;
  buildDefaultWhatIf: (releaseDate: string) => WhatIfOverrides;
}

export function formatLocalDateOffset(daysOffset: number): string {
  const d = new Date();
  d.setDate(d.getDate() + daysOffset);
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

const TWO_YEAR_VALID_LANGS = new Set(["IELTS", "TOEFL", "DUOLINGO", "TOPIK"]);

export function hasTwoYearValidity(testType: string): boolean {
  return TWO_YEAR_VALID_LANGS.has(testType);
}

export function addYearsToIsoDate(
  isoDate: string | null | undefined,
  years = 2
): string | null {
  if (!isoDate) return null;
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(isoDate.trim());
  if (!match) return null;
  const year = Number(match[1]) + years;
  const month = Number(match[2]);
  const day = Number(match[3]);
  const maxDay = new Date(year, month, 0).getDate();
  const clampedDay = Math.min(day, maxDay);
  return `${String(year).padStart(4, "0")}-${String(month).padStart(2, "0")}-${String(
    clampedDay
  ).padStart(2, "0")}`;
}

export function defaultScoreValidUntil(
  releaseDate: string | null | undefined,
  testType: string
): string | null {
  return hasTwoYearValidity(testType) ? addYearsToIsoDate(releaseDate, 2) : null;
}

/**
 * Curated anonymized demo profiles designed for the 20 real verified SYSU projects
 * (12 Lingnan 2024F–2026F + 8 Tourism 2026S–2027S) without altering any official dataset.
 *
 * Default first-load preset is "tourism-junior-multistate" so users immediately observe
 * multi-state outcomes (NEEDS_VERIFICATION / NOT_ELIGIBLE with IELTS writing subscore gap /
 * NOT_APPLICABLE across colleges) instead of an all-NOT_APPLICABLE blank view.
 */
export const DEMO_PROFILE_PRESETS: readonly DemoProfilePreset[] = [
  {
    id: "tourism-junior-multistate",
    label: "旅游学院大三（多态对比示例）",
    shortLabel: "旅游学院大三（多态对比）",
    badge: "默认推荐",
    description:
      "立刻展示待核实、暂不满足（含 2027 春 MCI 雅思写作 5.0 < 5.5 小分缺口与批次截止）及跨学院不适用对比。",
    buildProfile: (examDate, releaseDate) => ({
      college: "旅游学院",
      major: "旅游管理",
      enrollment_year: 2024,
      grade: "大三",
      gpa: 3.4,
      gpa_scale: 4.0,
      language_scores: [
        {
          test_type: "IELTS",
          total_score: 6.0,
          subscores: {
            listening: 6.0,
            reading: 6.5,
            writing: 5.0,
            speaking: 5.5,
          },
          score_valid_until: defaultScoreValidUntil(releaseDate, "IELTS"),
          is_estimated: false,
        },
        {
          test_type: "CET-6",
          total_score: 450,
          subscores: {} as Record<string, number | null>,
          score_valid_until: null,
          is_estimated: false,
        },
      ],
      expected_exam_date: examDate,
      expected_score_release_date: releaseDate,
      target_term: "2027春",
      preferred_regions: ["奥地利", "澳门", "日本"],
    }),
    buildDefaultWhatIf: (releaseDate) => ({
      gpa: 3.6,
      language_test_type: "IELTS",
      language_total_score: 6.5,
      language_subscores: {
        listening: 6.0,
        reading: 6.5,
        writing: 6.0,
        speaking: 6.0,
      },
      expected_score_release_date: releaseDate,
    }),
  },
  {
    id: "lingnan-2024-junior",
    label: "岭南学院 2024 级大三（2026 秋批次）",
    shortLabel: "岭南 2024 级大三（2026秋）",
    badge: "届别命中",
    description:
      "精确命中 2026 秋岭南学院 2024 级真实批次（考明斯基大学、春田学院），展示定性成绩待核实与届别自动隔离。",
    buildProfile: (examDate, releaseDate) => ({
      college: "岭南学院",
      major: "金融学",
      enrollment_year: 2024,
      grade: "大三",
      gpa: 3.5,
      gpa_scale: 4.0,
      language_scores: [
        {
          test_type: "IELTS",
          total_score: 6.0,
          subscores: {
            listening: 6.0,
            reading: 6.0,
            writing: 6.0,
            speaking: 6.0,
          },
          score_valid_until: defaultScoreValidUntil(releaseDate, "IELTS"),
          is_estimated: false,
        },
      ],
      expected_exam_date: examDate,
      expected_score_release_date: releaseDate,
      target_term: "2026秋",
      preferred_regions: ["欧洲", "美国"],
    }),
    buildDefaultWhatIf: (releaseDate) => ({
      gpa: 3.7,
      language_test_type: "IELTS",
      language_total_score: 7.0,
      language_subscores: {
        listening: 7.0,
        reading: 7.0,
        writing: 6.5,
        speaking: 6.5,
      },
      expected_score_release_date: releaseDate,
    }),
  },
  {
    id: "lingnan-2025-sophomore",
    label: "岭南学院 2025 级大二（香港大学 2027 秋演示）",
    shortLabel: "岭南 2025 级大二（2027秋）",
    badge: "新通知演示",
    description:
      "匹配「香港大学 2027 秋（限 2025/2026 级）」最新教务启事样例；初始雅思 6.0（距 6.5 差 0.5），适合一键演示 What-if 提分模拟与出分排期核验。",
    buildProfile: (examDate, releaseDate) => ({
      college: "岭南学院",
      major: "金融学",
      enrollment_year: 2025,
      grade: "大二",
      gpa: 3.2,
      gpa_scale: 4.0,
      language_scores: [
        {
          test_type: "IELTS",
          total_score: 6.0,
          subscores: {
            listening: 6.0,
            reading: 6.0,
            writing: 6.0,
            speaking: 6.0,
          },
          score_valid_until: defaultScoreValidUntil(releaseDate, "IELTS"),
          is_estimated: false,
        },
      ],
      expected_exam_date: examDate,
      expected_score_release_date: releaseDate,
      target_term: "2027秋",
      preferred_regions: ["中国香港", "新加坡", "英国", "欧洲"],
    }),
    buildDefaultWhatIf: (releaseDate) => ({
      gpa: 3.5,
      language_test_type: "IELTS",
      language_total_score: 7.0,
      language_subscores: {
        listening: 7.0,
        reading: 7.0,
        writing: 6.5,
        speaking: 6.5,
      },
      expected_score_release_date: releaseDate,
    }),
  },
];

export const DEFAULT_DEMO_PRESET: DemoProfilePreset = DEMO_PROFILE_PRESETS[2];
export const SAMPLE_BUNDLE_PRESET: DemoProfilePreset = DEMO_PROFILE_PRESETS[2];
