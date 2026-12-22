import { HelpCircle, Minus, Plus } from "lucide-react";
import { getPlatform } from "@/lib/platform";
import { cn } from "@/lib/utils";
import { useWorkbenchStore } from "@/stores/useWorkbenchStore";

function dotTone(ok?: boolean, warn?: boolean): string {
  if (ok) return "bg-ok";
  if (warn) return "bg-warn";
  return "bg-ink-subtle/60";
}

export function TelemetryBar() {
  const health = useWorkbenchStore((s) => s.health);
  const healthLoading = useWorkbenchStore((s) => s.healthLoading);
  const jobs = useWorkbenchStore((s) => s.jobs);
  const jobProgress = useWorkbenchStore((s) => s.jobProgress);
  const settings = useWorkbenchStore((s) => s.settings);
  const openSettingsSection = useWorkbenchStore((s) => s.openSettingsSection);
  const setTab = useWorkbenchStore((s) => s.setTab);
  const setShortcutsOpen = useWorkbenchStore((s) => s.setShortcutsOpen);
  const zoomIn = useWorkbenchStore((s) => s.zoomIn);
  const zoomOut = useWorkbenchStore((s) => s.zoomOut);
  const resetZoom = useWorkbenchStore((s) => s.resetZoom);

  const runningJob = jobs.find((j) => j.status === "running" || j.status === "stopping");
  const runningProg = runningJob ? jobProgress[runningJob.id] : undefined;

  const pkProbing = Boolean(health?.parakeet?.probing) || (healthLoading && !health?.parakeet);
  const pkOk = Boolean(health?.parakeet?.ok);
  const mfaProbing = Boolean(health?.mfa?.probing) || (healthLoading && !health?.mfa);
  const mfaOk = Boolean(health?.mfa?.ready);
  const harnessProbing = Boolean(health?.harness?.probing) || (healthLoading && !health?.harness);
  const harnessIsApi = health?.harness?.backend === "api";
  const harnessOk = Boolean(harnessIsApi || health?.harness?.active_cli?.ok);
  const gpuOk = Boolean(health?.gpu?.hevc_nvenc || health?.gpu?.ok);

  const zoomPct = Math.round((settings?.ui_zoom ?? 1.0) * 100);

  const chips = [
    {
      key: "parakeet",
      label: pkProbing ? "ASR 探测中" : pkOk ? "Parakeet 就绪" : "ASR 未就绪",
      ok: pkOk,
      warn: !pkOk,
    },
    {
      key: "mfa",
      label: mfaProbing ? "MFA 探测中" : mfaOk ? `MFA ${health?.mfa?.version || "就绪"}` : "MFA 未就绪",
      ok: mfaOk,
      warn: !mfaOk && Boolean(health?.mfa?.enabled),
    },
    {
      key: "harness",
      label: harnessIsApi
        ? "LLM API 直连"
        : harnessProbing
          ? "Harness 探测中"
          : harnessOk
            ? `${String(health?.harness?.provider || "Harness").toUpperCase()} 就绪`
            : "Harness 未就绪",
      ok: harnessOk,
      warn: !harnessOk,
    },
    {
      key: "gpu",
      label: health?.gpu?.hevc_nvenc ? "NVENC" : gpuOk ? "GPU 就绪" : "CPU 模式",
      ok: gpuOk,
      warn: false,
    },
  ];

  return (
    <footer className="flex h-6.5 shrink-0 items-center justify-between border-t border-line bg-surface px-3 text-[11.5px] text-ink-muted select-none">
      {/* Left: Hardware & Engine Telemetry Dots */}
      <div className="flex items-center gap-3 overflow-hidden">
        {chips.map((c) => (
          <button
            key={c.key}
            type="button"
            onClick={() => openSettingsSection("env")}
            className="inline-flex items-center gap-1.5 hover:text-accent-ink transition-colors cursor-pointer whitespace-nowrap"
          >
            <span className={cn("size-1.5 rounded-full", dotTone(c.ok, c.warn))} />
            <span>{c.label}</span>
          </button>
        ))}
      </div>

      {/* Right: Active Job + Workspace + Shortcuts + Inline Zoom */}
      <div className="flex items-center gap-2.5">
        <button
          type="button"
          onClick={() => setTab("deck")}
          className={cn(
            "inline-flex items-center gap-1.5 rounded px-1.5 py-0.5 transition-colors cursor-pointer max-w-[220px] truncate",
            runningJob ? "bg-accent-soft text-accent-ink font-medium" : "hover:bg-subtle hover:text-ink"
          )}
        >
          {runningJob ? (
            <>
              <span className="size-1.5 rounded-full bg-accent animate-pulse shrink-0" />
              <span className="truncate">
                {runningProg?.current_label || runningJob.command}{" "}
                {runningProg?.overall_percent ? `${runningProg.overall_percent}%` : ""}
              </span>
            </>
          ) : (
            <span>空闲就绪</span>
          )}
        </button>

        <span className="hidden lg:inline-block h-3 w-px bg-line-strong" />

        <button
          type="button"
          onClick={() => settings?.workspace_dir && void getPlatform().openInExplorer(settings.workspace_dir)}
          title={settings?.workspace_dir}
          className="hidden lg:inline-block max-w-[180px] truncate hover:text-accent-ink transition-colors cursor-pointer"
        >
          工作区：{settings?.workspace_dir || "-"}
        </button>

        <span className="h-3 w-px bg-line-strong" />

        <button
          type="button"
          onClick={() => setShortcutsOpen(true)}
          title="快捷键一览 (Ctrl+/)"
          className="inline-flex size-5 items-center justify-center rounded hover:bg-subtle hover:text-ink cursor-pointer"
        >
          <HelpCircle className="size-3.5" />
        </button>

        <div
          className={cn(
            "inline-flex items-center rounded-md border px-0.5 py-0 font-mono text-[11px] tabular-nums",
            zoomPct !== 100
              ? "border-accent/35 bg-accent-soft text-accent-ink"
              : "border-transparent hover:border-line hover:bg-subtle"
          )}
        >
          <button
            type="button"
            onClick={() => void zoomOut()}
            disabled={zoomPct <= 75}
            title="缩小 (Ctrl+-)"
            className="inline-flex size-4.5 items-center justify-center rounded hover:bg-hover disabled:opacity-35 cursor-pointer"
          >
            <Minus className="size-2.5" />
          </button>
          <button
            type="button"
            onClick={() => (zoomPct !== 100 ? void resetZoom() : openSettingsSection("appearance"))}
            title={zoomPct !== 100 ? "点击恢复 100% (Ctrl+0)" : "打开缩放与外观设置"}
            className="px-1.5 leading-none cursor-pointer"
          >
            {zoomPct}%
          </button>
          <button
            type="button"
            onClick={() => void zoomIn()}
            disabled={zoomPct >= 150}
            title="放大 (Ctrl+=)"
            className="inline-flex size-4.5 items-center justify-center rounded hover:bg-hover disabled:opacity-35 cursor-pointer"
          >
            <Plus className="size-2.5" />
          </button>
        </div>
      </div>
    </footer>
  );
}
