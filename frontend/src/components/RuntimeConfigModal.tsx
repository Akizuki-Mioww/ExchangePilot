import { useEffect, useState } from "react";
import { KeyRound, ShieldAlert, X } from "lucide-react";
import type { RuntimeAIConfig } from "../types";

interface RuntimeConfigModalProps {
  open: boolean;
  config: RuntimeAIConfig;
  onClose: () => void;
  onSave: (cfg: RuntimeAIConfig) => void;
}

export function RuntimeConfigModal({
  open,
  config,
  onClose,
  onSave,
}: RuntimeConfigModalProps) {
  const [apiKey, setApiKey] = useState(config.apiKey);
  const [baseUrl, setBaseUrl] = useState(config.baseUrl);
  const [model, setModel] = useState(config.model);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div
      className="no-print ui-backdrop fixed inset-0 z-50 flex items-center justify-center bg-slate-900/45 p-4 backdrop-blur-[2px]"
      role="dialog"
      aria-modal="true"
      onClick={onClose}
    >
      <div
        className="ui-modal-panel w-full max-w-md overflow-hidden rounded-2xl border border-slate-200/80 bg-white"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b border-slate-200 px-5 py-3.5">
          <div className="flex items-center gap-2 font-semibold text-slate-900">
            <KeyRound className="h-4 w-4 text-sysu-600" />
            运行时大模型 API 配置（可选）
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="space-y-3.5 px-5 py-4 text-sm">
          <div className="flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 p-2.5 text-xs text-amber-900">
            <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
            <p className="leading-relaxed">
              API Key 仅保存在当前浏览器页面内存中，随请求头透传给本地后端，绝不写入
              localStorage、源码、日志或构建产物。留空即自动使用无 Key 样例降级模式。
            </p>
          </div>

          <div>
            <label className="mb-1 block text-xs font-medium text-slate-700">
              API Key（DeepSeek / OpenAI 兼容格式）
            </label>
            <input
              type="password"
              value={apiKey}
              onChange={(e) => setApiKey(e.target.value)}
              placeholder="sk-...（留空则读取后端本地 .env 或使用无 Key 模式）"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-sysu-600 focus:outline-none focus:ring-1 focus:ring-sysu-600"
            />
          </div>

          <div>
            <label className="mb-1 block text-xs font-medium text-slate-700">
              API Base URL（可选）
            </label>
            <input
              type="text"
              value={baseUrl}
              onChange={(e) => setBaseUrl(e.target.value)}
              placeholder="https://api.deepseek.com"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-sysu-600 focus:outline-none focus:ring-1 focus:ring-sysu-600"
            />
          </div>

          <div>
            <label className="mb-1 block text-xs font-medium text-slate-700">
              模型名称（可选）
            </label>
            <input
              type="text"
              value={model}
              onChange={(e) => setModel(e.target.value)}
              placeholder="deepseek-flash"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-sysu-600 focus:outline-none focus:ring-1 focus:ring-sysu-600"
            />
          </div>
        </div>

        <div className="flex items-center justify-end gap-2 border-t border-slate-200 px-5 py-3">
          <button
            type="button"
            onClick={() => {
              setApiKey("");
              setBaseUrl("");
              setModel("");
              onSave({ apiKey: "", baseUrl: "", model: "" });
              onClose();
            }}
            className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
          >
            清空配置
          </button>
          <button
            type="button"
            onClick={() => {
              onSave({ apiKey, baseUrl, model });
              onClose();
            }}
            className="rounded-lg bg-sysu-600 px-4 py-1.5 text-xs font-medium text-white hover:bg-sysu-700"
          >
            仅内存生效
          </button>
        </div>
      </div>
    </div>
  );
}
