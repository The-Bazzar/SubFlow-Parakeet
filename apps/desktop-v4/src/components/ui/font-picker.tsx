import * as React from "react";
import * as PopoverPrimitive from "@radix-ui/react-popover";
import { Check, ChevronDown, RefreshCw, Search, Sparkles } from "lucide-react";
import {
  BUNDLED_MONO_PRESETS,
  BUNDLED_UI_PRESETS,
  ensureAllBundledFontPreviews,
  quoteCssFontFamily,
  type FontPreset,
} from "@/lib/fonts";
import type { LocalFontEntry } from "@/lib/types";
import { cn } from "@/lib/utils";
import { Badge } from "./badge";

interface FontPickerProps {
  kind: "ui" | "mono" | "system";
  value: string;
  localFonts: LocalFontEntry[];
  loading?: boolean;
  onChange: (value: string) => void;
  onRefreshLocal?: () => void;
  className?: string;
}

export function FontPicker({
  kind,
  value,
  localFonts,
  loading,
  onChange,
  onRefreshLocal,
  className,
}: FontPickerProps) {
  const [open, setOpen] = React.useState(false);
  const [query, setQuery] = React.useState("");

  React.useEffect(() => {
    if (open && kind !== "system") {
      ensureAllBundledFontPreviews();
    }
  }, [open, kind]);

  const presets: FontPreset[] =
    kind === "system" ? [] : kind === "mono" ? BUNDLED_MONO_PRESETS : BUNDLED_UI_PRESETS;
  const q = query.trim().toLowerCase();

  const filteredPresets = React.useMemo(
    () =>
      presets.filter(
        (p) => !q || p.label.toLowerCase().includes(q) || p.badge.toLowerCase().includes(q)
      ),
    [presets, q]
  );

  const localFiltered = React.useMemo(() => {
    return localFonts.filter((f) => {
      if (kind === "mono" && !f.is_mono) return false;
      if (!q) return true;
      return (
        f.family.toLowerCase().includes(q) ||
        f.label.toLowerCase().includes(q) ||
        f.badge.toLowerCase().includes(q)
      );
    });
  }, [localFonts, kind, q]);

  const recommendedLocal = React.useMemo(
    () => localFiltered.filter((f) => f.recommended),
    [localFiltered]
  );
  const otherLocal = React.useMemo(
    () => localFiltered.filter((f) => !f.recommended),
    [localFiltered]
  );

  const currentLabel = React.useMemo(() => {
    const foundPreset = presets.find((p) => p.id === value);
    if (foundPreset) return foundPreset.label;
    const foundLocal = localFonts.find((f) => f.family === value);
    if (foundLocal) return foundLocal.label;
    return value || presets[0]?.label || "选择本机字体";
  }, [presets, localFonts, value]);

  const selectAndClose = (next: string) => {
    onChange(next);
    setOpen(false);
  };

  return (
    <PopoverPrimitive.Root open={open} onOpenChange={setOpen}>
      <PopoverPrimitive.Trigger asChild>
        <button
          type="button"
          className={cn(
            "inline-flex h-8.5 w-full items-center justify-between gap-2 rounded-[10px] border border-line-strong bg-surface/85 px-3 text-[13px] text-ink shadow-[inset_0_1px_0_var(--glass-rim-soft)] outline-none transition-[background-color,border-color,box-shadow] duration-140 hover:bg-surface focus-visible:border-accent focus-visible:ring-2 focus-visible:ring-accent/22 cursor-pointer",
            className
          )}
        >
          <span className="truncate">{currentLabel}</span>
          <ChevronDown className="size-3.5 shrink-0 text-ink-subtle" />
        </button>
      </PopoverPrimitive.Trigger>

      <PopoverPrimitive.Portal>
        <PopoverPrimitive.Content
          align="end"
          sideOffset={6}
          className="sf-popover-content sf-glass-overlay z-50 w-[388px] rounded-2xl text-ink shadow-[var(--shadow-popover)] p-2.5 outline-none"
        >
          <div className="flex items-center gap-1.5 pb-2 border-b border-line">
            <div className="relative flex-1">
              <Search className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 size-3.5 text-ink-subtle" />
              <input
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder={
                  kind === "system"
                    ? "搜索本机已安装字体（如 思源 / LXGW / 微软雅黑）..."
                    : kind === "mono"
                      ? "搜索内置或本机等宽字体..."
                      : "搜索内置预设或本机已装字体..."
                }
                className="h-8 w-full rounded-lg bg-canvas/80 border border-line pl-8 pr-2.5 text-xs text-ink placeholder:text-ink-subtle outline-none focus:border-accent"
                autoFocus
              />
            </div>
            {onRefreshLocal ? (
              <button
                type="button"
                onClick={onRefreshLocal}
                title="重新扫描本机已安装字体"
                className="inline-flex size-8 items-center justify-center rounded-lg border border-line bg-surface text-ink-muted hover:text-ink hover:bg-subtle cursor-pointer"
              >
                <RefreshCw className={cn("size-3.5", loading ? "animate-spin" : "")} />
              </button>
            ) : null}
          </div>

          <div className="mt-1.5 max-h-80 overflow-y-auto space-y-2 pr-0.5">
            {filteredPresets.length > 0 ? (
              <div className="flex flex-col gap-0.5">
                <div className="flex items-center gap-1.5 px-2 py-1 text-[11px] font-semibold text-ink-subtle">
                  <Sparkles className="size-3 text-accent" />
                  <span>内置预设字体（离线内置 · 开箱即用）</span>
                </div>
                {filteredPresets.map((p) => {
                  const active = value === p.id;
                  return (
                    <button
                      key={p.id}
                      type="button"
                      onClick={() => selectAndClose(p.id)}
                      className={cn(
                        "flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-left transition-colors cursor-pointer",
                        active ? "bg-accent-soft text-accent-ink" : "hover:bg-subtle"
                      )}
                    >
                      <div className="min-w-0 flex-1 flex flex-col gap-0.5">
                        <div className="flex items-center gap-1.5">
                          <span
                            className="truncate text-[13px] font-medium"
                            style={{ fontFamily: p.cssStack }}
                          >
                            {p.label}
                          </span>
                        </div>
                        <span
                          className="truncate text-[11.5px] text-ink-muted"
                          style={{ fontFamily: p.cssStack }}
                        >
                          {p.samplePreview}
                        </span>
                      </div>
                      <div className="flex items-center gap-1.5 shrink-0">
                        <Badge tone="accent" className="text-[10px] px-1.5">
                          {p.badge}
                        </Badge>
                        {active ? <Check className="size-3.5 text-accent" /> : null}
                      </div>
                    </button>
                  );
                })}
              </div>
            ) : null}

            {recommendedLocal.length > 0 ? (
              <div className="flex flex-col gap-0.5">
                <div className="px-2 py-1 text-[11px] font-semibold text-ink-subtle">
                  本机已安装推荐（免费商用）· {recommendedLocal.length}
                </div>
                {recommendedLocal.map((f) => {
                  const active = value === f.family;
                  const famCss = quoteCssFontFamily(f.family);
                  return (
                    <button
                      key={f.family}
                      type="button"
                      onClick={() => selectAndClose(f.family)}
                      className={cn(
                        "flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-1.5 text-left transition-colors cursor-pointer",
                        active ? "bg-accent-soft text-accent-ink" : "hover:bg-subtle"
                      )}
                    >
                      <span className="truncate text-[13px]" style={{ fontFamily: famCss }}>
                        {f.label}
                      </span>
                      <div className="flex items-center gap-1.5 shrink-0">
                        {f.badge ? (
                          <Badge tone="ok" className="text-[10px] px-1.5">
                            {f.badge}
                          </Badge>
                        ) : null}
                        {active ? <Check className="size-3.5 text-accent" /> : null}
                      </div>
                    </button>
                  );
                })}
              </div>
            ) : null}

            {otherLocal.length > 0 ? (
              <div className="flex flex-col gap-0.5">
                <div className="px-2 py-1 text-[11px] font-semibold text-ink-subtle">
                  本机其他已安装字体 · {otherLocal.length}
                </div>
                {otherLocal.slice(0, 120).map((f) => {
                  const active = value === f.family;
                  const famCss = quoteCssFontFamily(f.family);
                  return (
                    <button
                      key={f.family}
                      type="button"
                      onClick={() => selectAndClose(f.family)}
                      className={cn(
                        "flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-1.5 text-left transition-colors cursor-pointer",
                        active ? "bg-accent-soft text-accent-ink" : "hover:bg-subtle"
                      )}
                    >
                      <span className="truncate text-[13px]" style={{ fontFamily: famCss }}>
                        {f.family}
                      </span>
                      {active ? <Check className="size-3.5 text-accent shrink-0" /> : null}
                    </button>
                  );
                })}
                {otherLocal.length > 120 ? (
                  <div className="px-2.5 py-1 text-[11px] text-ink-subtle">
                    还有 {otherLocal.length - 120} 个字体，请输入关键字搜索过滤
                  </div>
                ) : null}
              </div>
            ) : null}

            {filteredPresets.length === 0 && localFiltered.length === 0 ? (
              <div className="py-6 text-center text-xs text-ink-subtle">未找到匹配的字体</div>
            ) : null}
          </div>
        </PopoverPrimitive.Content>
      </PopoverPrimitive.Portal>
    </PopoverPrimitive.Root>
  );
}
