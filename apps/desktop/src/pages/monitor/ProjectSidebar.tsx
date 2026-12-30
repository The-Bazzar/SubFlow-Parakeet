import * as React from "react";
import { createPortal } from "react-dom";
import { LayoutGroup, motion } from "framer-motion";
import {
  ArrowDownAZ,
  Clock,
  FileCheck2,
  Film,
  FolderOpen,
  MoreHorizontal,
  Play,
  RefreshCw,
  Search,
  Sparkles,
  X,
} from "lucide-react";
import { toast } from "sonner";
import { Input } from "@/components/ui/input";
import { getPlatform } from "@/lib/platform";
import type { ProjectSummary } from "@/lib/types";
import { cn, pickBurnVideoPath } from "@/lib/utils";
import { useMonitorStore } from "@/stores/useMonitorStore";
import { useWorkbenchStore } from "@/stores/useWorkbenchStore";

function formatFileSize(bytes?: number): string {
  if (!bytes || bytes <= 0) return "";
  if (bytes >= 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024 * 1024)).toFixed(1)}G`;
  if (bytes >= 1024 * 1024) return `${Math.round(bytes / (1024 * 1024))}M`;
  return `${Math.max(1, Math.round(bytes / 1024))}K`;
}

function hasBurnedOutput(p: ProjectSummary): boolean {
  return Boolean(p.artifacts?.videos?.some((v) => v.role === "burned"));
}

interface FloatingContextMenu {
  project: ProjectSummary;
  x: number;
  y: number;
}

const MENU_WIDTH = 192;
const MENU_HEIGHT = 204;

function clampMenuPosition(rawX: number, rawY: number): { x: number; y: number } {
  const vw = typeof window !== "undefined" ? window.innerWidth : 1280;
  const vh = typeof window !== "undefined" ? window.innerHeight : 800;
  return {
    x: Math.max(8, Math.min(rawX, vw - MENU_WIDTH - 8)),
    y: Math.max(8, Math.min(rawY, vh - MENU_HEIGHT - 8)),
  };
}

export function ProjectSidebar({ onClose }: { onClose?: () => void } = {}) {
  const api = useWorkbenchStore((s) => s.api);
  const projects = useWorkbenchStore((s) => s.projects);
  const loading = useWorkbenchStore((s) => s.projectsLoading);
  const refreshProjects = useWorkbenchStore((s) => s.refreshProjects);
  const refreshJobs = useWorkbenchStore((s) => s.refreshJobs);
  const navigateTab = useWorkbenchStore((s) => s.navigateTab);
  const requestUnsavedGuard = useWorkbenchStore((s) => s.requestUnsavedGuard);
  const selectedProject = useMonitorStore((s) => s.selectedProject);
  const openProject = useMonitorStore((s) => s.openProject);
  const syncProjectSummary = useMonitorStore((s) => s.syncProjectSummary);

  React.useEffect(() => {
    syncProjectSummary(projects);
  }, [projects, syncProjectSummary]);

  const [query, setQuery] = React.useState("");
  const [sortBy, setSortBy] = React.useState<"recent" | "name">("recent");
  const [statusFilter, setStatusFilter] = React.useState<"all" | "pending" | "burned">("all");
  const [contextMenu, setContextMenu] = React.useState<FloatingContextMenu | null>(null);
  const menuRef = React.useRef<HTMLDivElement | null>(null);

  // Close floating cursor menu cleanly on outside click, Escape, scroll, or window blur (bug #6 fix)
  React.useEffect(() => {
    if (!contextMenu) return;
    const onPointerDown = (e: PointerEvent) => {
      if (menuRef.current && menuRef.current.contains(e.target as Node)) return;
      setContextMenu(null);
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setContextMenu(null);
    };
    const onDismiss = () => setContextMenu(null);
    window.addEventListener("pointerdown", onPointerDown, true);
    window.addEventListener("keydown", onKeyDown);
    window.addEventListener("resize", onDismiss);
    window.addEventListener("blur", onDismiss);
    return () => {
      window.removeEventListener("pointerdown", onPointerDown, true);
      window.removeEventListener("keydown", onKeyDown);
      window.removeEventListener("resize", onDismiss);
      window.removeEventListener("blur", onDismiss);
    };
  }, [contextMenu]);

  const handleSelectProject = (target: ProjectSummary) => {
    if (selectedProject?.path === target.path) {
      onClose?.();
      return;
    }
    const mon = useMonitorStore.getState();
    const dirtyCues = mon.dirtyCount();
    const artDirty = mon.isArtifactDirty();
    if (dirtyCues > 0 || artDirty) {
      const parts: string[] = [];
      if (dirtyCues > 0) parts.push(`${dirtyCues} 条字幕修改`);
      if (artDirty) parts.push(`附属文件「${mon.artifactDoc?.name || ""}」的修改`);
      requestUnsavedGuard({
        title: "切换项目前是否保存更改？",
        description: `当前项目「${selectedProject?.name || ""}」仍有 ${parts.join(" 和 ")} 尚未保存。`,
        saveLabel: "保存并切换",
        discardLabel: "放弃并切换",
        onSave: async () => {
          let ok = true;
          if (dirtyCues > 0) ok = (await mon.saveSubtitles(true)) && ok;
          if (ok && artDirty) ok = (await mon.saveArtifact()) && ok;
          if (ok) onClose?.();
          return ok;
        },
        onDiscard: () => {
          onClose?.();
          void openProject(target);
        },
      });
      return;
    }
    onClose?.();
    void openProject(target);
  };

  const quickAction = async (p: ProjectSummary, action: "explorer" | "aegisub" | "player" | "proofread" | "burn") => {
    setContextMenu(null);
    const settings = useWorkbenchStore.getState().settings;
    if (action === "explorer") {
      void getPlatform().openInExplorer(p.artifacts?.ass_files?.[0] || p.path);
      return;
    }
    if (action === "aegisub") {
      const ass = p.artifacts?.ass_files?.[0] || "";
      if (!ass) {
        toast.warning("该项目尚未生成 ASS 字幕文件");
        return;
      }
      try {
        const res = await getPlatform().launchExternalTool({
          tool: "aegisub",
          filePath: ass,
          configuredPath: settings?.aegisub_path,
        });
        toast.success(res.message);
      } catch (err) {
        toast.error(err instanceof Error ? err.message : String(err));
      }
      return;
    }
    if (action === "player") {
      const video = p.primary_video || p.artifacts?.videos?.[0]?.path || "";
      const ass = p.artifacts?.ass_files?.[0] || "";
      if (!video) {
        toast.warning("该项目暂无本地视频文件");
        return;
      }
      try {
        const res = await getPlatform().launchExternalTool({
          tool: "player",
          filePath: video,
          subtitlePath: ass || undefined,
          startSec: 0,
          configuredPath: settings?.external_player_path,
        });
        toast.success(res.message);
      } catch (err) {
        toast.error(err instanceof Error ? err.message : String(err));
      }
      return;
    }
    if (!api) return;
    try {
      if (action === "proofread") {
        const jPath = p.primary_beautified || p.artifacts?.beautified_jsons?.[0];
        if (!jPath) {
          toast.warning("该项目尚无双语翻译 JSON");
          return;
        }
        await api.submitJob("proofread", { json: jPath }, {});
        await refreshJobs();
        toast.success(`已为「${p.name}」提交独立校对`);
        navigateTab("deck");
      } else if (action === "burn") {
        const video = pickBurnVideoPath(p.artifacts?.videos, p.primary_video);
        const ass = p.artifacts?.ass_files?.[0];
        if (!video || !ass) {
          toast.warning("缺少视频或 ASS 字幕文件，无法硬压");
          return;
        }
        await api.submitJob("burn", { video, subtitle: ass }, {});
        await refreshJobs();
        toast.success(`已为「${p.name}」提交字幕硬压任务`);
        navigateTab("deck");
      }
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    }
  };

  const burnedCount = React.useMemo(() => projects.filter(hasBurnedOutput).length, [projects]);

  const filtered = React.useMemo(() => {
    const q = query.trim().toLowerCase();
    const list = projects.filter((p) => {
      if (statusFilter === "burned" && !hasBurnedOutput(p)) return false;
      if (statusFilter === "pending" && hasBurnedOutput(p)) return false;
      if (!q) return true;
      return p.name.toLowerCase().includes(q);
    });
    const sorted = [...list];
    if (sortBy === "name") {
      sorted.sort((a, b) => a.name.localeCompare(b.name, "zh-CN"));
    } else {
      sorted.sort((a, b) => (b.modified_at || "").localeCompare(a.modified_at || ""));
    }
    return sorted;
  }, [projects, query, sortBy, statusFilter]);

  // Auto-open first project if none selected yet
  React.useEffect(() => {
    if (!selectedProject && projects.length > 0) {
      void openProject(projects[0]);
    }
  }, [selectedProject, projects, openProject]);

  const openMenuAt = (project: ProjectSummary, x: number, y: number) => {
    const pos = clampMenuPosition(x, y);
    setContextMenu({ project, ...pos });
  };

  return (
    <div className="flex h-full flex-col overflow-hidden">
      <div className="flex h-12 items-center justify-between border-b border-line px-4 shrink-0">
        <span className="text-[13.5px] font-semibold tracking-tight text-ink">项目画廊</span>
        <div className="flex items-center gap-0.5">
          <button
            type="button"
            onClick={() => setSortBy((s) => (s === "recent" ? "name" : "recent"))}
            title={sortBy === "recent" ? "当前按最近修改排序（点击切为名称排序）" : "当前按名称排序（点击切为最近修改）"}
            data-project-sort="true"
            className="inline-flex size-7 items-center justify-center rounded-lg text-ink-muted hover:bg-subtle hover:text-ink transition-colors cursor-pointer"
          >
            {sortBy === "recent" ? <Clock className="size-3.5" /> : <ArrowDownAZ className="size-3.5" />}
          </button>
          <button
            type="button"
            onClick={() => void refreshProjects()}
            title="刷新项目列表"
            className="inline-flex size-7 items-center justify-center rounded-lg text-ink-muted hover:bg-subtle hover:text-ink transition-colors cursor-pointer"
          >
            <RefreshCw className={cn("size-3.5", loading ? "animate-spin" : "")} />
          </button>
          {onClose ? (
            <button
              type="button"
              onClick={onClose}
              aria-label="关闭项目画廊"
              title="关闭项目画廊 (Esc)"
              className="inline-flex size-7 items-center justify-center rounded-lg text-ink-muted hover:bg-subtle hover:text-ink transition-colors cursor-pointer"
            >
              <X className="size-3.5" />
            </button>
          ) : null}
        </div>
      </div>

      <div className="p-2.5 pb-2 shrink-0 flex flex-col gap-2">
        <Input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          leadingIcon={<Search className="size-3.5" />}
          placeholder="搜索烤肉项目..."
          clearable
          onClear={() => setQuery("")}
        />
        <LayoutGroup id="monitor-project-filters">
          <div className="flex flex-wrap items-center gap-0.5 px-0.5">
            {(
              [
                { key: "all", label: `全部 ${projects.length}` },
                { key: "pending", label: "待成片" },
                { key: "burned", label: burnedCount > 0 ? `已硬压 ${burnedCount}` : "已硬压" },
              ] as const
            ).map((f) => {
              const active = statusFilter === f.key;
              return (
                <button
                  key={f.key}
                  type="button"
                  onClick={() => setStatusFilter(f.key)}
                  className={cn(
                    "relative shrink-0 whitespace-nowrap rounded-full px-2.5 py-0.5 text-[11px] transition-colors cursor-pointer select-none",
                    active ? "text-accent-ink font-semibold" : "text-ink-subtle hover:text-ink"
                  )}
                >
                  {active ? (
                    <motion.span
                      layoutId="sf-project-filter-pill"
                      transition={{ type: "spring", stiffness: 520, damping: 38 }}
                      className="pointer-events-none absolute inset-0 rounded-full bg-accent-soft border border-accent/25"
                    />
                  ) : null}
                  <span className="relative z-10">{f.label}</span>
                </button>
              );
            })}
          </div>
        </LayoutGroup>
      </div>

      <div
        onScroll={() => contextMenu && setContextMenu(null)}
        className="min-h-0 flex-1 overflow-y-auto px-2 pb-3 space-y-0.5"
      >
        {filtered.length === 0 ? (
          <div className="py-12 text-center text-xs text-ink-subtle">
            {projects.length === 0 ? "工作区暂无符合规范的烤肉项目" : "当前筛选条件下没有匹配项目"}
          </div>
        ) : (
          filtered.map((p) => {
            const active = selectedProject?.path === p.path;
            const burned = hasBurnedOutput(p);
            const mainVid = p.artifacts?.videos?.[0];
            const vidMeta = mainVid
              ? `${mainVid.ext.replace(".", "").toUpperCase()}${mainVid.size ? ` · ${formatFileSize(mainVid.size)}` : ""}`
              : "纯字幕";
            const menuOpen = contextMenu?.project.path === p.path;
            const primaryStatus = burned
              ? { label: "已硬压", dot: "bg-ok", text: "text-ok" }
              : p.badges?.has_ass || p.badges?.has_beautified
                ? { label: "可审校", dot: "bg-accent", text: "text-accent-ink" }
                : p.badges?.has_asr
                  ? { label: "ASR 只读", dot: "bg-warn", text: "text-warn" }
                  : { label: "待处理", dot: "bg-ink-subtle/50", text: "text-ink-subtle" };

            return (
              <div
                key={p.path}
                onContextMenu={(e) => {
                  e.preventDefault();
                  openMenuAt(p, e.clientX, e.clientY);
                }}
                className={cn(
                  "group relative rounded-xl transition-all duration-140",
                  active ? "sf-glass-pill text-ink" : "hover:bg-subtle/75 text-ink"
                )}
              >
                {active ? (
                  <span className="absolute left-1 top-2 bottom-2 w-[3px] rounded-full bg-accent shadow-[0_0_8px_var(--accent-glow)]" />
                ) : null}

                <button
                  type="button"
                  onClick={() => handleSelectProject(p)}
                  className="flex w-full flex-col gap-1 px-3 py-2 pr-8 text-left cursor-pointer select-none"
                >
                  <div className={cn("truncate pl-1 text-[12.5px]", active ? "font-semibold text-ink" : "font-medium")}>
                    {p.name}
                  </div>
                  <div className="flex items-center justify-between gap-2 pl-1 text-[11px] text-ink-subtle">
                    <span className="inline-flex items-center gap-1.5 min-w-0 truncate">
                      <span className={cn("size-1.5 rounded-full shrink-0", primaryStatus.dot)} />
                      <span className={cn("font-medium shrink-0", primaryStatus.text)}>{primaryStatus.label}</span>
                      <span className="opacity-40">·</span>
                      <span className="truncate font-mono text-[10.5px]">{vidMeta}</span>
                    </span>
                    {p.modified_at ? (
                      <span className="shrink-0 font-mono text-[10.5px] tabular-nums">{p.modified_at.slice(5, 10)}</span>
                    ) : null}
                  </div>
                </button>

                <button
                  type="button"
                  data-project-menu-btn="true"
                  title="项目快捷操作（也可右键点击项目卡片）"
                  onClick={(e) => {
                    e.stopPropagation();
                    if (menuOpen) {
                      setContextMenu(null);
                      return;
                    }
                    const rect = e.currentTarget.getBoundingClientRect();
                    openMenuAt(p, rect.right - MENU_WIDTH, rect.bottom + 4);
                  }}
                  className={cn(
                    "absolute right-1.5 top-2 inline-flex size-6 items-center justify-center rounded-lg text-ink-subtle hover:bg-surface/90 hover:text-ink transition-opacity cursor-pointer",
                    menuOpen ? "opacity-100 bg-surface/90 text-ink" : "opacity-0 group-hover:opacity-100 focus:opacity-100"
                  )}
                >
                  <MoreHorizontal className="size-3.5" />
                </button>
              </div>
            );
          })
        )}
      </div>

      {/* True Pointer-Positioned Liquid Glass Context Menu */}
      {contextMenu && typeof document !== "undefined"
        ? createPortal(
            <div
              ref={menuRef}
              role="menu"
              style={{ left: contextMenu.x, top: contextMenu.y, width: MENU_WIDTH }}
              className="sf-popover-content sf-glass-overlay fixed z-50 rounded-2xl p-1.5 text-ink shadow-[var(--shadow-popover)] space-y-0.5 outline-none"
            >
              <button
                type="button"
                role="menuitem"
                disabled={!contextMenu.project.artifacts?.ass_files?.length}
                onClick={() => void quickAction(contextMenu.project, "aegisub")}
                className="flex w-full items-center gap-2 rounded-xl px-2.5 py-1.5 text-xs outline-none hover:bg-subtle focus-visible:bg-subtle disabled:opacity-40 cursor-pointer"
              >
                <Sparkles className="size-3.5 text-accent" />
                <span>在 Aegisub 中打开</span>
              </button>
              <button
                type="button"
                role="menuitem"
                disabled={!contextMenu.project.primary_video && !contextMenu.project.artifacts?.videos?.length}
                onClick={() => void quickAction(contextMenu.project, "player")}
                className="flex w-full items-center gap-2 rounded-xl px-2.5 py-1.5 text-xs outline-none hover:bg-subtle focus-visible:bg-subtle disabled:opacity-40 cursor-pointer"
              >
                <Play className="size-3.5 text-ink-subtle" />
                <span>外部播放器打开</span>
              </button>
              <button
                type="button"
                role="menuitem"
                onClick={() => void quickAction(contextMenu.project, "explorer")}
                className="flex w-full items-center gap-2 rounded-xl px-2.5 py-1.5 text-xs outline-none hover:bg-subtle focus-visible:bg-subtle cursor-pointer"
              >
                <FolderOpen className="size-3.5 text-ink-subtle" />
                <span>在资源管理器高亮</span>
              </button>
              <div className="my-1 h-px bg-line" />
              <button
                type="button"
                role="menuitem"
                disabled={!contextMenu.project.primary_beautified}
                onClick={() => void quickAction(contextMenu.project, "proofread")}
                className="flex w-full items-center gap-2 rounded-xl px-2.5 py-1.5 text-xs outline-none hover:bg-subtle focus-visible:bg-subtle disabled:opacity-40 cursor-pointer"
              >
                <FileCheck2 className="size-3.5 text-ink-subtle" />
                <span>提交独立校对</span>
              </button>
              <button
                type="button"
                role="menuitem"
                disabled={!contextMenu.project.primary_video || !contextMenu.project.artifacts?.ass_files?.length}
                onClick={() => void quickAction(contextMenu.project, "burn")}
                className="flex w-full items-center gap-2 rounded-xl px-2.5 py-1.5 text-xs outline-none hover:bg-subtle focus-visible:bg-subtle disabled:opacity-40 cursor-pointer"
              >
                <Film className="size-3.5 text-ink-subtle" />
                <span>提交字幕硬压</span>
              </button>
            </div>,
            document.body
          )
        : null}
    </div>
  );
}
