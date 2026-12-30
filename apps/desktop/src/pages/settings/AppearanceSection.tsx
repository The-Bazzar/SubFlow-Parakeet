import * as React from "react";
import { Check, Copy, Download, FolderOpen, Layers, Minus, Plus, RotateCcw, Sparkles } from "lucide-react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { FontPicker } from "@/components/ui/font-picker";
import { Switch } from "@/components/ui/switch";
import { getPlatform } from "@/lib/platform";
import { ACCENT_PRESETS, MATERIAL_PRESETS, normalizeSurfaceMaterial } from "@/lib/theme";
import { cn } from "@/lib/utils";
import { useWorkbenchStore } from "@/stores/useWorkbenchStore";

export function AppearanceSection() {
  const api = useWorkbenchStore((s) => s.api);
  const settings = useWorkbenchStore((s) => s.settings);
  const appVersion = useWorkbenchStore((s) => s.appVersion);
  const localFonts = useWorkbenchStore((s) => s.localFonts);
  const fontsLoading = useWorkbenchStore((s) => s.fontsLoading);
  const updateSettings = useWorkbenchStore((s) => s.updateSettings);
  const refreshFonts = useWorkbenchStore((s) => s.refreshFonts);
  const zoomIn = useWorkbenchStore((s) => s.zoomIn);
  const zoomOut = useWorkbenchStore((s) => s.zoomOut);
  const resetZoom = useWorkbenchStore((s) => s.resetZoom);

  const [appInfo, setAppInfo] = React.useState<Record<string, any> | null>(null);

  React.useEffect(() => {
    if (!api) return;
    void api.getAppInfo().then(setAppInfo).catch(() => {});
  }, [api]);

  const themeMode = settings?.theme || "auto";
  const materialMode = normalizeSurfaceMaterial(settings?.surface_material);
  const accent = settings?.accent_preset || "google_blue";
  const zoomPct = Math.round((settings?.ui_zoom ?? 1.0) * 100);

  const handleExportDiagnostics = async () => {
    if (!api) return;
    try {
      const res = await api.exportDiagnostics();
      toast.success(`脱敏诊断包已导出：${res.path}`);
      void getPlatform().openInExplorer(res.path);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    }
  };

  const handleResetUi = async () => {
    if (!api) return;
    const fresh = await api.resetUi();
    await updateSettings(fresh, true);
    toast.success("已重置外观、材质、字体与 100% 缩放");
  };

  const displayVersion = String(appInfo?.version || appVersion || "6.0.0").split("-")[0];

  return (
    <div className="flex flex-col gap-6 pb-10">
      {/* Theme Mode Cards */}
      <section className="flex flex-col gap-2">
        <h3 className="px-1 text-[12.5px] font-semibold tracking-[0.01em] text-ink-muted">主题模式</h3>
        <div className="grid grid-cols-3 gap-3.5">
          {[
            { key: "auto" as const, title: "跟随系统", desc: "自动同步 Windows 深浅色", split: true, dark: false },
            { key: "light" as const, title: "浅色外观", desc: "云瓷通透光学玻璃", split: false, dark: false },
            { key: "dark" as const, title: "深色外观", desc: "深空曜石暗房玻璃", split: false, dark: true },
          ].map((item) => {
            const active = themeMode === item.key;
            return (
              <button
                key={item.key}
                type="button"
                onClick={() => void updateSettings({ theme: item.key }, true)}
                className={cn(
                  "sf-glass-card group flex flex-col gap-2.5 rounded-2xl p-3 text-left transition-all duration-160 cursor-pointer active:scale-[0.985]",
                  active
                    ? "ring-2 ring-accent shadow-[var(--shadow-card-hover)]"
                    : "hover:ring-1 hover:ring-line-strong"
                )}
              >
                <div
                  className={cn(
                    "relative h-22 w-full overflow-hidden rounded-xl border",
                    item.dark ? "bg-[#0a0e16] border-white/10" : "bg-[#eaf0f8] border-[#d6e0ee]"
                  )}
                >
                  {/* Ambient preview orb */}
                  <div
                    className="absolute -left-4 -top-4 size-16 rounded-full blur-md opacity-55"
                    style={{ backgroundColor: "var(--accent)" }}
                  />
                  {item.split ? (
                    <div className="absolute inset-y-0 right-0 w-1/2 bg-[#0a0e16]/95 border-l border-white/10" />
                  ) : null}
                  {/* Sidebar glass preview */}
                  <div
                    className={cn(
                      "absolute left-2 top-2.5 bottom-2.5 w-6.5 rounded-lg border backdrop-blur-sm",
                      item.dark
                        ? "bg-white/10 border-white/12"
                        : "bg-white/75 border-white/90"
                    )}
                  />
                  {/* Floating glass header pill */}
                  <div
                    className="absolute left-10.5 right-3 top-2.5 h-3.5 rounded-full opacity-90 shadow-xs"
                    style={{ backgroundColor: "var(--accent)" }}
                  />
                  <div
                    className={cn(
                      "absolute left-10.5 right-7 top-8.5 h-3 rounded-md border",
                      item.dark
                        ? "bg-white/10 border-white/10"
                        : "bg-white/80 border-white/90"
                    )}
                  />
                  <div
                    className={cn(
                      "absolute left-10.5 right-14 top-13.5 h-2.5 rounded-md",
                      item.dark ? "bg-white/8" : "bg-slate-400/25"
                    )}
                  />
                  {active ? (
                    <span className="absolute right-1.5 bottom-1.5 flex size-5 items-center justify-center rounded-full bg-accent text-accent-fg shadow-sm">
                      <Check className="size-3" />
                    </span>
                  ) : null}
                </div>
                <div>
                  <div className={cn("text-[13px] font-semibold", active ? "text-accent-ink" : "text-ink")}>
                    {item.title}
                  </div>
                  <div className="text-[11px] text-ink-muted">{item.desc}</div>
                </div>
              </button>
            );
          })}
        </div>
      </section>

      {/* Surface Material Intensity (Liquid Glass / Frosted / Solid) */}
      <section className="flex flex-col gap-2">
        <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 px-1">
          <div className="flex items-center gap-2 shrink-0">
            <h3 className="text-[12.5px] font-semibold tracking-[0.01em] text-ink-muted whitespace-nowrap">玻璃材质与光学层次</h3>
            <Badge tone="accent" className="shrink-0">v5</Badge>
          </div>
          <span className="text-[11.5px] text-ink-subtle whitespace-nowrap">实时生效 · 正文编辑区保持锐利</span>
        </div>
        <div className="grid grid-cols-1 @[500px]:grid-cols-3 gap-3">
          {MATERIAL_PRESETS.map((mat) => {
            const active = materialMode === mat.key;
            return (
              <button
                key={mat.key}
                type="button"
                data-material-option={mat.key}
                onClick={() => void updateSettings({ surface_material: mat.key }, true)}
                className={cn(
                  "sf-glass-card flex min-w-0 flex-col gap-2 rounded-2xl p-3.5 text-left transition-all duration-160 cursor-pointer active:scale-[0.985]",
                  active
                    ? "ring-2 ring-accent shadow-[var(--shadow-card-hover)]"
                    : "hover:ring-1 hover:ring-line-strong"
                )}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="inline-flex items-center gap-1.5 text-[13.5px] font-semibold text-ink whitespace-nowrap">
                    <Layers className={cn("size-3.5 shrink-0", active ? "text-accent" : "text-ink-subtle")} />
                    <span>{mat.label}</span>
                  </span>
                  {active ? (
                    <span className="flex size-4.5 shrink-0 items-center justify-center rounded-full bg-accent text-accent-fg">
                      <Check className="size-2.5" />
                    </span>
                  ) : null}
                </div>
                <p className="text-[11.5px] text-ink-muted leading-relaxed">{mat.desc}</p>
              </button>
            );
          })}
        </div>
      </section>

      {/* Accent Palette */}
      <section className="flex flex-col gap-2">
        <h3 className="px-1 text-[12.5px] font-semibold tracking-[0.01em] text-ink-muted">主题强调色</h3>
        <Card className="p-3.5">
          <div className="flex flex-wrap gap-2">
            {ACCENT_PRESETS.map((preset) => {
              const active = accent === preset.key;
              const swatchHex =
                preset.key === "system" && settings?.windows_accent ? settings.windows_accent : preset.hex;
              return (
                <button
                  key={preset.key}
                  type="button"
                  onClick={() => void updateSettings({ accent_preset: preset.key }, true)}
                  className={cn(
                    "inline-flex h-8.5 items-center gap-1.5 rounded-full border px-3 text-[12.5px] whitespace-nowrap transition-all duration-140 active:scale-[0.97] cursor-pointer",
                    active
                      ? "border-accent bg-accent-soft text-accent-ink font-semibold shadow-[inset_0_1px_0_var(--glass-rim-soft)]"
                      : "border-line-strong bg-canvas/60 text-ink hover:bg-subtle"
                  )}
                >
                  <span
                    className="flex size-4 items-center justify-center rounded-full shadow-[inset_0_1px_1px_rgba(255,255,255,0.45),0_1px_3px_rgba(0,0,0,0.2)]"
                    style={{ backgroundColor: swatchHex }}
                  >
                    {active ? <Check className="size-2.5 text-white" /> : null}
                  </span>
                  <span>{preset.label}</span>
                </button>
              );
            })}
          </div>
        </Card>
      </section>

      {/* Dual-Source Typography System */}
      <section className="flex flex-col gap-2">
        <div className="flex items-center justify-between px-1">
          <h3 className="text-[12.5px] font-semibold tracking-[0.01em] text-ink-muted">排版与字体</h3>
          <Badge tone="neutral">本机 {localFonts.length} 款字体</Badge>
        </div>
        <Card className="divide-y divide-line overflow-hidden">
          <div className="flex flex-col @[560px]:flex-row @[560px]:items-center justify-between gap-3 px-4 py-3.5">
            <div className="min-w-0 flex-1">
              <div className="text-[13.5px] font-medium text-ink">界面字体</div>
            </div>
            <FontPicker
              kind="ui"
              value={settings?.ui_font || "auto"}
              localFonts={localFonts}
              loading={fontsLoading}
              onChange={(v) => void updateSettings({ ui_font: v }, true)}
              onRefreshLocal={() => void refreshFonts(true)}
              className="w-full @[560px]:w-72 shrink-0"
            />
          </div>

          <div className="flex flex-col @[560px]:flex-row @[560px]:items-center justify-between gap-3 px-4 py-3.5">
            <div className="min-w-0 flex-1">
              <div className="text-[13.5px] font-medium text-ink">等宽字体</div>
              <div className="text-xs text-ink-muted">用于时间码、日志与配置文件</div>
            </div>
            <FontPicker
              kind="mono"
              value={settings?.mono_font || "auto"}
              localFonts={localFonts}
              loading={fontsLoading}
              onChange={(v) => void updateSettings({ mono_font: v }, true)}
              onRefreshLocal={() => void refreshFonts(true)}
              className="w-full @[560px]:w-72 shrink-0"
            />
          </div>

          {/* Real-time Typography Live Preview Strip */}
          <div className="bg-canvas/55 px-4 py-3.5 flex flex-col gap-1.5">
            <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-ink-subtle">
              <Sparkles className="size-3 text-accent" />
              <span>实时预览</span>
            </div>
            <div className="text-[15px] font-semibold text-ink">
              双语字幕精校预览：《现代纪录片多语种排版引擎 2026》
            </div>
            <div className="flex flex-wrap items-center justify-between gap-2 text-[13px] text-ink-muted">
              <span>支持 Parakeet TDT 词级时间戳、MFA 声学对轴与 AI 术语一致性校对。</span>
              <span className="font-mono text-xs tabular-nums rounded-full bg-surface border border-line px-2.5 py-0.5 text-accent-ink">
                01:24.850 → 01:28.120 · ASR_ENGINE=parakeet
              </span>
            </div>
          </div>
        </Card>
      </section>

      {/* Native Optical UI Zoom */}
      <section className="flex flex-col gap-2">
        <h3 className="px-1 text-[12.5px] font-semibold tracking-[0.01em] text-ink-muted">界面缩放</h3>
        <Card className="flex flex-col @[660px]:flex-row @[660px]:items-center justify-between gap-3 px-4 py-3.5">
          <div className="min-w-0 flex-1">
            <div className="text-[13.5px] font-medium text-ink">全局缩放比例</div>
            <div className="text-xs text-ink-muted">快捷键 Ctrl + = / - / 0</div>
          </div>
          <div className="flex flex-wrap items-center gap-1.5 shrink-0">
            {[0.8, 0.9, 1.0, 1.1, 1.25, 1.5].map((z) => {
              const pct = Math.round(z * 100);
              const active = zoomPct === pct;
              return (
                <button
                  key={pct}
                  type="button"
                  onClick={() => void updateSettings({ ui_zoom: z }, true)}
                  className={cn(
                    "h-7 rounded-full border px-2.5 font-mono text-[11.5px] tabular-nums transition-colors cursor-pointer",
                    active
                      ? "border-accent bg-accent-soft text-accent-ink font-semibold"
                      : "border-line bg-canvas/70 text-ink-muted hover:bg-subtle hover:text-ink"
                  )}
                >
                  {pct}%
                </button>
              );
            })}
            <span className="mx-0.5 h-4 w-px bg-line-strong" />
            <Button
              variant="outline"
              size="iconSm"
              aria-label="缩小界面"
              title="缩小界面 (Ctrl+-)"
              disabled={zoomPct <= 80}
              onClick={() => void zoomOut()}
            >
              <Minus className="size-3" />
            </Button>
            <Button
              variant="outline"
              size="iconSm"
              aria-label="放大界面"
              title="放大界面 (Ctrl+=)"
              disabled={zoomPct >= 150}
              onClick={() => void zoomIn()}
            >
              <Plus className="size-3" />
            </Button>
            {zoomPct !== 100 ? (
              <Button variant="ghost" size="xs" onClick={() => void resetZoom()}>
                复位
              </Button>
            ) : null}
          </div>
        </Card>
      </section>

      {/* Desktop Behavior */}
      <section className="flex flex-col gap-2">
        <h3 className="px-1 text-[12.5px] font-semibold tracking-[0.01em] text-ink-muted">桌面行为</h3>
        <Card className="divide-y divide-line">
          <div className="flex items-center justify-between px-4 py-3">
            <div>
              <div className="text-[13.5px] font-medium text-ink">关闭窗口时最小化到系统托盘</div>
              <div className="text-xs text-ink-muted">后台继续运行队列任务</div>
            </div>
            <Switch
              checked={Boolean(settings?.minimize_to_tray)}
              onCheckedChange={(c) => void updateSettings({ minimize_to_tray: c }, true)}
            />
          </div>
          <div className="flex items-center justify-between px-4 py-3">
            <div className="text-[13.5px] font-medium text-ink">实时运行日志自动滚屏</div>
            <Switch
              checked={Boolean(settings?.auto_scroll_logs ?? true)}
              onCheckedChange={(c) => void updateSettings({ auto_scroll_logs: c }, true)}
            />
          </div>
        </Card>
      </section>

      {/* Maintenance & About */}
      <section className="flex flex-col gap-2">
        <h3 className="px-1 text-[12.5px] font-semibold tracking-[0.01em] text-ink-muted">维护与关于</h3>
        <Card className="p-4 flex flex-col gap-3">
          <div className="flex items-center justify-between gap-3">
            <div>
              <div className="text-[14px] font-semibold text-ink">烤肉工作台 · SubFlow Parakeet v6</div>
              <div className="text-xs text-ink-muted font-mono">
                {(() => {
                  const runtime = getPlatform().runtime;
                  const shellLabel = runtime === "tauri" ? "Tauri 2 (WebView2)" : "Web";
                  const commit =
                    appInfo?.git_commit && appInfo.git_commit !== "unknown"
                      ? ` (${appInfo.git_commit}${appInfo.git_dirty ? "*" : ""})`
                      : "";
                  const pyVer = appInfo?.python_version ? ` · Python ${appInfo.python_version}` : "";
                  return `v${displayVersion}${commit} · ${shellLabel} · React 19 · FastAPI${pyVer}`;
                })()}
              </div>
            </div>
            <Button
              variant="ghost"
              size="xs"
              onClick={async () => {
                const runtime = getPlatform().runtime;
                const shellLabel = runtime === "tauri" ? "Tauri 2 (WebView2)" : "Web";
                const commit =
                  appInfo?.git_commit && appInfo.git_commit !== "unknown" ? ` (${appInfo.git_commit})` : "";
                const pyVer = appInfo?.python_version ? ` · Python ${appInfo.python_version}` : "";
                await navigator.clipboard.writeText(
                  `SubFlow Parakeet v${displayVersion}${commit} · ${shellLabel} · React 19 · FastAPI${pyVer}`
                );
                toast.success("已复制版本信息");
              }}
            >
              <Copy className="size-3.5" />
              复制版本
            </Button>
          </div>

          <div className="flex flex-wrap gap-2 pt-1">
            <Button variant="tonal" size="sm" onClick={() => void handleExportDiagnostics()}>
              <Download className="size-3.5" />
              导出脱敏诊断包
            </Button>
            <Button
              variant="outline"
              size="sm"
              onClick={() => settings?.project_dir && void getPlatform().openInExplorer(settings.project_dir)}
            >
              <FolderOpen className="size-3.5" />
              打开项目配置目录
            </Button>
            <Button variant="outline" size="sm" onClick={() => void handleResetUi()}>
              <RotateCcw className="size-3.5" />
              重置外观与缩放
            </Button>
          </div>
        </Card>
      </section>
    </div>
  );
}
