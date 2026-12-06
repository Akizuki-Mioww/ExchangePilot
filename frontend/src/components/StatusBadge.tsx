import type { EligibilityStatus, RiskLevel } from "../types";

const ELIGIBILITY_META: Record<
  EligibilityStatus,
  { label: string; classes: string; dot: string }
> = {
  ELIGIBLE: {
    label: "满足已知条件",
    classes: "bg-emerald-50 text-emerald-800 border-emerald-200",
    dot: "bg-emerald-500",
  },
  NOT_ELIGIBLE: {
    label: "暂不满足",
    classes: "bg-rose-50 text-rose-800 border-rose-200",
    dot: "bg-rose-500",
  },
  NEEDS_VERIFICATION: {
    label: "待核实",
    classes: "bg-amber-50 text-amber-800 border-amber-200",
    dot: "bg-amber-500",
  },
  NOT_APPLICABLE: {
    label: "不适用",
    classes: "bg-slate-100 text-slate-700 border-slate-300",
    dot: "bg-slate-400",
  },
};

export function EligibilityBadge({
  status,
  size = "md",
}: {
  status: EligibilityStatus;
  size?: "sm" | "md";
}) {
  const meta = ELIGIBILITY_META[status];
  const sizeClass =
    size === "sm"
      ? "px-2 py-0.5 text-[11px] font-medium"
      : "px-2.5 py-1 text-xs font-semibold";
  return (
    <span
      className={`inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full border ${meta.classes} ${sizeClass}`}
    >
      <span className={`h-1.5 w-1.5 rounded-full ${meta.dot}`} />
      {meta.label}
    </span>
  );
}

const RISK_META: Record<RiskLevel, { label: string; classes: string }> = {
  HIGH: {
    label: "高风险",
    classes: "bg-rose-50 text-rose-700 border-rose-200",
  },
  MEDIUM: {
    label: "需关注",
    classes: "bg-amber-50 text-amber-800 border-amber-200",
  },
  LOW: {
    label: "低风险",
    classes: "bg-emerald-50 text-emerald-700 border-emerald-200",
  },
  UNKNOWN: {
    label: "待核实",
    classes: "bg-slate-100 text-slate-700 border-slate-300",
  },
};

export function RiskBadge({ level }: { level: RiskLevel }) {
  const meta = RISK_META[level];
  return (
    <span
      className={`inline-flex shrink-0 items-center whitespace-nowrap rounded-full border px-2 py-0.5 text-[11px] font-semibold ${meta.classes}`}
    >
      {meta.label}
    </span>
  );
}
