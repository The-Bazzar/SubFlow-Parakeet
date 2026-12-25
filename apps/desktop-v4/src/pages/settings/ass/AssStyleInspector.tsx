import * as React from "react";
import { Bold, Italic, Pencil, RotateCcw, Save, Square } from "lucide-react";
import { Button } from "@/components/ui/button";
import { FontPicker } from "@/components/ui/font-picker";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectGroup, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Slider } from "@/components/ui/slider";
import type { AssStyleState, LocalFontEntry } from "@/lib/types";
import { cn } from "@/lib/utils";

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
        <span className="rounded bg-subtle px-1.5 py-0.5 font-mono text-[11px] font-medium tabular-nums text-ink">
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
      <input type="color" value={value} onChange={(e) => onChange(e.target.value)} className="sr-only" />
      <span
        className="size-5 shrink-0 rounded-full ring-1 ring-inset ring-black/20 dark:ring-white/25 shadow-xs transition-transform duration-120 group-hover:scale-105"
        style={{ backgroundColor: value }}
      />
      <span className="min-w-0 flex-1 flex flex-col leading-tight">
        <span className="text-[11.5px] font-medium text-ink">{label}</span>
        <span className="truncate font-mono text-[10.5px] tabular-nums text-ink-subtle">{cleanHex}</span>
      </span>
    </label>
  );
}

interface Props {
  styleState: AssStyleState;
  localFonts: LocalFontEntry[];
  fontsLoading: boolean;
  hasDraft: boolean;
  saving: boolean;
  onTargetChange: (target: string) => void;
  onPatch: (patch: Partial<AssStyleState>) => void;
  onRefreshFonts: () => void;
  onReset: () => void;
  onSave: () => void;
}

export function AssStyleInspector({
  styleState: cur,
  localFonts,
  fontsLoading,
  hasDraft,
  saving,
  onTargetChange,
  onPatch: patch,
  onRefreshFonts,
  onReset,
  onSave,
}: Props) {
  const [customFontMode, setCustomFontMode] = React.useState(false);
  const hasOpaqueBox = cur.borderStyle === 3 || cur.borderStyle === 4;
  const backOpacityPct = Math.round(((cur.backAlpha > 0 ? cur.backAlpha : 175) / 255) * 100);

  return (
    <section className="flex min-w-0 flex-col overflow-hidden rounded-2xl bg-surface shadow-[var(--shadow-card)]">
      <div className="flex items-center gap-2 border-b border-line px-3.5 py-2.5">
        <Select value={cur.target} onValueChange={onTargetChange}>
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
            onClick={onReset}
            title="恢复默认 template.ass"
            aria-label="恢复默认样式"
          >
            <RotateCcw className="size-3.5" />
          </Button>
          <Button variant="primary" size="xs" disabled={saving || !hasDraft} onClick={onSave}>
            <Save className="size-3.5" />
            {hasDraft ? "保存" : "已同步"}
          </Button>
        </div>
      </div>

      <div className="flex flex-1 flex-col justify-between gap-3.5 p-3.5">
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
                customFontMode ? "bg-accent-soft text-accent-ink font-medium" : "text-ink-subtle hover:text-ink"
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
              onRefreshLocal={onRefreshFonts}
            />
          )}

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

        <div className="flex flex-col gap-2.5 border-t border-line pt-3">
          <span className="text-[11px] font-semibold uppercase tracking-wider text-ink-subtle">色彩方案</span>
          <div className={cn("grid gap-2", cur.bilingual ? "grid-cols-3" : "grid-cols-2")}>
            <ColorSwatchControl label="主文字" value={cur.primaryHex} onChange={(hex) => patch({ primaryHex: hex })} />
            {cur.bilingual ? (
              <ColorSwatchControl
                label="英文字"
                value={cur.enPrimaryHex}
                onChange={(hex) => patch({ enPrimaryHex: hex })}
              />
            ) : null}
            <ColorSwatchControl label="描边色" value={cur.outlineHex} onChange={(hex) => patch({ outlineHex: hex })} />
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
  );
}
