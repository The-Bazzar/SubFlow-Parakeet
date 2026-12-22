import * as React from "react";
import {
  Bold,
  Check,
  Italic,
  Pencil,
  RotateCcw,
  Save,
  Scan,
  Sparkles,
  Square,
} from "lucide-react";
import { toast } from "sonner";
import { FloatingSaveBar } from "@/components/settings/FloatingSaveBar";
import { Button } from "@/components/ui/button";
import { FontPicker } from "@/components/ui/font-picker";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectGroup, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Slider } from "@/components/ui/slider";
import { registerSettingsSaver } from "@/lib/settingsSaveBus";
import type { AssStyleState } from "@/lib/types";
import { cn } from "@/lib/utils";
import { useWorkbenchStore } from "@/stores/useWorkbenchStore";
import { detectMatchingPresetId, PRESET_VISUAL_META } from "./assPresetsMeta";

type BackdropMode = "cinema" | "light" | "split" | "checker";

function MetricSlider({
  label,
  valueText,
  value,
  min,
  max,
  step = 1,
  onChange,
}: {
  label: string;
  valueText: string;
  value: number;
  min: number;
  max: number;
  step?: number;
  onChange: (next: number) => void;
}) {
  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex items-center justify-between gap-2">
        <span className="text-[11.5px] font-medium text-ink-muted">{label}</span>
        <span className="rounded bg-subtle px-1.5 py-0.5 font-mono text-[10.5px] font-medium tabular-nums text-ink">
          {valueText}
        </span>
      </div>
      <Slider value={value} min={min} max={max} step={step} ariaLabel={label} onValueChange={onChange} />
    </div>
  );
}

function ColorSwatchControl({
  label,
  value,
  onChange,
}: {
  label: string;
  value: string;
  onChange: (hex: string) => void;
}) {
  const cleanHex = (value || "#ffffff").toUpperCase();
  return (
    <label
      className={cn(
        "group relative flex items-center gap-2 rounded-xl border border-line bg-canvas/65 px-2.5 py-2",
        "transition-all duration-120 hover:border-line-strong hover:bg-subtle/60 cursor-pointer select-none"
      )}
    >
      <input
        type="color"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="sr-only"
      />
      <span
        className="size-5 shrink-0 rounded-full ring-1 ring-inset ring-black/20 dark:ring-white/25 shadow-xs transition-transform duration-120 group-hover:scale-105"
        style={{ backgroundColor: value }}
      />
      <span className="min-w-0 flex-1 flex flex-col leading-tight">
        <span className="text-[11px] font-medium text-ink">{label}</span>
        <span className="truncate font-mono text-[10px] tabular-nums text-ink-subtle">{cleanHex}</span>
      </span>
    </label>
  );
}

function drawBackdrop(ctx: CanvasRenderingContext2D, w: number, h: number, mode: BackdropMode) {
  const drawCinema = (x0: number, width: number) => {
    ctx.save();
    ctx.beginPath();
    ctx.rect(x0, 0, width, h);
    ctx.clip();

    const base = ctx.createLinearGradient(0, 0, w, h);
    base.addColorStop(0, "#0b111d");
    base.addColorStop(0.48, "#162235");
    base.addColorStop(1, "#090d14");
    ctx.fillStyle = base;
    ctx.fillRect(0, 0, w, h);

    // Soft atmospheric cinema key-light glow
    const glow1 = ctx.createRadialGradient(w * 0.28, h * 0.32, 8, w * 0.28, h * 0.32, w * 0.45);
    glow1.addColorStop(0, "rgba(56, 114, 198, 0.22)");
    glow1.addColorStop(1, "rgba(56, 114, 198, 0)");
    ctx.fillStyle = glow1;
    ctx.fillRect(0, 0, w, h);

    const glow2 = ctx.createRadialGradient(w * 0.78, h * 0.24, 6, w * 0.78, h * 0.24, w * 0.35);
    glow2.addColorStop(0, "rgba(245, 178, 92, 0.12)");
    glow2.addColorStop(1, "rgba(245, 178, 92, 0)");
    ctx.fillStyle = glow2;
    ctx.fillRect(0, 0, w, h);

    // Subtle bottom cinema vignette for depth
    const vig = ctx.createLinearGradient(0, h * 0.55, 0, h);
    vig.addColorStop(0, "rgba(0, 0, 0, 0)");
    vig.addColorStop(1, "rgba(0, 0, 0, 0.42)");
    ctx.fillStyle = vig;
    ctx.fillRect(0, h * 0.55, w, h * 0.45);
    ctx.restore();
  };

  const drawLight = (x0: number, width: number) => {
    ctx.save();
    ctx.beginPath();
    ctx.rect(x0, 0, width, h);
    ctx.clip();
    const sky = ctx.createLinearGradient(0, 0, 0, h);
    sky.addColorStop(0, "#cfdbe8");
    sky.addColorStop(0.55, "#edf2f7");
    sky.addColorStop(1, "#dbe3ec");
    ctx.fillStyle = sky;
    ctx.fillRect(0, 0, w, h);

    // Subtle bright daylight highlight to stress-test outline legibility
    const sun = ctx.createRadialGradient(w * 0.7, h * 0.25, 10, w * 0.7, h * 0.25, w * 0.48);
    sun.addColorStop(0, "rgba(255, 255, 255, 0.75)");
    sun.addColorStop(1, "rgba(255, 255, 255, 0)");
    ctx.fillStyle = sun;
    ctx.fillRect(0, 0, w, h);
    ctx.restore();
  };

  if (mode === "cinema") {
    drawCinema(0, w);
  } else if (mode === "light") {
    drawLight(0, w);
  } else if (mode === "split") {
    const mid = Math.round(w / 2);
    drawCinema(0, mid);
    drawLight(mid, w - mid);
    ctx.save();
    ctx.strokeStyle = "rgba(255,255,255,0.45)";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(mid + 0.5, 0);
    ctx.lineTo(mid + 0.5, h);
    ctx.stroke();

    ctx.font = '600 10px "Inter Variable", system-ui, sans-serif';
    ctx.textBaseline = "top";
    ctx.textAlign = "left";
    ctx.fillStyle = "rgba(255,255,255,0.62)";
    ctx.fillText("暗场 DARK", Math.round(w * 0.05) + 14, Math.round(h * 0.05) + 6);
    ctx.textAlign = "right";
    ctx.fillStyle = "rgba(15,23,42,0.58)";
    ctx.fillText("亮场 BRIGHT", Math.round(w * 0.95) - 14, Math.round(h * 0.05) + 6);
    ctx.restore();
  } else {
    const cell = 14;
    for (let y = 0; y < h; y += cell) {
      for (let x = 0; x < w; x += cell) {
        ctx.fillStyle = ((x / cell + y / cell) & 1) === 0 ? "#242936" : "#1a1f29";
        ctx.fillRect(x, y, cell, cell);
      }
    }
  }
}

export function AssStudioSection() {
  const api = useWorkbenchStore((s) => s.api);
  const localFonts = useWorkbenchStore((s) => s.localFonts);
  const fontsLoading = useWorkbenchStore((s) => s.fontsLoading);
  const refreshFonts = useWorkbenchStore((s) => s.refreshFonts);
  const setSettingsDirty = useWorkbenchStore((s) => s.setSettingsDirty);

  const [state, setState] = React.useState<AssStyleState | null>(null);
  const [draft, setDraft] = React.useState<Partial<AssStyleState>>({});
  const [activePresetId, setActivePresetId] = React.useState<string>("");
  const [bgMode, setBgMode] = React.useState<BackdropMode>("cinema");
  const [showSafeGuides, setShowSafeGuides] = React.useState(false);
  const [customFontMode, setCustomFontMode] = React.useState(false);
  const [sampleZh, setSampleZh] = React.useState("在太平洋海面下四千米深处，阳光彻底消失无踪。");
  const [sampleEn, setSampleEn] = React.useState("Four thousand meters beneath the ocean, sunlight vanishes.");
  const [saving, setSaving] = React.useState(false);
  const [canvasWidth, setCanvasWidth] = React.useState(640);
  const canvasRef = React.useRef<HTMLCanvasElement | null>(null);
  const canvasHostRef = React.useRef<HTMLDivElement | null>(null);

  React.useEffect(() => {
    const host = canvasHostRef.current;
    if (!host || typeof ResizeObserver === "undefined") return;
    const sync = () => {
      const w = Math.max(280, Math.round(host.clientWidth));
      setCanvasWidth((prev) => (prev === w ? prev : w));
    };
    sync();
    const ro = new ResizeObserver(sync);
    ro.observe(host);
    return () => ro.disconnect();
  }, []);

  const load = React.useCallback(
    async (target = "__bilingual__") => {
      if (!api) return;
      try {
        const res = await api.getAssStyle(target);
        setState(res);
        setDraft({});
        setActivePresetId(detectMatchingPresetId(res));
      } catch (err) {
        toast.error(err instanceof Error ? err.message : String(err));
      }
    },
    [api]
  );

  React.useEffect(() => {
    void load("__bilingual__");
  }, [load]);

  const cur = React.useMemo(() => (state ? { ...state, ...draft } : null), [state, draft]);
  const effectivePresetId = activePresetId || detectMatchingPresetId(cur);

  // Real-time 16:9 HTML5 Canvas ASS bilingual preview renderer
  React.useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas || !cur) return;
    const dpr = window.devicePixelRatio || 1;
    const w = canvasWidth;
    const h = Math.round((w * 9) / 16);
    canvas.width = Math.round(w * dpr);
    canvas.height = Math.round(h * dpr);
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    ctx.save();
    ctx.scale(dpr, dpr);

    drawBackdrop(ctx, w, h, bgMode);

    // Optional 90% broadcast title-safe zone overlay
    if (showSafeGuides) {
      const gx = w * 0.05;
      const gy = h * 0.05;
      const gw = w * 0.9;
      const gh = h * 0.9;
      const isBright = bgMode === "light";
      ctx.save();
      ctx.strokeStyle = isBright ? "rgba(15, 23, 42, 0.25)" : "rgba(255, 255, 255, 0.24)";
      ctx.setLineDash([4, 4]);
      ctx.lineWidth = 1;
      ctx.strokeRect(gx + 0.5, gy + 0.5, gw - 1, gh - 1);
      ctx.setLineDash([]);
      ctx.strokeStyle = isBright ? "rgba(26, 115, 232, 0.7)" : "rgba(91, 157, 255, 0.75)";
      ctx.lineWidth = 1.5;
      const arm = 12;
      const corners = [
        [gx, gy, 1, 1],
        [gx + gw, gy, -1, 1],
        [gx, gy + gh, 1, -1],
        [gx + gw, gy + gh, -1, -1],
      ];
      for (const [cx, cy, dx, dy] of corners) {
        ctx.beginPath();
        ctx.moveTo(cx + dx * arm, cy);
        ctx.lineTo(cx, cy);
        ctx.lineTo(cx, cy + dy * arm);
        ctx.stroke();
      }
      ctx.restore();
    }

    const scale = h / 1080;
    const hasBox = cur.borderStyle === 3 || cur.borderStyle === 4;
    const maxLineW = w * 0.9;

    const wrapLines = (text: string): string[] => {
      if (!text.trim()) return [];
      if (ctx.measureText(text).width <= maxLineW) return [text];
      const hasSpaces = /\s/.test(text);
      const tokens = hasSpaces ? text.split(/(\s+)/).filter(Boolean) : Array.from(text);
      const lines: string[] = [];
      let curLine = "";
      for (const tok of tokens) {
        const cand = curLine ? `${curLine}${tok}` : tok.trimStart();
        if (curLine && ctx.measureText(cand).width > maxLineW) {
          lines.push(curLine.trimEnd());
          curLine = tok.trimStart();
        } else {
          curLine = cand;
        }
      }
      if (curLine.trim()) lines.push(curLine.trim());
      return lines.slice(0, 3);
    };

    const drawSubtitleBlock = (
      text: string,
      sizePx: number,
      fillHex: string,
      bottomY: number
    ): number => {
      const fontPx = Math.max(10, sizePx * scale);
      const lineHeight = fontPx * 1.18;
      const weight = cur.bold ? "700" : "400";
      const italic = cur.italic ? "italic " : "";
      ctx.font = `${italic}${weight} ${fontPx}px "${cur.fontname}", "Noto Sans SC", sans-serif`;
      ctx.textAlign = "center";
      ctx.textBaseline = "bottom";

      const lines = wrapLines(text);
      if (lines.length === 0) return bottomY;
      const x = w / 2;

      for (let idx = lines.length - 1; idx >= 0; idx--) {
        const lineText = lines[idx];
        const y = bottomY - (lines.length - 1 - idx) * lineHeight;

        if (hasBox) {
          const metrics = ctx.measureText(lineText);
          const padX = Math.max(8, 16 * scale);
          const padY = Math.max(4, 7 * scale);
          ctx.save();
          ctx.fillStyle = cur.backHex || "#18181c";
          const alphaVal = cur.backAlpha > 0 ? cur.backAlpha : 175;
          ctx.globalAlpha = Math.max(0.2, Math.min(0.95, alphaVal / 255));
          ctx.beginPath();
          ctx.roundRect(
            x - metrics.width / 2 - padX,
            y - fontPx - padY * 0.65,
            metrics.width + padX * 2,
            fontPx + padY * 1.3,
            Math.max(4, 8 * scale)
          );
          ctx.fill();
          ctx.restore();
        }

        if (cur.shadow > 0) {
          ctx.shadowColor = "rgba(0,0,0,0.72)";
          ctx.shadowOffsetX = cur.shadow * scale * 1.2;
          ctx.shadowOffsetY = cur.shadow * scale * 1.2;
          ctx.shadowBlur = cur.shadow * scale * 1.4;
        } else {
          ctx.shadowColor = "transparent";
        }

        if (cur.outline > 0 && cur.borderStyle !== 3) {
          ctx.lineJoin = "round";
          ctx.lineWidth = Math.max(1, cur.outline * scale * 2);
          ctx.strokeStyle = cur.outlineHex;
          ctx.strokeText(lineText, x, y);
        }

        ctx.fillStyle = fillHex;
        ctx.fillText(lineText, x, y);
        ctx.shadowColor = "transparent";
      }

      return bottomY - (lines.length - 1) * lineHeight;
    };

    const enBottomY = h - cur.marginV * scale;
    let zhBottomY = h - (cur.marginV + cur.lineGap) * scale;
    if (cur.bilingual) {
      const enTopBaseline = drawSubtitleBlock(sampleEn, cur.enSize, cur.enPrimaryHex, enBottomY);
      const minZhBottom = enTopBaseline - Math.max(cur.enSize * scale * 1.15, cur.lineGap * scale);
      zhBottomY = Math.min(zhBottomY, minZhBottom);
    }
    drawSubtitleBlock(sampleZh, cur.zhSize, cur.primaryHex, cur.bilingual ? zhBottomY : enBottomY);

    ctx.restore();
  }, [cur, bgMode, showSafeGuides, sampleZh, sampleEn, canvasWidth]);

  const hasDraft = Object.keys(draft).length > 0;

  React.useEffect(() => {
    setSettingsDirty(hasDraft);
    return () => setSettingsDirty(false);
  }, [hasDraft, setSettingsDirty]);

  const handleSave = React.useCallback(async (): Promise<boolean> => {
    if (!api || !cur) return false;
    if (Object.keys(draft).length === 0) return true;
    setSaving(true);
    try {
      const updated = await api.saveAssStyle(cur.target, draft);
      setState(updated);
      setDraft({});
      setActivePresetId(detectMatchingPresetId(updated));
      setSettingsDirty(false);
      toast.success("字幕样式已保存到 template.ass");
      return true;
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
      return false;
    } finally {
      setSaving(false);
    }
  }, [api, cur, draft, setSettingsDirty]);

  React.useEffect(() => registerSettingsSaver(handleSave), [handleSave]);

  const handlePreset = async (presetId: string) => {
    if (!api) return;
    try {
      const updated = await api.applyAssPreset(presetId);
      setState(updated);
      setDraft({});
      setActivePresetId(presetId);
      setSettingsDirty(false);
      toast.success("已应用预设并写入 template.ass");
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    }
  };

  const handleReset = async () => {
    if (!api) return;
    try {
      const updated = await api.resetAssStyle();
      setState(updated);
      setDraft({});
      setActivePresetId(detectMatchingPresetId(updated));
      setSettingsDirty(false);
      toast.success("已恢复默认 template.ass");
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    }
  };

  if (!cur) {
    return <div className="py-12 text-center text-xs text-ink-subtle">正在加载 template.ass 样式工作室...</div>;
  }

  const patch = (p: Partial<AssStyleState>) => {
    setActivePresetId("");
    setDraft((prev) => ({ ...prev, ...p }));
  };
  const hasOpaqueBox = cur.borderStyle === 3 || cur.borderStyle === 4;
  const backOpacityPct = Math.round(((cur.backAlpha > 0 ? cur.backAlpha : 175) / 255) * 100);

  return (
    <div className="flex flex-col gap-4 pb-8">
      {/* Top Studio Row: Broadcast 16:9 Stage (Left) + Precision Inspector (Right) */}
      <div className="grid grid-cols-1 lg:grid-cols-[1.36fr_1fr] items-stretch gap-4">
        {/* Left: Broadcast 16:9 Monitor Stage */}
        <section className="flex flex-col overflow-hidden rounded-2xl bg-surface shadow-[var(--shadow-card)]">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-3.5 py-2.5">
            <div className="flex items-center gap-2">
              <span className="text-[13px] font-semibold text-ink">成片实时监视器</span>
              <span className="rounded bg-subtle px-1.5 py-0.5 font-mono text-[10px] font-medium tabular-nums text-ink-subtle">
                1920×1080
              </span>
            </div>

            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={() => setShowSafeGuides((v) => !v)}
                title="显示 90% 广播标题安全区参考框"
                className={cn(
                  "inline-flex h-6.5 items-center gap-1 rounded-md border px-2 text-[11px] font-medium transition-colors cursor-pointer",
                  showSafeGuides
                    ? "border-accent/40 bg-accent-soft text-accent-ink"
                    : "border-transparent bg-subtle/80 text-ink-muted hover:text-ink"
                )}
              >
                <Scan className="size-3" />
                安全区
              </button>

              <div className="flex items-center gap-0.5 rounded-lg bg-subtle p-0.5">
                {(
                  [
                    { key: "cinema", label: "暗场" },
                    { key: "light", label: "亮场" },
                    { key: "split", label: "分屏" },
                    { key: "checker", label: "网格" },
                  ] as const
                ).map((m) => (
                  <button
                    key={m.key}
                    type="button"
                    onClick={() => setBgMode(m.key)}
                    className={cn(
                      "rounded-md px-2 py-0.5 text-[11px] transition-colors cursor-pointer",
                      bgMode === m.key
                        ? "bg-surface text-ink font-semibold shadow-xs"
                        : "text-ink-muted hover:text-ink"
                    )}
                  >
                    {m.label}
                  </button>
                ))}
              </div>
            </div>
          </div>

          {/* Studio Monitor Stage (clean neutral bezel — zero heavy black letterboxing) */}
          <div className="flex flex-1 flex-col justify-center bg-canvas/55 dark:bg-[#0c1018] p-3">
            <div
              ref={canvasHostRef}
              className="w-full overflow-hidden rounded-xl ring-1 ring-black/15 dark:ring-white/12 shadow-[0_8px_28px_-6px_rgba(15,23,42,0.32)]"
            >
              <canvas ref={canvasRef} className="block aspect-video w-full" />
            </div>
          </div>

          {/* Subtle Inline Bilingual Sample Tester Bar */}
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 border-t border-line bg-canvas/45 px-3 py-2">
            <div className="flex items-center gap-1.5 rounded-lg border border-line bg-surface/95 px-2 py-1 focus-within:border-accent/60 focus-within:ring-2 focus-within:ring-accent/15 transition-all">
              <span className="rounded bg-subtle px-1 py-0.5 font-mono text-[9.5px] font-semibold text-ink-subtle">
                中
              </span>
              <input
                type="text"
                value={sampleZh}
                onChange={(e) => setSampleZh(e.target.value)}
                placeholder="输入预览中文字幕..."
                className="min-w-0 flex-1 bg-transparent text-[11.5px] text-ink placeholder:text-ink-subtle outline-none"
              />
            </div>
            <div className="flex items-center gap-1.5 rounded-lg border border-line bg-surface/95 px-2 py-1 focus-within:border-accent/60 focus-within:ring-2 focus-within:ring-accent/15 transition-all">
              <span className="rounded bg-subtle px-1 py-0.5 font-mono text-[9.5px] font-semibold text-ink-subtle">
                EN
              </span>
              <input
                type="text"
                value={sampleEn}
                onChange={(e) => setSampleEn(e.target.value)}
                placeholder="Preview English subtitle..."
                className="min-w-0 flex-1 bg-transparent text-[11.5px] text-ink placeholder:text-ink-subtle outline-none"
              />
            </div>
          </div>
        </section>

        {/* Right: Precision Style Inspector */}
        <section className="flex min-w-0 flex-col overflow-hidden rounded-2xl bg-surface shadow-[var(--shadow-card)]">
          {/* Inspector Header */}
          <div className="flex items-center gap-2 border-b border-line px-3.5 py-2.5">
            <Select value={cur.target} onValueChange={(v) => void load(v)}>
              <SelectTrigger className="h-8 min-w-0 flex-1 text-[12px]">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectGroup>
                  {cur.targets.map((t) => (
                    <SelectItem key={t.key} value={t.key}>
                      {t.label}
                    </SelectItem>
                  ))}
                </SelectGroup>
              </SelectContent>
            </Select>

            <div className="flex items-center gap-1 shrink-0">
              <Button
                variant="ghost"
                size="icon"
                className="size-8"
                onClick={() => void handleReset()}
                title="恢复默认 template.ass"
                aria-label="恢复默认样式"
              >
                <RotateCcw className="size-3.5" />
              </Button>
              <Button variant="primary" size="xs" disabled={saving || !hasDraft} onClick={() => void handleSave()}>
                <Save className="size-3.5" />
                {hasDraft ? "保存" : "已同步"}
              </Button>
            </div>
          </div>

          <div className="flex flex-1 flex-col justify-between gap-3.5 p-3.5">
            {/* Group 1: Typography & Style Flags */}
            <div className="flex flex-col gap-2">
              <div className="flex items-center justify-between">
                <span className="text-[11px] font-semibold uppercase tracking-wider text-ink-subtle">
                  字体与字形 · 本机 {localFonts.length} 款
                </span>
                <button
                  type="button"
                  onClick={() => setCustomFontMode((v) => !v)}
                  className={cn(
                    "inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[11px] transition-colors cursor-pointer",
                    customFontMode
                      ? "bg-accent-soft text-accent-ink font-medium"
                      : "text-ink-subtle hover:text-ink"
                  )}
                >
                  <Pencil className="size-2.5" />
                  {customFontMode ? "返回字体列表" : "手动输入名称"}
                </button>
              </div>

              {customFontMode ? (
                <Input
                  value={cur.fontname}
                  onChange={(e) => patch({ fontname: e.target.value })}
                  placeholder="输入系统字体 Fontname（如 Noto Serif CJK SC）"
                />
              ) : (
                <FontPicker
                  kind="system"
                  value={cur.fontname}
                  localFonts={localFonts}
                  loading={fontsLoading}
                  onChange={(v) => patch({ fontname: v })}
                  onRefreshLocal={() => void refreshFonts(true)}
                />
              )}

              {/* Compact Segmented Style Flags Bar */}
              <div className="grid grid-cols-3 gap-1.5 pt-0.5">
                <button
                  type="button"
                  onClick={() => patch({ bold: !cur.bold })}
                  aria-pressed={cur.bold}
                  className={cn(
                    "inline-flex h-8 items-center justify-center gap-1.5 rounded-lg border text-[12px] font-medium transition-all cursor-pointer",
                    cur.bold
                      ? "border-accent/50 bg-accent-soft text-accent-ink shadow-2xs"
                      : "border-line bg-canvas/60 text-ink-muted hover:bg-subtle hover:text-ink"
                  )}
                >
                  <Bold className="size-3.5" />
                  粗体
                </button>
                <button
                  type="button"
                  onClick={() => patch({ italic: !cur.italic })}
                  aria-pressed={cur.italic}
                  className={cn(
                    "inline-flex h-8 items-center justify-center gap-1.5 rounded-lg border text-[12px] font-medium transition-all cursor-pointer",
                    cur.italic
                      ? "border-accent/50 bg-accent-soft text-accent-ink shadow-2xs"
                      : "border-line bg-canvas/60 text-ink-muted hover:bg-subtle hover:text-ink"
                  )}
                >
                  <Italic className="size-3.5" />
                  斜体
                </button>
                <button
                  type="button"
                  onClick={() =>
                    patch(
                      hasOpaqueBox
                        ? { borderStyle: 1 }
                        : {
                            borderStyle: 4,
                            ...(cur.backAlpha <= 0 ? { backHex: "#18181c", backAlpha: 175 } : {}),
                          }
                    )
                  }
                  aria-pressed={hasOpaqueBox}
                  className={cn(
                    "inline-flex h-8 items-center justify-center gap-1.5 rounded-lg border text-[12px] font-medium transition-all cursor-pointer",
                    hasOpaqueBox
                      ? "border-accent/50 bg-accent-soft text-accent-ink shadow-2xs"
                      : "border-line bg-canvas/60 text-ink-muted hover:bg-subtle hover:text-ink"
                  )}
                >
                  <Square className="size-3.5" />
                  磨砂底框
                </button>
              </div>
            </div>

            {/* Group 2: Precision Sliders */}
            <div className="flex flex-col gap-2.5 border-t border-line pt-3">
              <span className="text-[11px] font-semibold uppercase tracking-wider text-ink-subtle">
                尺寸、描边与间距
              </span>
              <div className="grid grid-cols-2 gap-x-4 gap-y-3">
                <MetricSlider
                  label="主字号 (中文)"
                  valueText={`${cur.zhSize} px`}
                  value={cur.zhSize}
                  min={24}
                  max={96}
                  onChange={(v) => patch({ zhSize: v })}
                />
                {cur.bilingual ? (
                  <MetricSlider
                    label="副字号 (英文)"
                    valueText={`${cur.enSize} px`}
                    value={cur.enSize}
                    min={16}
                    max={72}
                    onChange={(v) => patch({ enSize: v })}
                  />
                ) : null}
                <MetricSlider
                  label="描边宽度"
                  valueText={cur.outline.toFixed(1)}
                  value={cur.outline}
                  min={0}
                  max={6}
                  step={0.2}
                  onChange={(v) => patch({ outline: Number(v.toFixed(1)) })}
                />
                <MetricSlider
                  label="阴影深度"
                  valueText={cur.shadow.toFixed(1)}
                  value={cur.shadow}
                  min={0}
                  max={5}
                  step={0.2}
                  onChange={(v) => patch({ shadow: Number(v.toFixed(1)) })}
                />
                <MetricSlider
                  label="底部边距"
                  valueText={`${cur.marginV} px`}
                  value={cur.marginV}
                  min={0}
                  max={160}
                  onChange={(v) => patch({ marginV: v })}
                />
                {cur.bilingual ? (
                  <MetricSlider
                    label="中英行距"
                    valueText={`${cur.lineGap} px`}
                    value={cur.lineGap}
                    min={16}
                    max={120}
                    onChange={(v) => patch({ lineGap: v })}
                  />
                ) : null}
              </div>
            </div>

            {/* Group 3: Color Palette + Optional Frosted Box Controls */}
            <div className="flex flex-col gap-2.5 border-t border-line pt-3">
              <span className="text-[11px] font-semibold uppercase tracking-wider text-ink-subtle">
                色彩方案
              </span>
              <div className={cn("grid gap-2", cur.bilingual ? "grid-cols-3" : "grid-cols-2")}>
                <ColorSwatchControl
                  label="主文字"
                  value={cur.primaryHex}
                  onChange={(hex) => patch({ primaryHex: hex })}
                />
                {cur.bilingual ? (
                  <ColorSwatchControl
                    label="英文字"
                    value={cur.enPrimaryHex}
                    onChange={(hex) => patch({ enPrimaryHex: hex })}
                  />
                ) : null}
                <ColorSwatchControl
                  label="描边色"
                  value={cur.outlineHex}
                  onChange={(hex) => patch({ outlineHex: hex })}
                />
              </div>

              {hasOpaqueBox ? (
                <div className="grid grid-cols-[1fr_1.35fr] items-center gap-3 rounded-xl border border-line bg-canvas/55 px-2.5 py-2">
                  <ColorSwatchControl
                    label="底框色"
                    value={cur.backHex || "#18181c"}
                    onChange={(hex) => patch({ backHex: hex })}
                  />
                  <MetricSlider
                    label="底框不透明度"
                    valueText={`${backOpacityPct}%`}
                    value={backOpacityPct}
                    min={20}
                    max={95}
                    onChange={(pct) => patch({ backAlpha: Math.round((pct / 100) * 255) })}
                  />
                </div>
              ) : null}
            </div>
          </div>
        </section>
      </div>

      {/* Bottom Full-Width Row: 5-Card Visual Preset Filmstrip */}
      {cur.presets && cur.presets.length > 0 ? (
        <section className="flex flex-col gap-2.5 rounded-2xl bg-surface p-4 shadow-[var(--shadow-card)]">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-1.5 text-[13px] font-semibold text-ink">
              <Sparkles className="size-3.5 text-accent" />
              <span>一键成片风格预设</span>
            </div>
            <span className="text-[11.5px] text-ink-subtle">点击预设卡片即刻写入 template.ass</span>
          </div>

          <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-2.5">
            {cur.presets.map((p) => {
              const vis = PRESET_VISUAL_META[p.id];
              const isSelected = effectivePresetId === p.id;
              return (
                <button
                  key={p.id}
                  type="button"
                  onClick={() => void handlePreset(p.id)}
                  className={cn(
                    "group relative flex flex-col overflow-hidden rounded-xl border text-left transition-all duration-150 cursor-pointer active:scale-[0.985]",
                    isSelected
                      ? "border-accent ring-2 ring-accent/25 bg-accent-soft/25 shadow-xs"
                      : "border-line bg-canvas/50 hover:border-line-strong hover:bg-subtle/50"
                  )}
                >
                  {/* Live Miniature Cinema Swatch */}
                  <div
                    className="relative flex h-[60px] w-full flex-col items-center justify-end px-2 pb-2 overflow-hidden"
                    style={{
                      background:
                        "radial-gradient(circle at 28% 25%, rgba(59,130,246,0.22), transparent 60%), linear-gradient(155deg, #0d1422 0%, #1a263a 52%, #0a0e16 100%)",
                    }}
                  >
                    {isSelected ? (
                      <span className="absolute right-1.5 top-1.5 flex size-4 items-center justify-center rounded-full bg-accent text-accent-fg shadow-xs">
                        <Check className="size-2.5 stroke-[3]" />
                      </span>
                    ) : null}

                    <div
                      className={cn(
                        "flex flex-col items-center leading-tight transition-transform duration-150 group-hover:scale-[1.03]",
                        vis?.frostedBox ? "rounded px-2 py-0.5 bg-[#18181c]/80 backdrop-blur-[2px]" : ""
                      )}
                    >
                      <span
                        className="text-[12px] tracking-tight whitespace-nowrap"
                        style={{
                          color: vis?.zhColor || "#ffffff",
                          fontWeight: vis?.bold ? 700 : 400,
                          fontFamily: vis?.serif
                            ? '"Noto Serif CJK SC", "Source Han Serif SC", Georgia, serif'
                            : 'var(--font-sans-stack)',
                          textShadow: vis
                            ? `0 0 ${vis.outlinePx * 1.4}px ${vis.outlineColor}, 0 1px 2px rgba(0,0,0,0.95), -1px -1px 0 ${vis.outlineColor}, 1px -1px 0 ${vis.outlineColor}, -1px 1px 0 ${vis.outlineColor}, 1px 1px 0 ${vis.outlineColor}`
                            : "0 1px 2px rgba(0,0,0,0.9)",
                        }}
                      >
                        双语成片字幕
                      </span>
                      <span
                        className="text-[8.5px] opacity-90 whitespace-nowrap"
                        style={{
                          color: vis?.enColor || "#d4d4d8",
                          textShadow: "0 1px 2px rgba(0,0,0,0.95)",
                        }}
                      >
                        Bilingual Subtitle
                      </span>
                    </div>
                  </div>

                  {/* Preset Label */}
                  <div className="flex flex-col gap-0.5 px-2.5 py-2">
                    <span
                      className={cn(
                        "truncate text-[12px] font-semibold",
                        isSelected ? "text-accent-ink" : "text-ink"
                      )}
                    >
                      {p.name}
                    </span>
                    <span className="truncate text-[10.5px] text-ink-muted">
                      {vis?.shortDesc || p.desc}
                    </span>
                  </div>
                </button>
              );
            })}
          </div>
        </section>
      ) : null}

      <FloatingSaveBar
        visible={hasDraft}
        saving={saving}
        message="字幕样式 (template.ass) 有未保存修改"
        onDiscard={() => {
          setDraft({});
          setActivePresetId(detectMatchingPresetId(state));
        }}
        onSave={() => void handleSave()}
      />
    </div>
  );
}
