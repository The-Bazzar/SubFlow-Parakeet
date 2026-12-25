import { Check, Sparkles } from "lucide-react";
import { cn } from "@/lib/utils";
import { PRESET_VISUAL_META } from "../assPresetsMeta";

interface PresetItem {
  id: string;
  name: string;
  desc: string;
}

interface Props {
  presets: PresetItem[];
  activePresetId: string;
  onSelectPreset: (presetId: string) => void;
}

export function AssPresetFilmstrip({ presets, activePresetId, onSelectPreset }: Props) {
  if (!presets || presets.length === 0) return null;

  return (
    <section className="flex flex-col gap-2.5 rounded-2xl bg-surface p-4 shadow-[var(--shadow-card)]">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-1.5 text-[13px] font-semibold text-ink">
          <Sparkles className="size-3.5 text-accent" />
          <span>成片预设</span>
        </div>
      </div>

      <div className="grid grid-cols-2 @[540px]:grid-cols-3 @[820px]:grid-cols-5 gap-2.5">
        {presets.map((p) => {
          const vis = PRESET_VISUAL_META[p.id];
          const isSelected = activePresetId === p.id;
          return (
            <button
              key={p.id}
              type="button"
              onClick={() => onSelectPreset(p.id)}
              className={cn(
                "group relative flex flex-col overflow-hidden rounded-xl border text-left transition-all duration-150 cursor-pointer active:scale-[0.985]",
                isSelected
                  ? "border-accent ring-2 ring-accent/25 bg-accent-soft/25 shadow-xs"
                  : "border-line bg-canvas/50 hover:border-line-strong hover:bg-subtle/50"
              )}
            >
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
                        : "var(--font-sans-stack)",
                      textShadow: vis
                        ? `0 0 ${vis.outlinePx * 1.4}px ${vis.outlineColor}, 0 1px 2px rgba(0,0,0,0.95), -1px -1px 0 ${vis.outlineColor}, 1px -1px 0 ${vis.outlineColor}, -1px 1px 0 ${vis.outlineColor}, 1px 1px 0 ${vis.outlineColor}`
                        : "0 1px 2px rgba(0,0,0,0.9)",
                    }}
                  >
                    双语成片字幕
                  </span>
                  <span
                    className="text-[9px] opacity-90 whitespace-nowrap"
                    style={{
                      color: vis?.enColor || "#d4d4d8",
                      textShadow: "0 1px 2px rgba(0,0,0,0.95)",
                    }}
                  >
                    Bilingual Subtitle
                  </span>
                </div>
              </div>

              <div className="flex flex-col gap-0.5 px-2.5 py-2">
                <span title={p.name} className={cn("truncate text-[12px] font-semibold", isSelected ? "text-accent-ink" : "text-ink")}>
                  {p.name}
                </span>
                <span title={vis?.shortDesc || p.desc} className="truncate text-[11px] text-ink-muted">{vis?.shortDesc || p.desc}</span>
              </div>
            </button>
          );
        })}
      </div>
    </section>
  );
}
