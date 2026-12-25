import * as React from "react";
import { Scan } from "lucide-react";
import type { AssStyleState } from "@/lib/types";
import { cn } from "@/lib/utils";

export type BackdropMode = "cinema" | "light" | "split" | "checker";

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

interface Props {
  styleState: AssStyleState;
}

export function AssPreviewStage({ styleState: cur }: Props) {
  const [bgMode, setBgMode] = React.useState<BackdropMode>("cinema");
  const [showSafeGuides, setShowSafeGuides] = React.useState(false);
  const [sampleZh, setSampleZh] = React.useState("在太平洋海面下四千米深处，阳光彻底消失无踪。");
  const [sampleEn, setSampleEn] = React.useState("Four thousand meters beneath the ocean, sunlight vanishes.");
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

  React.useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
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
      for (const [cx, cy, dx, dy] of [
        [gx, gy, 1, 1],
        [gx + gw, gy, -1, 1],
        [gx, gy + gh, 1, -1],
        [gx + gw, gy + gh, -1, -1],
      ]) {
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
      const tokens = /\s/.test(text) ? text.split(/(\s+)/).filter(Boolean) : Array.from(text);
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

    const drawSubtitleBlock = (text: string, sizePx: number, fillHex: string, bottomY: number): number => {
      const fontPx = Math.max(10, sizePx * scale);
      const lineHeight = fontPx * 1.18;
      const weight = cur.bold ? "700" : "400";
      const italic = cur.italic ? "italic " : "";
      ctx.font = `${italic}${weight} ${fontPx}px "${cur.fontname}", "Microsoft YaHei UI", "Noto Sans SC", sans-serif`;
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

  return (
    <section className="flex flex-col overflow-hidden rounded-2xl bg-surface shadow-[var(--shadow-card)]">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-3.5 py-2.5">
        <div className="flex items-center gap-2">
          <span className="text-[13px] font-semibold text-ink">成片实时监视器</span>
          <span className="rounded bg-subtle px-1.5 py-0.5 font-mono text-[10.5px] font-medium tabular-nums text-ink-subtle">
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

      <div className="flex flex-1 flex-col justify-center bg-canvas/55 dark:bg-[#0c1018] p-3">
        <div
          ref={canvasHostRef}
          className="w-full overflow-hidden rounded-xl ring-1 ring-black/15 dark:ring-white/12 shadow-[0_8px_28px_-6px_rgba(15,23,42,0.32)]"
        >
          <canvas ref={canvasRef} className="block aspect-video w-full" />
        </div>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 border-t border-line bg-canvas/45 px-3 py-2">
        <div className="flex items-center gap-1.5 rounded-lg border border-line bg-surface/95 px-2 py-1 focus-within:border-accent/60 focus-within:ring-2 focus-within:ring-accent/15 transition-all">
          <span className="rounded bg-subtle px-1 py-0.5 font-mono text-[10px] font-semibold text-ink-subtle">
            中
          </span>
          <input
            type="text"
            value={sampleZh}
            onChange={(e) => setSampleZh(e.target.value)}
            placeholder="输入预览中文字幕..."
            className="min-w-0 flex-1 bg-transparent text-[12px] text-ink placeholder:text-ink-subtle outline-none"
          />
        </div>
        <div className="flex items-center gap-1.5 rounded-lg border border-line bg-surface/95 px-2 py-1 focus-within:border-accent/60 focus-within:ring-2 focus-within:ring-accent/15 transition-all">
          <span className="rounded bg-subtle px-1 py-0.5 font-mono text-[10px] font-semibold text-ink-subtle">
            EN
          </span>
          <input
            type="text"
            value={sampleEn}
            onChange={(e) => setSampleEn(e.target.value)}
            placeholder="Preview English subtitle..."
            className="min-w-0 flex-1 bg-transparent text-[12px] text-ink placeholder:text-ink-subtle outline-none"
          />
        </div>
      </div>
    </section>
  );
}
