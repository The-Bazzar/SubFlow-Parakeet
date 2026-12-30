import * as React from "react";
import { Columns2, FolderOpen, RotateCcw, Save } from "lucide-react";
import { toast } from "sonner";
import { CodeMirrorEditor } from "@/components/editor/CodeMirrorEditor";
import { FloatingSaveBar } from "@/components/settings/FloatingSaveBar";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { getPlatform } from "@/lib/platform";
import { registerSettingsSaver } from "@/lib/settingsSaveBus";
import type { ConfigFileContent, ConfigFileEntry } from "@/lib/types";
import { cn } from "@/lib/utils";
import { useWorkbenchStore } from "@/stores/useWorkbenchStore";

export function ConfigFilesSection() {
  const api = useWorkbenchStore((s) => s.api);
  const pendingCfgFileKey = useWorkbenchStore((s) => s.pendingCfgFileKey);
  const clearPendingAdvNav = useWorkbenchStore((s) => s.clearPendingAdvNav);
  const setSettingsDirty = useWorkbenchStore((s) => s.setSettingsDirty);
  const requestUnsavedGuard = useWorkbenchStore((s) => s.requestUnsavedGuard);

  const [cfgFiles, setCfgFiles] = React.useState<ConfigFileEntry[]>([]);
  const [activeCfgKey, setActiveCfgKey] = React.useState("");
  const [activeCfg, setActiveCfg] = React.useState<ConfigFileContent | null>(null);
  const [cfgDraft, setCfgDraft] = React.useState("");
  const [showExample, setShowExample] = React.useState(false);
  const [saving, setSaving] = React.useState(false);

  const cfgDirty = Boolean(activeCfg && cfgDraft !== (activeCfg.content || ""));

  React.useEffect(() => {
    setSettingsDirty(cfgDirty);
    return () => setSettingsDirty(false);
  }, [cfgDirty, setSettingsDirty]);

  const openFile = React.useCallback(
    async (key: string) => {
      if (!api || !key) return;
      setActiveCfgKey(key);
      const doc = await api.readConfigFile(key);
      setActiveCfg(doc);
      setCfgDraft(doc.content || "");
      if (!doc.example_content) {
        setShowExample(false);
      } else if (!doc.exists) {
        setShowExample(true);
      }
    },
    [api]
  );

  const loadFiles = React.useCallback(
    async (preferKey?: string) => {
      if (!api) return;
      const res = await api.listConfigFiles();
      const list = res.files || [];
      setCfgFiles(list);
      const target = preferKey || activeCfgKey || list[0]?.key;
      if (target) await openFile(target);
    },
    [api, activeCfgKey, openFile]
  );

  React.useEffect(() => {
    if (pendingCfgFileKey) {
      void loadFiles(pendingCfgFileKey);
      clearPendingAdvNav();
    } else if (cfgFiles.length === 0) {
      void loadFiles();
    }
  }, [pendingCfgFileKey, cfgFiles.length, clearPendingAdvNav, loadFiles]);

  const saveCfg = React.useCallback(async (): Promise<boolean> => {
    if (!api || !activeCfgKey) return false;
    setSaving(true);
    try {
      const res = await api.writeConfigFile(activeCfgKey, cfgDraft);
      setActiveCfg(res);
      setCfgDraft(res.content || "");
      toast.success(`已保存 ${res.filename}`);
      void api.listConfigFiles().then((r) => setCfgFiles(r.files || []));
      return true;
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
      return false;
    } finally {
      setSaving(false);
    }
  }, [api, activeCfgKey, cfgDraft]);

  React.useEffect(() => registerSettingsSaver(saveCfg), [saveCfg]);

  const requestSelectFile = (key: string) => {
    if (key === activeCfgKey) return;
    if (cfgDirty) {
      requestUnsavedGuard({
        title: "切换配置文件前是否保存？",
        description: `当前编辑的「${activeCfg?.filename || ""}」有未保存修改。`,
        saveLabel: "保存并切换",
        discardLabel: "放弃并切换",
        onSave: saveCfg,
        onDiscard: () => void openFile(key),
      });
      return;
    }
    void openFile(key);
  };

  const resetCfg = async () => {
    if (!api || !activeCfgKey) return;
    try {
      const res = await api.resetConfigFile(activeCfgKey);
      setActiveCfg(res);
      setCfgDraft(res.content || "");
      toast.success(`已将 ${res.filename} 恢复为默认示例`);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    }
  };

  const cfgLang: "json" | "markdown" | "text" = activeCfg?.filename?.endsWith(".json")
    ? "json"
    : activeCfg?.filename?.endsWith(".md")
      ? "markdown"
      : "text";

  return (
    <div className="flex h-full min-h-0 flex-col gap-3">
      <div className="flex min-h-0 flex-1 flex-col @[780px]:grid @[780px]:grid-cols-[210px_1fr] gap-3 overflow-hidden">
        {/* File List (compact horizontal strip when narrow, vertical sidebar when wide) */}
        <Card className="p-2 shrink-0 max-h-[126px] @[780px]:max-h-none @[780px]:min-h-0 overflow-y-auto flex flex-wrap @[780px]:flex-col gap-1">
          {cfgFiles.map((f) => {
            const active = f.key === activeCfgKey;
            return (
              <button
                key={f.key}
                type="button"
                onClick={() => requestSelectFile(f.key)}
                title={`${f.filename} · ${f.label}`}
                className={cn(
                  "flex @[780px]:w-full flex-col gap-0.5 rounded-lg px-2.5 py-1.5 @[780px]:py-2 text-left transition-colors cursor-pointer",
                  active ? "bg-accent-soft text-accent-ink" : "hover:bg-subtle text-ink"
                )}
              >
                <div className="flex items-center gap-1.5 font-mono text-xs font-medium truncate">
                  <span className={cn("size-1.5 rounded-full shrink-0", f.exists ? "bg-ok" : "bg-ink-subtle/40")} />
                  <span className="truncate">{f.filename}</span>
                </div>
                <span className="hidden @[780px]:block text-[11.5px] text-ink-muted truncate">{f.label}</span>
              </button>
            );
          })}
        </Card>

        {/* CodeMirror Split Editor */}
        <Card className="p-3.5 flex min-h-0 flex-1 flex-col gap-2.5 overflow-hidden">
          <div className="flex flex-wrap items-center justify-between gap-2 shrink-0">
            <div className="min-w-[160px] flex-1">
              <div className="truncate text-[14px] font-semibold text-ink">
                {activeCfg?.filename || "选择左侧配置文件"}{" "}
                {activeCfg?.label ? `· ${activeCfg.label}` : ""}
              </div>
              <div className="truncate font-mono text-[11px] text-ink-subtle" title={activeCfg?.path || ""}>
                {activeCfg?.path || ""}
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-1.5 shrink-0">
              <Button
                variant="ghost"
                size="iconSm"
                aria-label="在资源管理器中定位"
                title="在资源管理器中定位"
                onClick={() => activeCfg?.path && void getPlatform().openInExplorer(activeCfg.path)}
              >
                <FolderOpen className="size-3.5" />
              </Button>
              <Button
                variant={showExample ? "tonal" : "outline"}
                size="xs"
                disabled={!activeCfg?.example_content}
                onClick={() => setShowExample((s) => !s)}
              >
                <Columns2 className="size-3.5" />
                对照示例
              </Button>
              <Button
                variant="outline"
                size="xs"
                disabled={!activeCfg?.can_reset}
                onClick={() => void resetCfg()}
              >
                <RotateCcw className="size-3.5" />
                恢复默认
              </Button>
              <Button variant="primary" size="xs" disabled={saving || !cfgDirty} onClick={() => void saveCfg()}>
                <Save className="size-3.5" />
                {cfgDirty ? "保存文件 *" : "已保存"}
              </Button>
            </div>
          </div>

          {activeCfg && !activeCfg.exists ? (
            <div className="flex items-center justify-between gap-3 rounded-lg border border-accent/25 bg-accent-soft/45 px-3 py-2 text-xs text-accent-ink shrink-0">
              <span className="min-w-0 flex-1">
                本地尚无 <code className="font-mono font-semibold">{activeCfg.filename}</code>
                （运行期间自动回退内置默认模板）。点击右侧可一键生成本地可编辑副本。
              </span>
              {activeCfg.can_reset ? (
                <Button variant="tonal" size="xs" className="shrink-0" onClick={() => void resetCfg()}>
                  从示例一键创建
                </Button>
              ) : null}
            </div>
          ) : null}

          <div
            className={cn(
              "grid min-h-0 flex-1 gap-2.5 overflow-hidden",
              showExample ? "grid-cols-1 grid-rows-2 @[760px]:grid-rows-1 @[760px]:grid-cols-2" : "grid-cols-1"
            )}
          >
            <CodeMirrorEditor value={cfgDraft} onChange={setCfgDraft} language={cfgLang} />
            {showExample ? (
              <CodeMirrorEditor
                value={activeCfg?.example_content || ""}
                language={cfgLang}
                readOnly
              />
            ) : null}
          </div>
        </Card>
      </div>

      <FloatingSaveBar
        visible={cfgDirty}
        saving={saving}
        message={`文件 ${activeCfg?.filename || ""} 有未保存修改`}
        onDiscard={() => setCfgDraft(activeCfg?.content || "")}
        onSave={() => void saveCfg()}
      />
    </div>
  );
}
