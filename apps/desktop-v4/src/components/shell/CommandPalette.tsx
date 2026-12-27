import { Command } from "cmdk";
import {
  ArrowLeftRight,
  Clapperboard,
  FolderOpen,
  Palette,
  PlayCircle,
  RefreshCw,
  Search,
  Settings,
  Sliders,
  Sparkles,
  SunMoon,
  Type,
  Wand2,
  Wrench,
} from "lucide-react";
import { Dialog, DialogContent, DialogTitle } from "@/components/ui/dialog";
import { useMonitorStore } from "@/stores/useMonitorStore";
import { useWorkbenchStore } from "@/stores/useWorkbenchStore";

export function CommandPalette() {
  const open = useWorkbenchStore((s) => s.commandOpen);
  const setOpen = useWorkbenchStore((s) => s.setCommandOpen);
  const setTab = useWorkbenchStore((s) => s.setTab);
  const openSettingsSection = useWorkbenchStore((s) => s.openSettingsSection);
  const openHarnessWizard = useWorkbenchStore((s) => s.openHarnessWizard);
  const setOnboardingOpen = useWorkbenchStore((s) => s.setOnboardingOpen);
  const cycleTheme = useWorkbenchStore((s) => s.cycleTheme);
  const refreshHealth = useWorkbenchStore((s) => s.refreshHealth);
  const pickWorkspaceDir = useWorkbenchStore((s) => s.pickWorkspaceDir);
  const requestUnsavedGuard = useWorkbenchStore((s) => s.requestUnsavedGuard);
  const projects = useWorkbenchStore((s) => s.projects);
  const openProject = useMonitorStore((s) => s.openProject);

  const run = (fn: () => void) => {
    setOpen(false);
    fn();
  };

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent hideClose className="max-w-xl p-0 overflow-hidden">
        <DialogTitle className="sr-only">全局命令面板</DialogTitle>
        <Command className="flex flex-col bg-elevated text-ink">
          <div className="flex items-center gap-2 border-b border-line px-3.5 py-2.5">
            <Search className="size-4 text-ink-subtle shrink-0" />
            <Command.Input
              placeholder="输入命令、页面、设置分区或项目名称..."
              className="flex-1 bg-transparent text-[13.5px] text-ink placeholder:text-ink-subtle outline-none"
              autoFocus
            />
            <kbd className="rounded bg-subtle px-1.5 py-0.5 font-mono text-[10px] text-ink-muted border border-line">
              ESC
            </kbd>
          </div>

          <Command.List className="max-h-84 overflow-y-auto p-2 space-y-2">
            <Command.Empty className="py-8 text-center text-xs text-ink-subtle">
              没有找到匹配的命令或项目
            </Command.Empty>

            <Command.Group heading="导航工作区" className="[&_[cmdk-group-heading]]:px-2 [&_[cmdk-group-heading]]:py-1 [&_[cmdk-group-heading]]:text-[11px] [&_[cmdk-group-heading]]:font-semibold [&_[cmdk-group-heading]]:text-ink-subtle">
              <Command.Item
                onSelect={() => run(() => setTab("deck"))}
                className="flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-[13px] cursor-pointer data-[selected=true]:bg-accent-soft data-[selected=true]:text-accent-ink"
              >
                <PlayCircle className="size-4" />
                <span className="flex-1">开始制作 · 任务台</span>
                <kbd className="font-mono text-[11px] text-ink-subtle">Ctrl+1</kbd>
              </Command.Item>
              <Command.Item
                onSelect={() => run(() => setTab("monitor"))}
                className="flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-[13px] cursor-pointer data-[selected=true]:bg-accent-soft data-[selected=true]:text-accent-ink"
              >
                <Clapperboard className="size-4" />
                <span className="flex-1">字幕审校 · 双语精校与外部工具联动</span>
                <kbd className="font-mono text-[11px] text-ink-subtle">Ctrl+2</kbd>
              </Command.Item>
              <Command.Item
                onSelect={() => run(() => setTab("modules"))}
                className="flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-[13px] cursor-pointer data-[selected=true]:bg-accent-soft data-[selected=true]:text-accent-ink"
              >
                <Wrench className="size-4" />
                <span className="flex-1">工具箱 · 独立环节执行</span>
                <kbd className="font-mono text-[11px] text-ink-subtle">Ctrl+3</kbd>
              </Command.Item>
              <Command.Item
                onSelect={() => run(() => openSettingsSection("env"))}
                className="flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-[13px] cursor-pointer data-[selected=true]:bg-accent-soft data-[selected=true]:text-accent-ink"
              >
                <Settings className="size-4" />
                <span className="flex-1">设置 · 环境与引擎更新</span>
                <kbd className="font-mono text-[11px] text-ink-subtle">Ctrl+4</kbd>
              </Command.Item>
            </Command.Group>

            <Command.Group heading="常用快捷操作" className="[&_[cmdk-group-heading]]:px-2 [&_[cmdk-group-heading]]:py-1 [&_[cmdk-group-heading]]:text-[11px] [&_[cmdk-group-heading]]:font-semibold [&_[cmdk-group-heading]]:text-ink-subtle">
              <Command.Item
                onSelect={() => run(() => setOnboardingOpen(true))}
                className="flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-[13px] cursor-pointer data-[selected=true]:bg-accent-soft data-[selected=true]:text-accent-ink"
              >
                <Sparkles className="size-4 text-accent" />
                <span>打开新手 3 步快速上手向导</span>
              </Command.Item>
              <Command.Item
                onSelect={() => run(() => openSettingsSection("env"))}
                className="flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-[13px] cursor-pointer data-[selected=true]:bg-accent-soft data-[selected=true]:text-accent-ink"
              >
                <ArrowLeftRight className="size-4" />
                <span>切换 AI Harness CLI 账号 / 查看配额与模型</span>
              </Command.Item>
              <Command.Item
                onSelect={() => run(() => openHarnessWizard())}
                className="flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-[13px] cursor-pointer data-[selected=true]:bg-accent-soft data-[selected=true]:text-accent-ink"
              >
                <Wand2 className="size-4" />
                <span>AI Harness CLI 安装与配置向导（agy / Codex / DeepSeek）</span>
              </Command.Item>
              <Command.Item
                onSelect={() => run(() => openSettingsSection("appearance"))}
                className="flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-[13px] cursor-pointer data-[selected=true]:bg-accent-soft data-[selected=true]:text-accent-ink"
              >
                <Type className="size-4" />
                <span>外观、缩放与双源字体设置</span>
              </Command.Item>
              <Command.Item
                onSelect={() => run(() => openSettingsSection("styles"))}
                className="flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-[13px] cursor-pointer data-[selected=true]:bg-accent-soft data-[selected=true]:text-accent-ink"
              >
                <Palette className="size-4" />
                <span>字幕样式工作室 (template.ass)</span>
              </Command.Item>
              <Command.Item
                onSelect={() => run(() => openSettingsSection("env_all"))}
                className="flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-[13px] cursor-pointer data-[selected=true]:bg-accent-soft data-[selected=true]:text-accent-ink"
              >
                <Sliders className="size-4" />
                <span>全部 .env 参数（差异标记与原始文本）</span>
              </Command.Item>
              <Command.Item
                onSelect={() => run(() => openSettingsSection("config_files"))}
                className="flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-[13px] cursor-pointer data-[selected=true]:bg-accent-soft data-[selected=true]:text-accent-ink"
              >
                <Sliders className="size-4" />
                <span>提示词与配置文件 (providers.json / cookies.txt)</span>
              </Command.Item>
              <Command.Item
                onSelect={() => run(() => void cycleTheme())}
                className="flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-[13px] cursor-pointer data-[selected=true]:bg-accent-soft data-[selected=true]:text-accent-ink"
              >
                <SunMoon className="size-4" />
                <span>切换外观模式（跟随系统 / 浅色 / 深色）</span>
              </Command.Item>
              <Command.Item
                onSelect={() => run(() => void pickWorkspaceDir())}
                className="flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-[13px] cursor-pointer data-[selected=true]:bg-accent-soft data-[selected=true]:text-accent-ink"
              >
                <FolderOpen className="size-4" />
                <span>切换工作区目录</span>
              </Command.Item>
              <Command.Item
                onSelect={() => run(() => void refreshHealth())}
                className="flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-[13px] cursor-pointer data-[selected=true]:bg-accent-soft data-[selected=true]:text-accent-ink"
              >
                <RefreshCw className="size-4" />
                <span>重新探测硬件与引擎环境</span>
              </Command.Item>
            </Command.Group>

            {projects.length > 0 ? (
              <Command.Group heading="快速打开烤肉项目" className="[&_[cmdk-group-heading]]:px-2 [&_[cmdk-group-heading]]:py-1 [&_[cmdk-group-heading]]:text-[11px] [&_[cmdk-group-heading]]:font-semibold [&_[cmdk-group-heading]]:text-ink-subtle">
                {projects.slice(0, 12).map((p) => (
                  <Command.Item
                    key={p.path}
                    onSelect={() =>
                      run(() => {
                        const mon = useMonitorStore.getState();
                        const dirtyCues = mon.dirtyCount();
                        const artDirty = mon.isArtifactDirty();
                        if (mon.selectedProject?.path !== p.path && (dirtyCues > 0 || artDirty)) {
                          setTab("monitor");
                          requestUnsavedGuard({
                            title: "切换项目前是否保存更改？",
                            description: `当前项目「${mon.selectedProject?.name || ""}」有未保存的编辑。`,
                            saveLabel: "保存并切换",
                            discardLabel: "放弃并切换",
                            onSave: async () => {
                              let ok = true;
                              if (dirtyCues > 0) ok = (await mon.saveSubtitles(true)) && ok;
                              if (ok && artDirty) ok = (await mon.saveArtifact()) && ok;
                              return ok;
                            },
                            onDiscard: () => void openProject(p),
                          });
                        } else {
                          setTab("monitor");
                          void openProject(p);
                        }
                      })
                    }
                    className="flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-[13px] cursor-pointer data-[selected=true]:bg-accent-soft data-[selected=true]:text-accent-ink"
                  >
                    <Sparkles className="size-3.5 text-accent shrink-0" />
                    <span className="truncate">{p.name}</span>
                  </Command.Item>
                ))}
              </Command.Group>
            ) : null}
          </Command.List>
        </Command>
      </DialogContent>
    </Dialog>
  );
}
