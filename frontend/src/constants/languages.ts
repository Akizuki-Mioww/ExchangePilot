/**
 * Shared language-exam constants aligned with backend rules engine aliases
 * (canonical values: IELTS / TOEFL / CET-6 / TEM-4 / DUOLINGO / JLPT / TOPIK).
 * Any new exam type must be added here AND in backend/rules/engine.py.
 */

export const LANG_OPTIONS: Array<{ value: string; label: string }> = [
  { value: "IELTS", label: "IELTS（雅思）" },
  { value: "TOEFL", label: "TOEFL（托福）" },
  { value: "CET-6", label: "CET-6（大学英语六级）" },
  { value: "TEM-4", label: "TEM-4（英语专四）" },
  { value: "DUOLINGO", label: "DUOLINGO（多邻国）" },
  { value: "JLPT", label: "JLPT（日语能力考）" },
  { value: "TOPIK", label: "TOPIK（韩语能力考）" },
];

// Level-based exams ordered from highest to lowest proficiency.
export const LANG_LEVEL_OPTIONS: Record<string, Array<{ value: string; label: string }>> = {
  JLPT: [
    { value: "N1", label: "N1（最高级）" },
    { value: "N2", label: "N2" },
    { value: "N3", label: "N3" },
    { value: "N4", label: "N4" },
    { value: "N5", label: "N5" },
  ],
  TOPIK: [
    { value: "6级", label: "6级（最高级）" },
    { value: "5级", label: "5级" },
    { value: "4级", label: "4级" },
    { value: "3级", label: "3级" },
    { value: "2级", label: "2级" },
    { value: "1级", label: "1级" },
  ],
};

export function isLevelBasedLang(testType: string): boolean {
  return Boolean(LANG_LEVEL_OPTIONS[testType]);
}

// Advisory client-side valid ranges per exam type (hints only; the deterministic
// backend rules engine remains the single source of truth).
export const LANG_RANGES: Record<string, { total: [number, number]; sub: [number, number] }> = {
  IELTS: { total: [0, 9], sub: [0, 9] },
  TOEFL: { total: [0, 120], sub: [0, 30] },
  "CET-6": { total: [0, 710], sub: [0, 999] },
  "TEM-4": { total: [0, 100], sub: [0, 999] },
  DUOLINGO: { total: [0, 160], sub: [0, 160] },
  JLPT: { total: [0, 180], sub: [0, 999] },
  TOPIK: { total: [1, 6], sub: [0, 999] },
};

export const SUBSCORE_FIELDS = [
  { k: "listening", label: "听力" },
  { k: "reading", label: "阅读" },
  { k: "writing", label: "写作" },
  { k: "speaking", label: "口语" },
];

export function langLabel(testType: string): string {
  return LANG_OPTIONS.find((opt) => opt.value === testType)?.label ?? testType;
}
