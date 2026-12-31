import * as React from "react";
import { FolderOpen, HelpCircle, Minus, Plus } from "lucide-react";
import { getPlatform } from "@/lib/platform";
import { cn } from "@/lib/utils";
import { useWorkbenchStore } from "@/stores/useWorkbenchStore";

function dotTone(ok?: boolean, warn?: boolean): string {
  if (ok) return "bg-ok shadow-[0_0_6px_rgba(34,197,94,0.45)]";
  if (warn) return "bg-warn shadow-[0_0_6px_rgba(251,191,36,0.45)]";
  return "bg-ink-subtle/55";
}

export const TelemetryBar = React.memo(function TelemetryBar() {
  const health = useWorkbenchStore((s) => s.health);
  const healthLoading = useWorkbenchStore((s) => s.healthLoading);
  const harnessAccounts = useWorkbenchStore((s) => s.harnessAccounts);
  const jobs = useWorkbenchStore((s) => s.jobs);
  const jobProgress = useWorkbenchStore((s) => s.jobProgress);
  const settings = useWorkbenchStore((s) => s.settings);
  const navigateSettingsSection = useWorkbenchStore((s) => s.navigateSettingsSection);
  const navigateTab = useWorkbenchStore((s) => s.navigateTab);
  const setShortcutsOpen = useWorkbenchStore((s) => s.setShortcutsOpen);
  const zoomIn = useWorkbenchStore((s) => s.zoomIn);
  const zoomOut = useWorkbenchStore((s) => s.zoomOut);
  const resetZoom = useWorkbenchStore((s) => s.resetZoom);

  const runningJob = jobs.find((j) => j.status === "running" || j.status === "stopping");
  const runningProg = runningJob ? jobProgress[runningJob.id] : undefined;
  const runningPct = Math.max(0, Math.min(100, Number(runningProg?.overall_percent || 0)));

  const pkProbing = Boolean(health?.parakeet?.probing) || (healthLoading && !health?.parakeet);
  const pkOk = Boolean(health?.parakeet?.ok);
  const mfaProbing = Boolean(health?.mfa?.probing) || (healthLoading && !health?.mfa);
  const mfaOk = Boolean(health?.mfa?.ready);
  const harnessProbing = Boolean(health?.harness?.probing) || (healthLoading && !health?.harness);
  const harnessIsApi = health?.harness?.backend === "api";
  const harnessProvider = String(health?.harness?.provider || "antigravity").toLowerCase();
  const harnessAcc = harnessAccounts[harnessProvider];
  const harnessCliOk = Boolean(health?.harness?.active_cli?.ok);
  const harnessAuthKnown = Boolean(harnessAcc && harnessAcc.installed);
  const harnessAuthed = harnessAuthKnown ? harnessAcc.authenticated : true;
  const harnessOk = Boolean(harnessIsApi || (harnessCliOk && harnessAuthed));
  const gpuOk = Boolean(health?.gpu?.hevc_nvenc || health?.gpu?.ok);

  const geminiGroup = harnessAcc?.usage?.groups?.[0];
  const fiveHourBucket = geminiGroup?.buckets?.find((b) => b.window === "5h");
  const weeklyBucket = geminiGroup?.buckets?.find((b) => b.window === "weekly");
  const harnessTitle = harnessIsApi
    ? "当前使用 LLM API 直连，点击打开引擎设置"
    : harnessAcc?.authenticated
      ? [
          `${harnessAcc.display_name}：${harnessAcc.account || harnessAcc.status_text || "已登录"}`,
          fiveHourBucket ? `5h 剩余 ${fiveHourBucket.remaining_percent}%` : "",
          weeklyBucket ? `周配额剩余 ${weeklyBucket.remaining_percent}%` : "",
          "点击管理账号或切换",
        ]
          .filter(Boolean)
          .join(" · ")
      : "点击配置或登录 AI Harness CLI 账号";

  const zoomPct = Math.round((settings?.ui_zoom ?? 1.0) * 100);

  const chips = [
    {
      key: "parakeet",
      label: pkProbing ? "ASR 探测中" : pkOk ? "Parakeet 就绪" : "ASR 未就绪",
      ok: pkOk,
      warn: !pkOk,
      title: pkOk
        ? "本地语音识别（ASR）已就绪：点击查看详情"
        : "语音识别（ASR）未就绪：点击前往「设置 → 环境与更新」一键安装",
    },
    {
      key: "mfa",
      label: mfaProbing ? "MFA 探测中" : mfaOk ? `MFA ${health?.mfa?.version || "就绪"}` : "MFA 未就绪",
      ok: mfaOk,
      warn: !mfaOk && Boolean(health?.mfa?.enabled) && health?.mfa?.mode !== "auto",
      title: mfaOk
        ? "MFA 英文声学对轴已就绪：点击查看详情"
        : "MFA 声学对轴（可选）：用于英文逐词精准卡轴",
    },
    {
      key: "harness",
      label: harnessIsApi
        ? "LLM API 直连"
        : harnessProbing
          ? "Harness 探测中"
          : !harnessCliOk
            ? "Harness 未就绪"
            : harnessAuthKnown && !harnessAuthed
              ? `${harnessProvider.toUpperCase()} 未登录`
              : harnessAcc?.account
                ? `${harnessProvider.toUpperCase()} · ${harnessAcc.account.split("@")[0]}`
                : `${harnessProvider.toUpperCase()} 就绪`,
      ok: harnessOk,
      warn: !harnessOk,
      title: harnessTitle,
    },
    {
      key: "gpu",
      label: health?.gpu?.hevc_nvenc ? "NVENC" : gpuOk ? "GPU 就绪" : "CPU 模式",
      ok: gpuOk,
      warn: false,
      title: health?.gpu?.hevc_nvenc
        ? "NVIDIA 显卡硬件加速（NVENC）已就绪"
        : gpuOk
          ? "GPU 加速已就绪，点击查看硬件状态"
          : "当前为 CPU 模式，点击查看硬件状态",
    },
  ];

  return (
    <footer className="sf-window-dim flex h-8 shrink-0 items-center justify-between px-2 text-[11.5px] text-ink-muted select-none">
      {/* Left: Hardware & Engine Status Capsules */}
      <div className="flex items-center gap-1.5 overflow-hidden">
        {chips.map((c) => (
          <button
            key={c.key}
            type="button"
            title={c.title}
            onClick={() => navigateSettingsSection("env")}
            className="inline-flex h-5.5 items-center gap-1.5 rounded-full px-2 hover:bg-subtle hover:text-ink transition-colors cursor-pointer whitespace-nowrap"
          >
            <span className={cn("size-1.5 rounded-full shrink-0", dotTone(c.ok, c.warn))} />
            <span>{c.label}</span>
          </button>
        ))}
      </div>

      {/* Right: Active Job Progress Pill + Explorer Shortcut + Shortcuts + Optical Zoom */}
      <div className="flex items-center gap-2">
        <button
          type="button"
          onClick={() => navigateTab("deck")}
          className={cn(
            "relative inline-flex h-5.5 items-center gap-1.5 overflow-hidden rounded-full px-2.5 transition-colors cursor-pointer max-w-[230px] truncate",
            runningJob
              ? "border border-accent/25 bg-accent-soft text-accent-ink font-medium"
              : "hover:bg-subtle hover:text-ink"
          )}
        >
          {runningJob && runningPct > 0 ? (
            <span
              aria-hidden="true"
              className="pointer-events-none absolute inset-y-0 left-0 bg-accent/15 transition-[width] duration-300"
              style={{ width: `${runningPct}%` }}
            />
          ) : null}
          {runningJob ? (
            <>
              <span className="relative z-10 size-1.5 rounded-full bg-accent animate-pulse shrink-0" />
              <span className="relative z-10 truncate tabular-nums">
                {runningProg?.current_label || runningJob.command}
                {runningPct > 0 ? ` · ${runningPct}%` : ""}
              </span>
            </>
          ) : (
            <span>空闲就绪</span>
          )}
        </button>

        {settings?.workspace_dir ? (
          <button
            type="button"
            onClick={() => void getPlatform().openInExplorer(settings.workspace_dir)}
            title={`在资源管理器打开工作区：${settings.workspace_dir}`}
            className="hidden lg:inline-flex size-5.5 items-center justify-center rounded-md hover:bg-subtle hover:text-ink transition-colors cursor-pointer"
          >
            <FolderOpen className="size-3.5" />
          </button>
        ) : null}

        <span className="h-3 w-px bg-line-strong/80" />

        <button
          type="button"
          onClick={() => setShortcutsOpen(true)}
          title="快捷键一览 (Ctrl+/)"
          className="inline-flex size-5.5 items-center justify-center rounded-md hover:bg-subtle hover:text-ink transition-colors cursor-pointer"
        >
          <HelpCircle className="size-3.5" />
        </button>

        <div
          className={cn(
            "inline-flex h-5.5 items-center rounded-full border px-0.5 font-mono text-[11px] tabular-nums transition-colors",
            zoomPct !== 100
              ? "border-accent/35 bg-accent-soft text-accent-ink"
              : "border-transparent hover:border-line hover:bg-subtle"
          )}
        >
          <button
            type="button"
            onClick={() => void zoomOut()}
            disabled={zoomPct <= 80}
            title="缩小 (Ctrl+-)"
            className="inline-flex size-4.5 items-center justify-center rounded-full hover:bg-hover disabled:opacity-35 cursor-pointer"
          >
            <Minus className="size-2.5" />
          </button>
          <button
            type="button"
            onClick={() => (zoomPct !== 100 ? void resetZoom() : navigateSettingsSection("appearance"))}
            title={zoomPct !== 100 ? "点击恢复 100% (Ctrl+0)" : "打开外观与缩放设置"}
            className="px-1.5 leading-none cursor-pointer"
          >
            {zoomPct}%
          </button>
          <button
            type="button"
            onClick={() => void zoomIn()}
            disabled={zoomPct >= 150}
            title="放大 (Ctrl+=)"
            className="inline-flex size-4.5 items-center justify-center rounded-full hover:bg-hover disabled:opacity-35 cursor-pointer"
          >
            <Plus className="size-2.5" />
          </button>
        </div>
      </div>
    </footer>
  );
});
