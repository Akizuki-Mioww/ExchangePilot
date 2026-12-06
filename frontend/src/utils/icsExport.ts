import type { RiskLevel, StudentProfile, TimelineEvent } from "../types";

const EVENT_TYPE_LABELS: Record<TimelineEvent["event_type"], string> = {
  APPLICATION_DEADLINE: "网申截止",
  LANGUAGE_DEADLINE: "语言截止",
  EXPECTED_EXAM: "预计考试",
  EXPECTED_SCORE_RELEASE: "预计出分",
  SCORE_EXPIRY: "成绩到期",
  EXCHANGE_START: "交换开始",
  EXCHANGE_END: "交换结束",
};

const RISK_LABELS: Record<RiskLevel, string> = {
  HIGH: "高风险",
  MEDIUM: "需关注",
  LOW: "低风险",
  UNKNOWN: "待核实",
};

const DEADLINE_EVENT_TYPES = new Set<TimelineEvent["event_type"]>([
  "APPLICATION_DEADLINE",
  "LANGUAGE_DEADLINE",
]);

interface ParsedCalendarDate {
  year: number;
  month: number;
  day: number;
  isMonthOnly: boolean;
}

export interface IcsBuildResult {
  content: string;
  exportedCount: number;
  skippedCount: number;
  alarmCount: number;
}

function pad2(n: number): string {
  return String(n).padStart(2, "0");
}

function formatYmdCompact(year: number, month: number, day: number): string {
  return `${String(year).padStart(4, "0")}${pad2(month)}${pad2(day)}`;
}

function formatUtcTimestamp(date: Date): string {
  return (
    `${date.getUTCFullYear()}` +
    `${pad2(date.getUTCMonth() + 1)}` +
    `${pad2(date.getUTCDate())}T` +
    `${pad2(date.getUTCHours())}` +
    `${pad2(date.getUTCMinutes())}` +
    `${pad2(date.getUTCSeconds())}Z`
  );
}

/**
 * Parse ISO YYYY-MM-DD or YYYY-MM strings into validated calendar dates.
 * Returns null for invalid or non-calendar strings so malformed dates never
 * corrupt the generated .ics file.
 */
export function parseEventCalendarDate(raw: string): ParsedCalendarDate | null {
  const trimmed = raw.trim();
  const fullMatch = /^(\d{4})-(\d{2})-(\d{2})$/.exec(trimmed);
  if (fullMatch) {
    const year = Number(fullMatch[1]);
    const month = Number(fullMatch[2]);
    const day = Number(fullMatch[3]);
    const probe = new Date(Date.UTC(year, month - 1, day));
    if (
      probe.getUTCFullYear() === year &&
      probe.getUTCMonth() + 1 === month &&
      probe.getUTCDate() === day
    ) {
      return { year, month, day, isMonthOnly: false };
    }
    return null;
  }

  const ymMatch = /^(\d{4})-(\d{2})$/.exec(trimmed);
  if (ymMatch) {
    const year = Number(ymMatch[1]);
    const month = Number(ymMatch[2]);
    if (month >= 1 && month <= 12) {
      return { year, month, day: 1, isMonthOnly: true };
    }
  }

  return null;
}

/**
 * Compute exclusive next calendar day (RFC 5545 all-day DTEND).
 */
function nextDayCompact(d: ParsedCalendarDate): string {
  const next = new Date(Date.UTC(d.year, d.month - 1, d.day + 1));
  return formatYmdCompact(
    next.getUTCFullYear(),
    next.getUTCMonth() + 1,
    next.getUTCDate()
  );
}

/**
 * Escape TEXT values per RFC 5545 Section 3.3.11.
 */
export function escapeIcsText(value: string): string {
  return value
    .replace(/\\/g, "\\\\")
    .replace(/\r\n/g, "\n")
    .replace(/\r/g, "\n")
    .replace(/\n/g, "\\n")
    .replace(/;/g, "\\;")
    .replace(/,/g, "\\,");
}

/**
 * Fold a single iCalendar content line to <= 75 UTF-8 octets per RFC 5545 Section 3.1,
 * iterating by Unicode code points so multi-byte Chinese characters are never split.
 */
export function foldIcsLine(line: string): string {
  const encoder = new TextEncoder();
  if (encoder.encode(line).length <= 75) {
    return line;
  }

  const chunks: string[] = [];
  let current = "";
  let currentBytes = 0;
  let limit = 75;

  for (const char of line) {
    const charBytes = encoder.encode(char).length;
    if (currentBytes + charBytes > limit && current.length > 0) {
      chunks.push(current);
      current = ` ${char}`;
      currentBytes = 1 + charBytes;
      limit = 75;
    } else {
      current += char;
      currentBytes += charBytes;
    }
  }
  if (current.length > 0) {
    chunks.push(current);
  }
  return chunks.join("\r\n");
}

function sanitizeUidPart(raw: string, fallbackIndex: number): string {
  const cleaned = raw.replace(/[^A-Za-z0-9._-]/g, "-").replace(/-+/g, "-").replace(/^-|-$/g, "");
  return cleaned || `event-${fallbackIndex}`;
}

export function countExportableTimelineEvents(events: TimelineEvent[]): number {
  let count = 0;
  for (const ev of events) {
    if (parseEventCalendarDate(ev.date)) count += 1;
  }
  return count;
}

/**
 * Build an RFC 5545 compliant .ics calendar string from deterministic TimelineEvent items.
 * Automatically attaches 7-day (-P7D) and 3-day (-P3D) VALARM reminders to all
 * APPLICATION_DEADLINE and LANGUAGE_DEADLINE events.
 */
export function buildTimelineIcs(
  events: TimelineEvent[],
  options?: {
    profile?: StudentProfile | null;
    whatIfEnabled?: boolean;
    now?: Date;
  }
): IcsBuildResult {
  const now = options?.now ?? new Date();
  const dtstamp = formatUtcTimestamp(now);
  const profileTag = options?.profile
    ? `${options.profile.college}·${options.profile.major}（${options.profile.target_term}）`
    : "SYSU 国际交换申请";
  const calName = options?.whatIfEnabled
    ? `ExchangePilot 交换排期（What-if 模拟 · ${profileTag}）`
    : `ExchangePilot 交换排期（${profileTag}）`;

  const lines: string[] = [
    "BEGIN:VCALENDAR",
    "VERSION:2.0",
    "PRODID:-//ExchangePilot//SYSU Exchange Workbench//ZH",
    "CALSCALE:GREGORIAN",
    "METHOD:PUBLISH",
    `X-WR-CALNAME:${escapeIcsText(calName)}`,
    "X-WR-TIMEZONE:Asia/Shanghai",
  ];

  let exportedCount = 0;
  let skippedCount = 0;
  let alarmCount = 0;

  events.forEach((ev, idx) => {
    const parsed = parseEventCalendarDate(ev.date);
    if (!parsed) {
      skippedCount += 1;
      return;
    }

    exportedCount += 1;
    const typeLabel = EVENT_TYPE_LABELS[ev.event_type] ?? ev.event_type;
    const riskLabel = RISK_LABELS[ev.risk_level] ?? ev.risk_level;
    const dtStart = formatYmdCompact(parsed.year, parsed.month, parsed.day);
    const dtEnd = nextDayCompact(parsed);
    const uid = `${sanitizeUidPart(ev.event_id, idx)}-${dtStart}@exchangepilot.sysu.local`;

    const summary = `[${typeLabel}] ${ev.title}`;
    const descParts: string[] = [
      `类型：${typeLabel}`,
      `关联对象：${ev.project_label}`,
      `原始日期：${ev.date}`,
      `风险等级：${riskLabel}`,
    ];
    if (ev.note) {
      descParts.push(`说明：${ev.note}`);
    }
    if (parsed.isMonthOnly) {
      descParts.push(`备注：原文仅精确至年月（${ev.date}），日历按当月 1 日占位展示，请以学校官方行前通知为准。`);
    }
    if (options?.whatIfEnabled) {
      descParts.push("来源：ExchangePilot What-if 情景模拟排期。");
    }
    descParts.push("免责声明：仅供个人申请排期辅助，请以中山大学及合作院校官方最新通知为准。");

    lines.push("BEGIN:VEVENT");
    lines.push(`UID:${uid}`);
    lines.push(`DTSTAMP:${dtstamp}`);
    lines.push(`DTSTART;VALUE=DATE:${dtStart}`);
    lines.push(`DTEND;VALUE=DATE:${dtEnd}`);
    lines.push(`SUMMARY:${escapeIcsText(summary)}`);
    lines.push(`DESCRIPTION:${escapeIcsText(descParts.join("\n"))}`);
    lines.push(`CATEGORIES:${escapeIcsText("ExchangePilot")},${escapeIcsText(typeLabel)}`);
    lines.push("TRANSP:TRANSPARENT");

    if (DEADLINE_EVENT_TYPES.has(ev.event_type)) {
      const reminders: Array<{ trigger: string; label: string }> = [
        { trigger: "-P7D", label: "提前 7 天提醒" },
        { trigger: "-P3D", label: "提前 3 天提醒" },
      ];
      for (const alarm of reminders) {
        alarmCount += 1;
        lines.push("BEGIN:VALARM");
        lines.push("ACTION:DISPLAY");
        lines.push(`TRIGGER:${alarm.trigger}`);
        lines.push(
          `DESCRIPTION:${escapeIcsText(`${alarm.label}：${ev.title}（截止日期 ${ev.date}）`)}`
        );
        lines.push("END:VALARM");
      }
    }

    lines.push("END:VEVENT");
  });

  lines.push("END:VCALENDAR");

  const folded = lines.map(foldIcsLine).join("\r\n") + "\r\n";
  return {
    content: folded,
    exportedCount,
    skippedCount,
    alarmCount,
  };
}

/**
 * Generate and trigger a browser download of the .ics calendar file.
 */
export function downloadTimelineIcs(
  events: TimelineEvent[],
  options?: {
    profile?: StudentProfile | null;
    whatIfEnabled?: boolean;
    fileName?: string;
  }
): IcsBuildResult {
  const result = buildTimelineIcs(events, options);
  if (result.exportedCount === 0) {
    return result;
  }

  const blob = new Blob([result.content], {
    type: "text/calendar;charset=utf-8",
  });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  const dateStamp = new Date().toISOString().slice(0, 10);
  anchor.href = url;
  anchor.download =
    options?.fileName ?? `ExchangePilot_排期日历_${dateStamp}.ics`;
  document.body.appendChild(anchor);
  anchor.click();
  document.body.removeChild(anchor);
  URL.revokeObjectURL(url);
  return result;
}
