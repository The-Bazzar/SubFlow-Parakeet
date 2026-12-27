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
  const harnessAccounts = useWorkbenchStore((s) => s.harnessAccounts);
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
        ? "本地语音识别（ASR）已就绪：负责将视频人声转为带时间轴的逐词文本，点击查看详情"
        : "语音识别（ASR）未就绪：点击前往「设置 → 环境与更新」一键安装 Parakeet",
    },
    {
      key: "mfa",
      label: mfaProbing ? "MFA 探测中" : mfaOk ? `MFA ${health?.mfa?.version || "就绪"}` : "MFA 未就绪",
      ok: mfaOk,
      warn: !mfaOk && Boolean(health?.mfa?.enabled),
      title: mfaOk
        ? "MFA 英文声学对轴已就绪：让英文字幕起止时间更贴合口型与音节，点击查看详情"
        : "MFA 声学对轴（可选）：用于英文逐词精准卡轴，点击查看状态或安装",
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
        ? "NVIDIA 显卡硬件加速（NVENC）已就绪：语音识别与字幕压制均支持 GPU 加速"
        : gpuOk
          ? "GPU 加速已就绪，点击查看硬件状态"
          : "当前为 CPU 模式（纯 CPU 也可流畅使用 Parakeet 轻量模式），点击查看硬件状态",
    },
  ];

  return (
    <footer className="flex h-7 shrink-0 items-center justify-between border-t border-line bg-chrome px-3 text-[11.5px] text-ink-muted select-none">
      {/* Left: Hardware & Engine Telemetry Dots */}
      <div className="flex items-center gap-3 overflow-hidden">
        {chips.map((c) => (
          <button
            key={c.key}
            type="button"
            title={c.title}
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
