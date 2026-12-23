import * as React from "react";
import {
  ExternalLink,
  Film,
  Loader2,
  Pause,
  Play,
  Repeat,
  RotateCcw,
  RotateCw,
  StepForward,
  Volume2,
  VolumeX,
} from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { cn, formatTimecode } from "@/lib/utils";
import { useMonitorStore } from "@/stores/useMonitorStore";
import { useWorkbenchStore } from "@/stores/useWorkbenchStore";

const RATES = [0.75, 1, 1.25, 1.5];
const NATIVE_WEB_EXTS = new Set([".mp4", ".m4v", ".webm", ".mov", ".mp3", ".wav", ".m4a", ".ogg"]);
const IN_STREAM_SEEK_TOLERANCE_SEC = 0.35;

function isInTimeRanges(ranges: TimeRanges, time: number, leadPad = 0.02, trailPad = 0.2): boolean {
  if (time < 0 || !ranges || ranges.length === 0) return false;
  for (let i = 0; i < ranges.length; i++) {
    const start = ranges.start(i);
    const end = ranges.end(i);
    if (time >= start - leadPad && time <= end - trailPad) {
      return true;
    }
  }
  return false;
}

function canSeekInStream(video: HTMLVideoElement, relTime: number): boolean {
  if (relTime < 0 || video.readyState < 2) return false;
  // Require the target to sit inside BOTH seekable and buffered ranges so live HTTP 200 fMP4 streams never silently clamp.
  const trailPad = relTime <= 0.05 ? 0.05 : 0.25;
  return (
    isInTimeRanges(video.seekable, relTime, 0.02, trailPad) &&
    isInTimeRanges(video.buffered, relTime, 0.02, trailPad)
  );
}

export function VideoPreviewPlayer() {
  const api = useWorkbenchStore((s) => s.api);
  const activeTab = useWorkbenchStore((s) => s.activeTab);
  const project = useMonitorStore((s) => s.selectedProject);
  const activeView = useMonitorStore((s) => s.activeView);
  const doc = useMonitorStore((s) => s.doc);
  const cues = useMonitorStore((s) => s.cues);
  const peaks = useMonitorStore((s) => s.peaks);
  const currentTime = useMonitorStore((s) => s.currentTime);
  const duration = useMonitorStore((s) => s.duration);
  const isPlaying = useMonitorStore((s) => s.isPlaying);
  const seekRequest = useMonitorStore((s) => s.seekRequest);
  const playWindow = useMonitorStore((s) => s.playWindow);
  const setPlaybackState = useMonitorStore((s) => s.setPlaybackState);
  const requestSeek = useMonitorStore((s) => s.requestSeek);
  const playSelectedCue = useMonitorStore((s) => s.playSelectedCue);
  const clearPlayWindow = useMonitorStore((s) => s.clearPlayWindow);
  const snapSelectedEdgeToPlayhead = useMonitorStore((s) => s.snapSelectedEdgeToPlayhead);
  const stepSelectedCue = useMonitorStore((s) => s.stepSelectedCue);

  const videoRef = React.useRef<HTMLVideoElement | null>(null);
  const [transcodeFallback, setTranscodeFallback] = React.useState(false);
  const [streamOffset, setStreamOffset] = React.useState(0);
  const [streamNonce, setStreamNonce] = React.useState(0);
  const [streamSeeking, setStreamSeeking] = React.useState(false);
  const [rate, setRate] = React.useState(1);
  const [muted, setMuted] = React.useState(false);
  const [showOverlay, setShowOverlay] = React.useState(true);

  const streamOffsetRef = React.useRef(0);
  const streamSeekingRef = React.useRef(false);
  const resumeOnLoadRef = React.useRef(false);
  const pendingNativeSeekRef = React.useRef<{ target: number; autoPlay: boolean | "preserve" } | null>(null);
  const pendingInStreamSeekRef = React.useRef<{
    target: number;
    relTarget: number;
    shouldPlay: boolean;
  } | null>(null);
  const rateRef = React.useRef(1);
  const playWindowRef = React.useRef(playWindow);
  rateRef.current = rate;
  playWindowRef.current = playWindow;

  const mediaPath =
    project?.primary_video || project?.artifacts?.videos?.[0]?.path || doc?.videos?.[0]?.path || "";
  const assPath = project?.artifacts?.ass_files?.[0] || "";

  const mediaExt = React.useMemo(() => {
    if (!mediaPath) return "";
    const dot = mediaPath.lastIndexOf(".");
    return dot >= 0 ? mediaPath.slice(dot).toLowerCase() : "";
  }, [mediaPath]);

  const isStreamed = transcodeFallback || (Boolean(mediaExt) && !NATIVE_WEB_EXTS.has(mediaExt));

  React.useEffect(() => {
    setTranscodeFallback(false);
    setStreamOffset(0);
    setStreamNonce(0);
    setStreamSeeking(false);
    streamOffsetRef.current = 0;
    streamSeekingRef.current = false;
    resumeOnLoadRef.current = false;
    pendingNativeSeekRef.current = null;
    pendingInStreamSeekRef.current = null;
  }, [mediaPath]);

  const displayDuration = React.useMemo(() => {
    const maxCueEnd = cues.reduce((mx, c) => (c.end > mx ? c.end : mx), 0);
    return Math.max(duration, peaks?.duration || 0, maxCueEnd);
  }, [duration, peaks, cues]);

  // Auto-pause video when user leaves Monitor tab or switches to Artifact Studio
  React.useEffect(() => {
    if ((activeTab !== "monitor" || activeView !== "subtitles") && videoRef.current && !videoRef.current.paused) {
      videoRef.current.pause();
    }
  }, [activeTab, activeView]);

  const safePlay = React.useCallback(
    (v: HTMLVideoElement, fallbackTime: number) => {
      const p = v.play();
      if (p && typeof p.catch === "function") {
        void p.catch((err: unknown) => {
          if (err instanceof DOMException && err.name === "AbortError") return;
          setPlaybackState(fallbackTime, undefined, false);
        });
      }
    },
    [setPlaybackState]
  );

  // Cleanly reload the FFmpeg fMP4 preview stream at `target` without stale raf/timeupdate/pause races
  const reloadStreamAt = React.useCallback(
    (target: number, shouldPlay: boolean) => {
      const v = videoRef.current;
      streamSeekingRef.current = true;
      setStreamSeeking(true);
      resumeOnLoadRef.current = shouldPlay;
      pendingInStreamSeekRef.current = null;
      if (v && !v.paused) {
        v.pause();
      }
      streamOffsetRef.current = target;
      setStreamOffset(target);
      setStreamNonce((n) => n + 1);
      setPlaybackState(target, undefined, false);
    },
    [setPlaybackState]
  );

  // Seek helper supporting both native Range streams and FFmpeg fMP4 transcoded streams
  const seekVideoTo = React.useCallback(
    (targetSec: number, autoPlay: boolean | "preserve") => {
      const v = videoRef.current;
      if (!v) return;
      const target = Math.max(0, targetSec);

      if (!isStreamed) {
        if (v.readyState === 0) {
          pendingNativeSeekRef.current = { target, autoPlay };
          setPlaybackState(target);
          if (autoPlay === true) {
            safePlay(v, target);
          }
          return;
        }
        pendingNativeSeekRef.current = null;
        if (Math.abs(v.currentTime - target) > 0.04) {
          v.currentTime = target;
        }
        setPlaybackState(target);
        if (autoPlay === true && v.paused) {
          safePlay(v, target);
        }
        return;
      }

      const shouldPlay = autoPlay === "preserve" ? !v.paused || resumeOnLoadRef.current : autoPlay;
      const relTarget = target - streamOffsetRef.current;

      // Already aligned to this stream position (e.g. clicking Play on the currently paused frame)
      if (!streamSeekingRef.current && v.readyState >= 2 && Math.abs(v.currentTime - relTarget) <= 0.12) {
        pendingInStreamSeekRef.current = null;
        setPlaybackState(target);
        if (shouldPlay && v.paused) {
          safePlay(v, target);
        }
        return;
      }

      // Only attempt local in-stream seek when strictly inside BOTH seekable & buffered ranges;
      // verify after seeked (and immediately) so GOP keyframe snaps > 0.35s fall back to exact FFmpeg reload.
      if (!streamSeekingRef.current && canSeekInStream(v, relTarget)) {
        pendingInStreamSeekRef.current = { target, relTarget, shouldPlay };
        v.currentTime = relTarget;
        if (!v.seeking && Math.abs(v.currentTime - relTarget) > IN_STREAM_SEEK_TOLERANCE_SEC) {
          reloadStreamAt(target, shouldPlay);
          return;
        }
        if (!v.seeking) {
          pendingInStreamSeekRef.current = null;
          setPlaybackState(streamOffsetRef.current + v.currentTime);
          if (shouldPlay && v.paused) {
            safePlay(v, target);
          }
        }
        return;
      }

      reloadStreamAt(target, shouldPlay);
    },
    [isStreamed, reloadStreamAt, safePlay, setPlaybackState]
  );

  // Apply explicit seek requests from waveform / cue table / description chapter timestamps
  React.useEffect(() => {
    if (!seekRequest) return;
    seekVideoTo(seekRequest.time, seekRequest.autoPlay ?? "preserve");
  }, [seekRequest, seekVideoTo]);

  // Apply Aegisub-style single-cue playback / loop window
  React.useEffect(() => {
    if (!playWindow) return;
    seekVideoTo(playWindow.start, true);
  }, [playWindow, seekVideoTo]);

  // High-frequency 60fps playback clock sync while playing (+ Aegisub segment end-stop / loop)
  React.useEffect(() => {
    if (!isPlaying) return;
    let raf = 0;
    const tick = () => {
      const v = videoRef.current;
      if (!v || v.paused || streamSeekingRef.current || pendingInStreamSeekRef.current) return;
      const realTime = (isStreamed ? streamOffsetRef.current : 0) + v.currentTime;
      const win = playWindowRef.current;
      if (win && realTime >= win.end - 0.025) {
        if (win.loop) {
          seekVideoTo(win.start, true);
          if (!streamSeekingRef.current) {
            setPlaybackState(win.start, undefined, true);
            raf = requestAnimationFrame(tick);
          }
          return;
        }
        v.pause();
        setPlaybackState(win.end, undefined, false);
        clearPlayWindow();
        return;
      }
      const reportedDuration =
        !isStreamed && Number.isFinite(v.duration) && v.duration > 0 ? v.duration : undefined;
      setPlaybackState(realTime, reportedDuration, true);
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [isPlaying, isStreamed, setPlaybackState, seekVideoTo, clearPlayWindow]);

  const togglePlay = React.useCallback(() => {
    const v = videoRef.current;
    if (!v) return;
    clearPlayWindow();
    if (streamSeekingRef.current) {
      resumeOnLoadRef.current = !resumeOnLoadRef.current;
      return;
    }
    if (v.paused) {
      if (isStreamed && v.readyState < 2) {
        reloadStreamAt(useMonitorStore.getState().currentTime, true);
        return;
      }
      safePlay(v, useMonitorStore.getState().currentTime);
    } else {
      v.pause();
    }
  }, [clearPlayWindow, isStreamed, reloadStreamAt, safePlay]);

  // Aegisub / CapCut Studio Keyboard Hotkeys for Monitor Subtitles view
  React.useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.ctrlKey || e.metaKey) return;
      if (useWorkbenchStore.getState().activeTab !== "monitor" || useMonitorStore.getState().activeView !== "subtitles") {
        return;
      }

      const el = document.activeElement as HTMLElement | null;
      const inEditable = Boolean(
        el &&
          (el.tagName === "INPUT" ||
            el.tagName === "TEXTAREA" ||
            el.isContentEditable ||
            el.closest(".cm-editor"))
      );

      // Alt-modified shortcuts work EVEN while editing translation text!
      if (e.altKey) {
        if (e.key === "[" || e.code === "BracketLeft") {
          e.preventDefault();
          const r = snapSelectedEdgeToPlayhead("start");
          if (!r.ok && r.reason) toast.info(r.reason);
          return;
        }
        if (e.key === "]" || e.code === "BracketRight") {
          e.preventDefault();
          const r = snapSelectedEdgeToPlayhead("end");
          if (!r.ok && r.reason) toast.info(r.reason);
          return;
        }
        if (e.code === "ArrowUp") {
          e.preventDefault();
          stepSelectedCue(-1);
          return;
        }
        if (e.code === "ArrowDown") {
          e.preventDefault();
          stepSelectedCue(1);
          return;
        }
        if (e.code === "ArrowLeft" || e.code === "ArrowRight") {
          if (!mediaPath) return;
          e.preventDefault();
          const step = e.shiftKey ? 0.2 : 1.0;
          const now = useMonitorStore.getState().currentTime;
          requestSeek(e.code === "ArrowLeft" ? Math.max(0, now - step) : now + step);
          return;
        }
        return;
      }

      if (inEditable) return;

      if (e.code === "Space") {
        if (!mediaPath) return;
        e.preventDefault();
        togglePlay();
      } else if (e.key.toLowerCase() === "s") {
        if (!mediaPath) return;
        e.preventDefault();
        playSelectedCue(false);
      } else if (e.key.toLowerCase() === "l") {
        if (!mediaPath) return;
        e.preventDefault();
        if (playWindowRef.current?.loop) {
          clearPlayWindow();
          videoRef.current?.pause();
        } else {
          playSelectedCue(true);
        }
      } else if (e.key === "[" || e.code === "BracketLeft") {
        e.preventDefault();
        const r = snapSelectedEdgeToPlayhead("start");
        if (!r.ok && r.reason) toast.info(r.reason);
      } else if (e.key === "]" || e.code === "BracketRight") {
        e.preventDefault();
        const r = snapSelectedEdgeToPlayhead("end");
        if (!r.ok && r.reason) toast.info(r.reason);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [mediaPath, togglePlay, playSelectedCue, clearPlayWindow, snapSelectedEdgeToPlayhead, stepSelectedCue, requestSeek]);

  const activeCue = React.useMemo(() => {
    if (cues.length === 0) return null;
    for (let i = 0; i < cues.length; i++) {
      const c = cues[i];
      if (currentTime >= c.start && currentTime <= c.end) return c;
    }
    return null;
  }, [cues, currentTime]);

  const streamUrl =
    api && mediaPath
      ? api.mediaStreamUrl(mediaPath, isStreamed, isStreamed ? streamOffset : 0, isStreamed ? streamNonce : 0)
      : "";

  const openExternalMpv = async () => {
    if (!api || !mediaPath) return;
    try {
      await api.openInMpv(mediaPath, assPath, currentTime);
      toast.info("已在 mpv 中定位到当前时间点");
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    }
  };

  if (!mediaPath) {
    return (
      <div className="flex h-full min-h-[120px] flex-col items-center justify-center gap-2 rounded-xl border border-line bg-[#0d1017] text-xs text-[#7c899e]">
        <Film className="size-6 opacity-50" />
        <span>当前项目未找到关联本地视频文件（可继续编辑双语字幕与词表）</span>
      </div>
    );
  }

  return (
    <div className="flex h-full min-h-[120px] flex-col overflow-hidden rounded-xl border border-line bg-[#0b0e14]">
      {/* Video Viewport + Live Bilingual Subtitle Overlay */}
      <div
        className="relative min-h-0 flex-1 flex items-center justify-center overflow-hidden bg-black cursor-pointer"
        onClick={togglePlay}
      >
        <video
          ref={videoRef}
          src={streamUrl}
          muted={muted}
          preload={streamOffset > 0 || streamNonce > 0 ? "auto" : "metadata"}
          playsInline
          onLoadedMetadata={(e) => {
            const v = e.currentTarget;
            v.playbackRate = rateRef.current;
            if (!isStreamed && pendingNativeSeekRef.current) {
              const pending = pendingNativeSeekRef.current;
              pendingNativeSeekRef.current = null;
              v.currentTime = pending.target;
              setPlaybackState(pending.target, Number.isFinite(v.duration) && v.duration > 0 ? v.duration : undefined, !v.paused);
              if (pending.autoPlay === true && v.paused) {
                safePlay(v, pending.target);
              }
              return;
            }
            if (streamSeekingRef.current) return;
            const realTime = (isStreamed ? streamOffsetRef.current : 0) + v.currentTime;
            const reportedDuration =
              !isStreamed && Number.isFinite(v.duration) && v.duration > 0 ? v.duration : undefined;
            setPlaybackState(realTime, reportedDuration, !v.paused);
          }}
          onCanPlay={(e) => {
            const v = e.currentTarget;
            v.playbackRate = rateRef.current;
            const wasStreamSeeking = streamSeekingRef.current;
            if (wasStreamSeeking) {
              streamSeekingRef.current = false;
              setStreamSeeking(false);
            }
            const realTime = (isStreamed ? streamOffsetRef.current : 0) + v.currentTime;
            if (resumeOnLoadRef.current) {
              resumeOnLoadRef.current = false;
              safePlay(v, realTime);
              return;
            }
            if (wasStreamSeeking) {
              setPlaybackState(realTime, undefined, !v.paused);
            }
          }}
          onSeeked={(e) => {
            const v = e.currentTarget;
            const pending = pendingInStreamSeekRef.current;
            if (!pending) return;
            pendingInStreamSeekRef.current = null;
            if (Math.abs(v.currentTime - pending.relTarget) > IN_STREAM_SEEK_TOLERANCE_SEC) {
              reloadStreamAt(pending.target, pending.shouldPlay);
              return;
            }
            const realTime = streamOffsetRef.current + v.currentTime;
            setPlaybackState(realTime, undefined, !v.paused);
            if (pending.shouldPlay && v.paused) {
              safePlay(v, realTime);
            }
          }}
          onPlay={() => {
            if (streamSeekingRef.current) return;
            const v = videoRef.current;
            const realTime = (isStreamed ? streamOffsetRef.current : 0) + (v?.currentTime || 0);
            setPlaybackState(realTime, undefined, true);
          }}
          onPause={() => {
            if (streamSeekingRef.current) return;
            const v = videoRef.current;
            const realTime = (isStreamed ? streamOffsetRef.current : 0) + (v?.currentTime || 0);
            setPlaybackState(realTime, undefined, false);
          }}
          onTimeUpdate={(e) => {
            if (streamSeekingRef.current || pendingInStreamSeekRef.current) return;
            if (!isPlaying) {
              const realTime = (isStreamed ? streamOffsetRef.current : 0) + e.currentTarget.currentTime;
              setPlaybackState(realTime);
            }
          }}
          onError={(e) => {
            const errCode = e.currentTarget.error?.code;
            // Ignore MEDIA_ERR_ABORTED (code 1) emitted when rapidly switching cues/src
            if (errCode === 1) return;
            streamSeekingRef.current = false;
            resumeOnLoadRef.current = false;
            pendingInStreamSeekRef.current = null;
            setStreamSeeking(false);
            if (!transcodeFallback && !isStreamed) {
              setTranscodeFallback(true);
            }
          }}
          className="max-h-full max-w-full object-contain"
        />

        {streamSeeking ? (
          <div className="pointer-events-none absolute top-2.5 right-2.5 inline-flex items-center gap-1.5 rounded-full bg-black/70 px-2.5 py-1 text-[11px] text-[#dce4f2] backdrop-blur-sm">
            <Loader2 className="size-3 animate-spin text-accent" />
            <span>转码定位中…</span>
          </div>
        ) : null}

        {showOverlay && activeCue ? (
          <div className="pointer-events-none absolute inset-x-4 bottom-3.5 flex flex-col items-center gap-0.5 text-center">
            <div
              className="max-w-[92%] rounded-md bg-black/55 px-3 py-0.5 text-[15px] font-semibold leading-snug text-white backdrop-blur-[2px]"
              style={{ textShadow: "0 1px 4px rgba(0,0,0,0.9)" }}
            >
              {activeCue.zh}
            </div>
            {activeCue.en ? (
              <div
                className="max-w-[90%] rounded bg-black/45 px-2.5 py-0.5 text-[11.5px] leading-snug text-white/90"
                style={{ textShadow: "0 1px 3px rgba(0,0,0,0.9)" }}
              >
                {activeCue.en}
              </div>
            ) : null}
          </div>
        ) : null}
      </div>

      {/* Precision Studio Transport Bar */}
      <div className="flex h-9 shrink-0 items-center justify-between gap-2 border-t border-white/10 bg-[#131722] px-2.5 text-[#dce4f2] select-none">
        <div className="flex items-center gap-1">
          <button
            type="button"
            onClick={togglePlay}
            title="播放 / 暂停 (Space)"
            className="inline-flex size-7 items-center justify-center rounded-md bg-accent text-accent-fg hover:brightness-110 transition cursor-pointer"
          >
            {isPlaying ? <Pause className="size-3.5 fill-current" /> : <Play className="size-3.5 fill-current ml-0.5" />}
          </button>
          <button
            type="button"
            onClick={() => requestSeek(Math.max(0, currentTime - 2))}
            title="后退 2 秒"
            className="inline-flex size-7 items-center justify-center rounded-md text-[#9aa7bd] hover:bg-white/10 hover:text-white cursor-pointer"
          >
            <RotateCcw className="size-3.5" />
          </button>
          <button
            type="button"
            onClick={() => requestSeek(Math.min(displayDuration || currentTime + 2, currentTime + 2))}
            title="前进 2 秒 (Alt+→ 前进 1 秒)"
            className="inline-flex size-7 items-center justify-center rounded-md text-[#9aa7bd] hover:bg-white/10 hover:text-white cursor-pointer"
          >
            <RotateCw className="size-3.5" />
          </button>
          <button
            type="button"
            onClick={() => playSelectedCue(false)}
            title="单句试听：只播放当前选中字幕起止区间并自动暂停 (快捷键 S)"
            className={cn(
              "inline-flex h-6.5 items-center gap-1 rounded-md px-1.5 text-[11px] transition-colors cursor-pointer",
              playWindow && !playWindow.loop
                ? "bg-accent/30 text-[#9bc3ff]"
                : "text-[#9aa7bd] hover:bg-white/10 hover:text-white"
            )}
          >
            <StepForward className="size-3" />
            <span className="hidden md:inline">单句</span>
          </button>
          <button
            type="button"
            onClick={() => {
              if (playWindow?.loop) {
                clearPlayWindow();
                videoRef.current?.pause();
              } else {
                playSelectedCue(true);
              }
            }}
            title="单句循环听校：循环播放当前选中字幕区间 (快捷键 L)"
            className={cn(
              "inline-flex size-6.5 items-center justify-center rounded-md transition-colors cursor-pointer",
              playWindow?.loop
                ? "bg-accent/35 text-[#9bc3ff]"
                : "text-[#9aa7bd] hover:bg-white/10 hover:text-white"
            )}
          >
            <Repeat className="size-3" />
          </button>
          <span
            data-player-timecode="true"
            className="ml-1.5 font-mono text-[11.5px] tabular-nums text-[#e6edf8]"
          >
            {formatTimecode(currentTime)}
            <span className="text-[#6d7a90]"> / {formatTimecode(displayDuration)}</span>
          </span>
        </div>

        <div className="flex items-center gap-1.5">
          <button
            type="button"
            title="切换播放倍速 (0.75x / 1x / 1.25x / 1.5x)"
            onClick={() => {
              const next = RATES[(RATES.indexOf(rate) + 1) % RATES.length];
              setRate(next);
              if (videoRef.current) videoRef.current.playbackRate = next;
            }}
            className="rounded px-1.5 py-0.5 font-mono text-[11px] text-[#9aa7bd] hover:bg-white/10 hover:text-white cursor-pointer"
          >
            {rate}x
          </button>
          <button
            type="button"
            title="开启或关闭实时双语字幕叠加"
            onClick={() => setShowOverlay((s) => !s)}
            className={cn(
              "rounded px-1.5 py-0.5 text-[11px] transition-colors cursor-pointer",
              showOverlay ? "bg-accent/25 text-[#9bc3ff]" : "text-[#7a879d] hover:bg-white/10"
            )}
          >
            双语叠加
          </button>
          <button
            type="button"
            title={muted ? "取消静音" : "静音"}
            onClick={() => setMuted((m) => !m)}
            className="inline-flex size-7 items-center justify-center rounded-md text-[#9aa7bd] hover:bg-white/10 hover:text-white cursor-pointer"
          >
            {muted ? <VolumeX className="size-3.5" /> : <Volume2 className="size-3.5" />}
          </button>
          <Button
            variant="ghost"
            size="xs"
            title="调用外部 mpv 播放器从当前时间点精准起播"
            onClick={() => void openExternalMpv()}
            className="h-6.5 text-[11px] text-[#b8c4d9] hover:bg-white/10 hover:text-white"
          >
            <ExternalLink className="size-3" />
            mpv
          </Button>
        </div>
      </div>
    </div>
  );
}
