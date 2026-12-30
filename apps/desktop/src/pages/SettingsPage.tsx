import * as React from "react";
import { AnimatePresence, LayoutGroup, motion } from "framer-motion";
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
      { key: "appearance", label: "外观与材质", subtitle: "主题、液态玻璃材质、强调色、字体与缩放", icon: Palette },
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
  const settingsResetNonce = useWorkbenchStore((s) => s.settingsResetNonce);
  const navigateSettingsSection = useWorkbenchStore((s) => s.navigateSettingsSection);
  const setOnboardingOpen = useWorkbenchStore((s) => s.setOnboardingOpen);

  const [globalQuery, setGlobalQuery] = React.useState("");
  const [searchFocused, setSearchFocused] = React.useState(false);
  const [envFieldsIndex, setEnvFieldsIndex] = React.useState<{ group: string; field: EnvFieldSchema }[]>([]);
  const searchInputRef = React.useRef<HTMLInputElement | null>(null);
  const searchWrapRef = React.useRef<HTMLDivElement | null>(null);

  const section: NormalizedSection = rawSection === "advanced" ? "env_all" : rawSection;
  const activeMeta = ALL_ITEMS.find((i) => i.key === section) || ALL_ITEMS[0];
  const isFullHeight = section === "env_all" || section === "config_files";
  const isWideStudio = isFullHeight || section === "styles";

  // Dismiss instant search popover on outside pointer click
  React.useEffect(() => {
    if (!searchFocused && !globalQuery) return;
    const onPointerDown = (e: PointerEvent) => {
      if (searchWrapRef.current && !searchWrapRef.current.contains(e.target as Node)) {
        setSearchFocused(false);
      }
    };
    window.addEventListener("pointerdown", onPointerDown, true);
    return () => window.removeEventListener("pointerdown", onPointerDown, true);
  }, [searchFocused, globalQuery]);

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
        setSearchFocused(true);
        searchInputRef.current?.focus();
        searchInputRef.current?.select();
      } else if (e.key === "Escape" && searchFocused) {
        setSearchFocused(false);
        setGlobalQuery("");
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [searchFocused]);

  const handleNavigate = (
    nextSec: NormalizedSection,
    opts?: { envSearch?: string; cfgKey?: string }
  ) => {
    const isSame = nextSec === section && !opts?.envSearch && !opts?.cfgKey;
    if (isSame) return;
    navigateSettingsSection(nextSec, opts);
  };

  const q = globalQuery.trim().toLowerCase();
  const showSearchPopover = Boolean(q && searchFocused);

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
      .slice(0, 12);
  }, [q, envFieldsIndex]);

  return (
    <div className="flex h-full min-h-0 flex-col overflow-hidden">
      {/* Unified Single-Pane Studio Settings Header + Horizontal Liquid Glass Category Rail */}
      <div className="shrink-0 border-b border-line bg-surface/45 px-6 pt-4 pb-3">
        <div className="mx-auto flex w-full max-w-[1160px] flex-col gap-3">
          <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="min-w-0">
            <div className="flex items-center gap-2.5">
              <h1 className="text-[18px] font-semibold tracking-[-0.02em] text-ink">设置</h1>
              <span className="text-line-strong">/</span>
              <span className="text-[14px] font-medium text-ink-muted">{activeMeta.label}</span>
              {settingsDirty ? (
                <Badge tone="warn" dot>
                  未保存 · Ctrl+S
                </Badge>
              ) : null}
            </div>
            <p className="mt-0.5 truncate text-[12px] text-ink-subtle">{activeMeta.subtitle}</p>
          </div>

          <div className="flex items-center gap-2 shrink-0">
            {/* Global Settings Instant Search with Floating Liquid Glass Popover */}
            <div ref={searchWrapRef} className="relative w-64">
              <Input
                ref={searchInputRef}
                data-settings-global-search="true"
                value={globalQuery}
                onFocus={() => setSearchFocused(true)}
                onChange={(e) => {
                  setGlobalQuery(e.target.value);
                  setSearchFocused(true);
                }}
                leadingIcon={<Search className="size-3.5" />}
                placeholder="搜索设置项或 .env (Ctrl+F)"
                clearable
                onClear={() => setGlobalQuery("")}
              />

              <AnimatePresence>
                {showSearchPopover ? (
                  <motion.div
                    key="settings-search-popover"
                    data-settings-search-results="true"
                    initial={{ opacity: 0, y: -6, scale: 0.98 }}
                    animate={{ opacity: 1, y: 0, scale: 1 }}
                    exit={{ opacity: 0, y: -4, scale: 0.98 }}
                    transition={{ duration: 0.15, ease: [0.16, 1, 0.3, 1] }}
                    className="sf-glass-overlay absolute right-0 top-[calc(100%+6px)] z-40 max-h-[380px] w-[340px] overflow-y-auto rounded-2xl p-2 shadow-[var(--shadow-popover)] space-y-3"
                  >
                  {matchedUiEntries.length > 0 ? (
                    <div className="space-y-0.5">
                      <div className="px-2.5 py-1 text-[10.5px] font-semibold uppercase tracking-wider text-ink-subtle">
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
                            setSearchFocused(false);
                          }}
                          className="flex w-full flex-col gap-0.5 rounded-xl px-2.5 py-1.5 text-left hover:bg-accent-soft/70 transition-colors cursor-pointer"
                        >
                          <span className="text-[12.5px] font-medium text-ink leading-snug">{item.title}</span>
                          <span className="text-[11px] text-ink-muted line-clamp-1">{item.sectionLabel}</span>
                        </button>
                      ))}
                    </div>
                  ) : null}

                  {matchedEnvFields.length > 0 ? (
                    <div className="space-y-0.5">
                      <div className="px-2.5 py-1 text-[10.5px] font-semibold uppercase tracking-wider text-ink-subtle">
                        .env 参数 · {matchedEnvFields.length}
                      </div>
                      {matchedEnvFields.map(({ field, group }) => (
                        <button
                          key={field.key}
                          type="button"
                          onClick={() => {
                            handleNavigate("env_all", { envSearch: field.key });
                            setGlobalQuery("");
                            setSearchFocused(false);
                          }}
                          className="flex w-full flex-col gap-0.5 rounded-xl px-2.5 py-1.5 text-left hover:bg-accent-soft/70 transition-colors cursor-pointer"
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
                    <div className="py-6 text-center text-xs text-ink-subtle">
                      未找到包含「{globalQuery}」的设置项
                    </div>
                  ) : null}
                  </motion.div>
                ) : null}
              </AnimatePresence>
            </div>

            <Button
              variant="outline"
              size="xs"
              className="shrink-0 h-8"
              onClick={() => setOnboardingOpen(true)}
              title="重新打开首次 3 步快速上手向导"
            >
              <Sparkles className="size-3.5 text-accent" />
              新手向导
            </Button>
          </div>
        </div>

        {/* Horizontal Liquid Glass Category Tabs with Spring Sliding Pill */}
        <LayoutGroup id="settings-category-rail">
          <nav
            role="tablist"
            aria-label="设置分类"
            className="flex items-center gap-1 overflow-x-auto pb-0.5 -mb-0.5"
          >
            {NAV_GROUPS.map((grp, gIdx) => (
              <React.Fragment key={grp.group}>
                {gIdx > 0 ? <span className="mx-1 h-4 w-px shrink-0 bg-line-strong/65" /> : null}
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
                        "relative inline-flex h-8 shrink-0 items-center gap-1.5 rounded-full px-3 text-[12.5px] transition-colors duration-150 cursor-pointer select-none whitespace-nowrap outline-none focus-visible:ring-2 focus-visible:ring-accent/35",
                        active ? "font-semibold text-ink" : "font-medium text-ink-muted hover:text-ink"
                      )}
                    >
                      {active ? (
                        <motion.span
                          layoutId="sf-settings-tab-active"
                          transition={{ type: "spring", stiffness: 520, damping: 38 }}
                          className="sf-glass-pill pointer-events-none absolute inset-0 rounded-full"
                        />
                      ) : null}
                      <Icon className={cn("relative z-10 size-3.5 shrink-0", active ? "text-accent" : "text-ink-subtle")} />
                      <span className="relative z-10">{item.label}</span>
                      {active && settingsDirty ? (
                        <span className="relative z-10 size-1.5 rounded-full bg-warn shrink-0" title="有未保存修改" />
                      ) : null}
                    </button>
                  );
                })}
              </React.Fragment>
            ))}
          </nav>
        </LayoutGroup>
        </div>
      </div>

      {/* Generous Centered Reading & Widescreen Studio Content Pane */}
      <div
        className={
          isFullHeight
            ? "@container min-h-0 flex-1 overflow-hidden px-6 py-4"
            : "@container min-h-0 flex-1 overflow-y-auto px-6 py-5"
        }
      >
        <div
          key={`${section}-${settingsResetNonce}`}
          className={
            isFullHeight
              ? "sf-tab-enter mx-auto h-full w-full max-w-[1160px]"
              : isWideStudio
                ? "sf-tab-enter mx-auto w-full max-w-[1140px]"
                : "sf-tab-enter mx-auto w-full max-w-[820px]"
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
  );
}
