import * as React from "react";
import {
  Cpu,
  Download,
  FileCode2,
  Palette,
  Search,
  Sliders,
  SlidersHorizontal,
  Sparkles,
  Subtitles,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { invokeSettingsSaver } from "@/lib/settingsSaveBus";
import { SETTINGS_SEARCH_INDEX } from "@/lib/settingsIndex";
import type { EnvFieldSchema, SettingsSection } from "@/lib/types";
import { cn } from "@/lib/utils";
import { useWorkbenchStore } from "@/stores/useWorkbenchStore";
import { EnvironmentSection } from "./settings/EnvironmentSection";

const AppearanceSection = React.lazy(() =>
  import("./settings/AppearanceSection").then((m) => ({ default: m.AppearanceSection }))
);
const AssStudioSection = React.lazy(() =>
  import("./settings/AssStudioSection").then((m) => ({ default: m.AssStudioSection }))
);
const CommonSettingsSection = React.lazy(() =>
  import("./settings/CommonSettingsSection").then((m) => ({ default: m.CommonSettingsSection }))
);
const ConfigFilesSection = React.lazy(() =>
  import("./settings/ConfigFilesSection").then((m) => ({ default: m.ConfigFilesSection }))
);
const DownloadBurnSection = React.lazy(() =>
  import("./settings/DownloadBurnSection").then((m) => ({ default: m.DownloadBurnSection }))
);
const EnvParamsSection = React.lazy(() =>
  import("./settings/EnvParamsSection").then((m) => ({ default: m.EnvParamsSection }))
);

type NormalizedSection = Exclude<SettingsSection, "advanced">;

interface NavItem {
  key: NormalizedSection;
  label: string;
  subtitle: string;
  icon: typeof Cpu;
}

const NAV_GROUPS: { group: string; items: NavItem[] }[] = [
  {
    group: "工作台与引擎",
    items: [
      { key: "env", label: "环境与更新", subtitle: "工作目录、ASR/MFA、AI 引擎与外部工具", icon: Cpu },
      { key: "download", label: "下载与压制", subtitle: "下载代理、cookies 与硬压编码", icon: Download },
      { key: "common", label: "常用设置", subtitle: "语音识别、翻译与字幕导出选项", icon: Sliders },
    ],
  },
  {
    group: "视觉与排版",
    items: [
      { key: "styles", label: "字幕样式", subtitle: "16:9 预览与 template.ass 样式", icon: Subtitles },
      { key: "appearance", label: "外观与字体", subtitle: "主题、强调色、字体与缩放", icon: Palette },
    ],
  },
  {
    group: "高级与配置文件",
    items: [
      { key: "env_all", label: "全部 .env 参数", subtitle: "全量参数表单与原始文本编辑", icon: SlidersHorizontal },
      { key: "config_files", label: "提示词与配置文件", subtitle: "providers.json / cookies.txt 与提示词", icon: FileCode2 },
    ],
  },
];

const ALL_ITEMS = NAV_GROUPS.flatMap((g) => g.items);

export function SettingsPage() {
  const api = useWorkbenchStore((s) => s.api);
  const rawSection = useWorkbenchStore((s) => s.settingsSection);
  const settingsDirty = useWorkbenchStore((s) => s.settingsDirty);
  const setSettingsDirty = useWorkbenchStore((s) => s.setSettingsDirty);
  const openSettingsSection = useWorkbenchStore((s) => s.openSettingsSection);
  const setOnboardingOpen = useWorkbenchStore((s) => s.setOnboardingOpen);
  const requestUnsavedGuard = useWorkbenchStore((s) => s.requestUnsavedGuard);

  const [globalQuery, setGlobalQuery] = React.useState("");
  const [envFieldsIndex, setEnvFieldsIndex] = React.useState<{ group: string; field: EnvFieldSchema }[]>([]);
  const searchInputRef = React.useRef<HTMLInputElement | null>(null);

  const section: NormalizedSection = rawSection === "advanced" ? "env_all" : rawSection;
  const activeMeta = ALL_ITEMS.find((i) => i.key === section) || ALL_ITEMS[0];
  const isFullHeight = section === "env_all" || section === "config_files";

  // Preload lightweight .env schema index during idle time (or immediately when searching)
  React.useEffect(() => {
    if (!api || envFieldsIndex.length > 0) return;
    let cancelled = false;
    const loadIndex = () => {
      void api
        .getEnvConfig()
        .then((res) => {
          if (cancelled) return;
          const flat: { group: string; field: EnvFieldSchema }[] = [];
          for (const g of res.groups || []) {
            for (const f of g.fields || []) {
              flat.push({ group: g.title, field: f });
            }
          }
          setEnvFieldsIndex(flat);
        })
        .catch(() => {});
    };
    if (globalQuery.trim()) {
      loadIndex();
      return () => {
        cancelled = true;
      };
    }
    const timer = window.setTimeout(loadIndex, 350);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [api, envFieldsIndex.length, globalQuery]);

  // Ctrl+F focuses global settings search when on Settings page (unless inside CodeMirror)
  React.useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "f") {
        if (useWorkbenchStore.getState().activeTab !== "settings") return;
        const el = document.activeElement as HTMLElement | null;
        if (el?.closest(".cm-editor")) return;
        e.preventDefault();
        searchInputRef.current?.focus();
        searchInputRef.current?.select();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const handleNavigate = (
    nextSec: NormalizedSection,
    opts?: { envSearch?: string; cfgKey?: string }
  ) => {
    const isSame = nextSec === section && !opts?.envSearch && !opts?.cfgKey;
    if (isSame) return;
    if (settingsDirty && nextSec !== section) {
      requestUnsavedGuard({
        title: "切换设置分区前是否保存？",
        description: "当前设置分区存在尚未保存的修改（也可直接按 Ctrl+S 快速保存）。",
        saveLabel: "保存并切换",
        discardLabel: "放弃并切换",
        onSave: () => invokeSettingsSaver(),
        onDiscard: () => {
          setSettingsDirty(false);
          openSettingsSection(nextSec, opts);
        },
      });
      return;
    }
    openSettingsSection(nextSec, opts);
  };

  const q = globalQuery.trim().toLowerCase();

  const matchedUiEntries = React.useMemo(() => {
    if (!q) return [];
    return SETTINGS_SEARCH_INDEX.filter((item) => {
      const hay = `${item.title} ${item.description} ${item.sectionLabel} ${item.keywords.join(" ")}`.toLowerCase();
      return hay.includes(q);
    }).slice(0, 8);
  }, [q]);

  const matchedEnvFields = React.useMemo(() => {
    if (!q) return [];
    return envFieldsIndex
      .filter(({ group, field }) => {
        const hay = `${field.key} ${field.label || ""} ${field.description || ""} ${group}`.toLowerCase();
        return hay.includes(q);
      })
      .slice(0, 14);
  }, [q, envFieldsIndex]);

  return (
    <div className="flex h-full min-h-0 overflow-hidden">
      {/* Linear / Obsidian-style Left Settings Sidebar */}
      <aside className="flex w-[208px] shrink-0 flex-col border-r border-line bg-canvas/60 overflow-hidden">
        <div className="flex flex-col gap-2.5 border-b border-line px-3.5 py-3.5 shrink-0">
          <div className="flex items-center justify-between">
            <h1 className="text-[16px] font-bold tracking-tight text-ink">设置</h1>
            <kbd className="rounded border border-line bg-subtle px-1.5 py-0 font-mono text-[10px] text-ink-subtle">
              Ctrl+F
            </kbd>
          </div>
          <Input
            ref={searchInputRef}
            data-settings-global-search="true"
            value={globalQuery}
            onChange={(e) => setGlobalQuery(e.target.value)}
            leadingIcon={<Search className="size-3.5" />}
            placeholder="搜索全部设置与 .env..."
            clearable
            onClear={() => setGlobalQuery("")}
          />
        </div>

        {/* Either Instant Cross-Section Search Results or Categorized Sidebar Nav */}
        <div className="min-h-0 flex-1 overflow-y-auto px-2.5 py-3 space-y-4">
          {q ? (
            <div data-settings-search-results="true" className="space-y-3">
              {matchedUiEntries.length > 0 ? (
                <div className="space-y-1">
                  <div className="px-2 text-[10.5px] font-semibold uppercase tracking-wider text-ink-subtle">
                    界面设置项 · {matchedUiEntries.length}
                  </div>
                  {matchedUiEntries.map((item) => (
                    <button
                      key={item.id}
                      type="button"
                      onClick={() => {
                        handleNavigate(item.section, {
                          envSearch: item.envSearch,
                          cfgKey: item.cfgKey,
                        });
                        setGlobalQuery("");
                      }}
                      className="flex w-full flex-col gap-0.5 rounded-lg px-2.5 py-2 text-left hover:bg-accent-soft/70 transition-colors cursor-pointer"
                    >
                      <span className="text-[12.5px] font-medium text-ink leading-snug">{item.title}</span>
                      <span className="text-[11px] text-ink-muted line-clamp-1">{item.sectionLabel}</span>
                    </button>
                  ))}
                </div>
              ) : null}

              {matchedEnvFields.length > 0 ? (
                <div className="space-y-1">
                  <div className="px-2 text-[10.5px] font-semibold uppercase tracking-wider text-ink-subtle">
                    .env 参数 · {matchedEnvFields.length}
                  </div>
                  {matchedEnvFields.map(({ field, group }) => (
                    <button
                      key={field.key}
                      type="button"
                      onClick={() => {
                        handleNavigate("env_all", { envSearch: field.key });
                        setGlobalQuery("");
                      }}
                      className="flex w-full flex-col gap-0.5 rounded-lg px-2.5 py-1.5 text-left hover:bg-accent-soft/70 transition-colors cursor-pointer"
                    >
                      <span className="truncate font-mono text-[11.5px] font-medium text-accent-ink">
                        {field.key}
                      </span>
                      <span className="truncate text-[11px] text-ink-muted">
                        {field.label && field.label !== field.key ? field.label : group}
                      </span>
                    </button>
                  ))}
                </div>
              ) : null}

              {matchedUiEntries.length === 0 && matchedEnvFields.length === 0 ? (
                <div className="py-8 text-center text-xs text-ink-subtle">
                  未找到包含「{globalQuery}」的设置项
                </div>
              ) : null}
            </div>
          ) : (
            NAV_GROUPS.map((grp) => (
              <div key={grp.group} className="space-y-1">
                <div className="px-2.5 pb-0.5 text-[10.5px] font-semibold uppercase tracking-wider text-ink-subtle">
                  {grp.group}
                </div>
                {grp.items.map((item) => {
                  const Icon = item.icon;
                  const active = item.key === section;
                  return (
                    <button
                      key={item.key}
                      type="button"
                      role="tab"
                      aria-selected={active}
                      data-settings-nav={item.key}
                      onClick={() => handleNavigate(item.key)}
                      className={cn(
                        "relative flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-[13px] transition-colors cursor-pointer select-none",
                        active
                          ? "bg-surface text-accent-ink font-semibold shadow-[0_1px_2px_rgba(15,23,42,0.06),0_0_0_1px_var(--line)]"
                          : "text-ink-muted hover:bg-subtle/75 hover:text-ink"
                      )}
                    >
                      {active ? (
                        <span className="absolute left-0.5 top-2 bottom-2 w-[3px] rounded-full bg-accent" />
                      ) : null}
                      <Icon className={cn("size-4 shrink-0", active ? "text-accent" : "text-ink-subtle")} />
                      <span className="flex-1 truncate text-left">{item.label}</span>
                      {active && settingsDirty ? (
                        <span className="size-1.5 rounded-full bg-warn shrink-0" title="有未保存修改" />
                      ) : null}
                    </button>
                  );
                })}
              </div>
            ))
          )}
        </div>
      </aside>

      {/* Main Content Pane */}
      <div className="flex min-w-0 flex-1 flex-col overflow-hidden bg-canvas/30">
        <div className="flex items-center justify-between gap-3 border-b border-line bg-surface/60 px-6 py-3.5 shrink-0">
          <div className="min-w-0">
            <div className="flex items-center gap-2.5">
              <h2 className="text-[16px] font-bold tracking-tight text-ink">{activeMeta.label}</h2>
              {settingsDirty ? (
                <Badge tone="warn" dot>
                  有未保存修改 · Ctrl+S 保存
                </Badge>
              ) : null}
            </div>
            <p className="mt-0.5 truncate text-xs text-ink-muted">{activeMeta.subtitle}</p>
          </div>
          <Button
            variant="outline"
            size="xs"
            className="shrink-0"
            onClick={() => setOnboardingOpen(true)}
            title="重新打开首次 3 步快速上手向导"
          >
            <Sparkles className="size-3.5 text-accent" />
            新手向导
          </Button>
        </div>

        <div
          className={
            isFullHeight
              ? "@container min-h-0 flex-1 overflow-hidden px-5 py-4"
              : "@container min-h-0 flex-1 overflow-y-auto px-5 py-5"
          }
        >
          <div
            key={section}
            className={
              isFullHeight
                ? "sf-tab-enter mx-auto h-full w-full max-w-[1080px]"
                : section === "styles"
                  ? "sf-tab-enter mx-auto w-full max-w-[1080px]"
                  : "sf-tab-enter mx-auto w-full max-w-[980px]"
            }
          >
            {section === "env" ? <EnvironmentSection /> : null}
            <React.Suspense
              fallback={
                <div className="py-12 text-center text-xs text-ink-subtle">正在加载设置分区...</div>
              }
            >
              {section === "download" ? <DownloadBurnSection /> : null}
              {section === "common" ? <CommonSettingsSection /> : null}
              {section === "styles" ? <AssStudioSection /> : null}
              {section === "appearance" ? <AppearanceSection /> : null}
              {section === "env_all" ? <EnvParamsSection /> : null}
              {section === "config_files" ? <ConfigFilesSection /> : null}
            </React.Suspense>
          </div>
        </div>
      </div>
    </div>
  );
}
