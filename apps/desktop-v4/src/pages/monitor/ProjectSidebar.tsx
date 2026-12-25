import * as React from "react";
import * as PopoverPrimitive from "@radix-ui/react-popover";
import {
  ArrowDownAZ,
  Clock,
  ExternalLink,
  FileCheck2,
  Film,
  FolderOpen,
  MoreHorizontal,
  Play,
  RefreshCw,
  Search,
  Sparkles,
} from "lucide-react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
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

export function ProjectSidebar() {
  const api = useWorkbenchStore((s) => s.api);
  const projects = useWorkbenchStore((s) => s.projects);
  const loading = useWorkbenchStore((s) => s.projectsLoading);
  const refreshProjects = useWorkbenchStore((s) => s.refreshProjects);
  const refreshJobs = useWorkbenchStore((s) => s.refreshJobs);
  const setTab = useWorkbenchStore((s) => s.setTab);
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
  const [openMenuPath, setOpenMenuPath] = React.useState<string>("");

  const handleSelectProject = (target: ProjectSummary) => {
    if (selectedProject?.path === target.path) return;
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
          return ok;
        },
        onDiscard: () => void openProject(target),
      });
      return;
    }
    void openProject(target);
  };

  const quickAction = async (p: ProjectSummary, action: "explorer" | "aegisub" | "player" | "proofread" | "burn") => {
    setOpenMenuPath("");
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
        setTab("deck");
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
        setTab("deck");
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

  return (
    <div className="flex h-full flex-col overflow-hidden bg-surface">
      <div className="flex items-center justify-between border-b border-line px-3 py-2.5 shrink-0">
        <span className="text-[13.5px] font-semibold text-ink">工作区项目</span>
        <div className="flex items-center gap-0.5">
          <button
            type="button"
            onClick={() => setSortBy((s) => (s === "recent" ? "name" : "recent"))}
            title={sortBy === "recent" ? "当前按最近修改排序（点击切为名称排序）" : "当前按名称排序（点击切为最近修改）"}
            data-project-sort="true"
            className="inline-flex size-7 items-center justify-center rounded-md text-ink-muted hover:bg-subtle hover:text-ink cursor-pointer"
          >
            {sortBy === "recent" ? <Clock className="size-3.5" /> : <ArrowDownAZ className="size-3.5" />}
          </button>
          <button
            type="button"
            onClick={() => void refreshProjects()}
            title="刷新项目列表"
            className="inline-flex size-7 items-center justify-center rounded-md text-ink-muted hover:bg-subtle hover:text-ink cursor-pointer"
          >
            <RefreshCw className={cn("size-3.5", loading ? "animate-spin" : "")} />
          </button>
        </div>
      </div>

      <div className="p-2.5 pb-2 shrink-0 flex flex-col gap-1.5">
        <Input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          leadingIcon={<Search className="size-3.5" />}
          placeholder="搜索烤肉项目..."
          clearable
          onClear={() => setQuery("")}
        />
        <div className="flex flex-wrap items-center gap-1 px-0.5">
          {(
            [
              { key: "all", label: `全部 ${projects.length}` },
              { key: "pending", label: "待成片" },
              { key: "burned", label: burnedCount > 0 ? `已硬压 ${burnedCount}` : "已硬压" },
            ] as const
          ).map((f) => (
            <button
              key={f.key}
              type="button"
              onClick={() => setStatusFilter(f.key)}
              className={cn(
                "shrink-0 whitespace-nowrap rounded-md px-1.5 py-0.5 text-[10.5px] transition-colors cursor-pointer",
                statusFilter === f.key
                  ? "bg-accent-soft text-accent-ink font-medium"
                  : "text-ink-subtle hover:bg-subtle hover:text-ink"
              )}
            >
              {f.label}
            </button>
          ))}
        </div>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto px-2 pb-3 space-y-1">
        {filtered.length === 0 ? (
          <div className="py-10 text-center text-xs text-ink-subtle">
            {projects.length === 0 ? "工作区暂无符合规范的烤肉项目" : "当前筛选条件下没有匹配项目"}
          </div>
        ) : (
          filtered.map((p) => {
            const active = selectedProject?.path === p.path;
            const burned = hasBurnedOutput(p);
            const mainVid = p.artifacts?.videos?.[0];
            const vidMeta = mainVid
              ? `${mainVid.ext.replace(".", "").toUpperCase()}${mainVid.size ? ` · ${formatFileSize(mainVid.size)}` : ""}`
              : "";
            const menuOpen = openMenuPath === p.path;

            return (
              <div
                key={p.path}
                onContextMenu={(e) => {
                  e.preventDefault();
                  setOpenMenuPath(p.path);
                }}
                className={cn(
                  "group relative rounded-xl transition-colors",
                  active ? "bg-accent-soft text-accent-ink" : "hover:bg-subtle/75 text-ink"
                )}
              >
                {active ? <span className="absolute left-0.5 top-2.5 bottom-2.5 w-[3px] rounded-full bg-accent" /> : null}

                <button
                  type="button"
                  onClick={() => handleSelectProject(p)}
                  className="flex w-full flex-col gap-1.5 px-3 py-2.5 pr-8 text-left cursor-pointer select-none"
                >
                  <div className={cn("truncate text-[13px]", active ? "font-semibold" : "font-medium")}>
                    {p.name}
                  </div>
                  <div className="flex items-center justify-between gap-1">
                    <div className="flex flex-wrap gap-1">
                      {burned ? <Badge tone="ok" className="text-[10px] px-1.5 py-0">已硬压</Badge> : null}
                      {p.badges?.has_ass ? <Badge tone={burned ? "neutral" : "ok"} className="text-[10px] px-1.5 py-0">ASS</Badge> : null}
                      {p.badges?.has_beautified ? <Badge tone="neutral" className="text-[10px] px-1.5 py-0">字幕</Badge> : null}
                      {!p.badges?.has_beautified && p.badges?.has_asr ? (
                        <Badge tone="warn" className="text-[10px] px-1.5 py-0">ASR 只读</Badge>
                      ) : null}
                      {p.badges?.has_glossary ? <Badge tone="neutral" className="text-[10px] px-1.5 py-0">词表</Badge> : null}
                    </div>
                  </div>
                  <div className="flex items-center justify-between gap-2 text-[10.5px] text-ink-subtle font-mono">
                    <span className="truncate">{vidMeta || "纯字幕项目"}</span>
                    {p.modified_at ? <span className="shrink-0">{p.modified_at.slice(5, 10)}</span> : null}
                  </div>
                </button>

                {/* Quick Context Actions Menu (also triggered by Right-Click on the project card) */}
                <PopoverPrimitive.Root
                  open={menuOpen}
                  onOpenChange={(open) => setOpenMenuPath(open ? p.path : "")}
                >
                  <PopoverPrimitive.Trigger asChild>
                    <button
                      type="button"
                      data-project-menu-btn="true"
                      title="项目快捷操作（也可右键点击项目卡片）"
                      onClick={(e) => {
                        e.stopPropagation();
                        setOpenMenuPath(menuOpen ? "" : p.path);
                      }}
                      className={cn(
                        "absolute right-1.5 top-2 inline-flex size-6 items-center justify-center rounded-md text-ink-subtle hover:bg-surface/80 hover:text-ink transition-opacity cursor-pointer",
                        menuOpen ? "opacity-100 bg-surface/80 text-ink" : "opacity-0 group-hover:opacity-100 focus:opacity-100"
                      )}
                    >
                      <MoreHorizontal className="size-3.5" />
                    </button>
                  </PopoverPrimitive.Trigger>
                  <PopoverPrimitive.Portal>
                    <PopoverPrimitive.Content
                      align="end"
                      sideOffset={4}
                      className="sf-popover-content z-50 w-44 rounded-xl bg-elevated p-1.5 text-ink shadow-[var(--shadow-popover)] space-y-0.5 outline-none"
                    >
                      <button
                        type="button"
                        disabled={!p.artifacts?.ass_files?.length}
                        onClick={() => void quickAction(p, "aegisub")}
                        className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-xs outline-none hover:bg-subtle focus-visible:bg-subtle disabled:opacity-40 cursor-pointer"
                      >
                        <Sparkles className="size-3.5 text-accent" />
                        <span>在 Aegisub 中打开</span>
                      </button>
                      <button
                        type="button"
                        disabled={!p.primary_video && !p.artifacts?.videos?.length}
                        onClick={() => void quickAction(p, "player")}
                        className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-xs outline-none hover:bg-subtle focus-visible:bg-subtle disabled:opacity-40 cursor-pointer"
                      >
                        <Play className="size-3.5 text-ink-subtle" />
                        <span>外部播放器打开</span>
                      </button>
                      <button
                        type="button"
                        onClick={() => void quickAction(p, "explorer")}
                        className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-xs outline-none hover:bg-subtle focus-visible:bg-subtle cursor-pointer"
                      >
                        <FolderOpen className="size-3.5 text-ink-subtle" />
                        <span>在资源管理器高亮</span>
                      </button>
                      <button
                        type="button"
                        disabled={!p.primary_beautified}
                        onClick={() => void quickAction(p, "proofread")}
                        className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-xs outline-none hover:bg-subtle focus-visible:bg-subtle disabled:opacity-40 cursor-pointer"
                      >
                        <FileCheck2 className="size-3.5 text-ink-subtle" />
                        <span>提交独立校对</span>
                      </button>
                      <button
                        type="button"
                        disabled={!p.primary_video || !p.artifacts?.ass_files?.length}
                        onClick={() => void quickAction(p, "burn")}
                        className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-xs outline-none hover:bg-subtle focus-visible:bg-subtle disabled:opacity-40 cursor-pointer"
                      >
                        <Film className="size-3.5 text-ink-subtle" />
                        <span>提交字幕硬压</span>
                      </button>
                    </PopoverPrimitive.Content>
                  </PopoverPrimitive.Portal>
                </PopoverPrimitive.Root>
              </div>
            );
          })
        )}
      </div>
    </div>
  );
}
