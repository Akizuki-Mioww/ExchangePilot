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

// Advisory client-side valid ranges per exam type (hints only; the deterministic
// backend rules engine remains the single source of truth).
export const LANG_RANGES: Record<string, { total: [number, number]; sub: [number, number] }> = {
  IELTS: { total: [0, 9], sub: [0, 9] },
  TOEFL: { total: [0, 120], sub: [0, 30] },
  "CET-6": { total: [0, 710], sub: [0, 999] },
  "TEM-4": { total: [0, 100], sub: [0, 999] },
  DUOLINGO: { total: [0, 160], sub: [0, 160] },
  JLPT: { total: [0, 180], sub: [0, 999] },
  TOPIK: { total: [0, 300], sub: [0, 999] },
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
