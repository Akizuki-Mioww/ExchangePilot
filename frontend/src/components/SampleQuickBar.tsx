import { Info, Sparkles, X } from "lucide-react";
import type { ProjectRecord } from "../types";

interface SampleQuickBarProps {
  projectsNote: string;
  sessionProjects: ProjectRecord[];
  onRemoveSessionProject: (projectId: string) => void;
}

export function SampleQuickBar({
  projectsNote,
  sessionProjects,
  onRemoveSessionProject,
}: SampleQuickBarProps) {
  return (
    <div className="mb-5 space-y-2.5">
      {projectsNote && (
        <div className="surface-card flex items-start gap-2.5 rounded-xl px-4 py-2.5 text-xs text-slate-700">
          <Info className="mt-0.5 h-4 w-4 shrink-0 text-sysu-600" />
          <span className="leading-relaxed">{projectsNote}</span>
        </div>
      )}

      {sessionProjects.length > 0 && (
        <div className="flex flex-wrap items-center gap-2 rounded-xl border border-indigo-200/80 bg-indigo-50/70 px-4 py-2.5 text-xs text-indigo-950">
          <span className="inline-flex items-center gap-1.5 font-semibold">
            <Sparkles className="h-3.5 w-3.5 text-indigo-600" />
            本次会话临时加入比对（不写入公共库）：
          </span>
          {sessionProjects.map((sp) => (
            <span
              key={sp.project_id}
              className="inline-flex items-center gap-1 rounded-full border border-indigo-200 bg-white px-2.5 py-0.5 font-medium text-indigo-800 shadow-[0_1px_2px_rgba(15,23,42,0.04)]"
            >
              {sp.university}（{sp.academic_term}）
              <button
                type="button"
                onClick={() => onRemoveSessionProject(sp.project_id)}
                className="rounded-full p-0.5 text-indigo-400 hover:bg-indigo-100 hover:text-indigo-800"
                title="从本次会话移除"
              >
                <X className="h-3 w-3" />
              </button>
            </span>
          ))}
        </div>
      )}
    </div>
  );
}
