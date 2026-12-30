import * as React from "react";
import {
  ChevronDown,
  ChevronsDownUp,
  ChevronsUpDown,
  Code2,
  Filter,
  FolderOpen,
  RefreshCw,
  RotateCcw,
  Save,
  Search,
} from "lucide-react";
import { toast } from "sonner";
import { CodeMirrorEditor } from "@/components/editor/CodeMirrorEditor";
import { FloatingSaveBar } from "@/components/settings/FloatingSaveBar";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectGroup, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { getPlatform } from "@/lib/platform";
import { registerSettingsSaver } from "@/lib/settingsSaveBus";
import type { EnvFieldSchema, EnvGroupSchema } from "@/lib/types";
import { cn } from "@/lib/utils";
import { useWorkbenchStore } from "@/stores/useWorkbenchStore";

function normalizeDefaultCompare(f: EnvFieldSchema, rawVal: string): boolean {
  const trimmed = rawVal.trim();
  const def = (f.default ?? "").trim();
  // In .env files, blank/unset keys inherit built-in defaults rather than counting as custom overrides
  if (trimmed === "") return false;
  if (f.type === "boolean") {
    const a = ["1", "true", "yes", "on"].includes(trimmed.toLowerCase());
    const b = ["1", "true", "yes", "on"].includes(def.toLowerCase());
    return a !== b;
  }
  return trimmed !== def;
}

export function EnvParamsSection() {
  const api = useWorkbenchStore((s) => s.api);
  const settings = useWorkbenchStore((s) => s.settings);
  const refreshHealth = useWorkbenchStore((s) => s.refreshHealth);
  const pendingAdvSearch = useWorkbenchStore((s) => s.pendingAdvSearch);
  const clearPendingAdvNav = useWorkbenchStore((s) => s.clearPendingAdvNav);
  const setSettingsDirty = useWorkbenchStore((s) => s.setSettingsDirty);

  const [envGroups, setEnvGroups] = React.useState<EnvGroupSchema[]>([]);
  const [envValues, setEnvValues] = React.useState<Record<string, string>>({});
  const [savedEnvValues, setSavedEnvValues] = React.useState<Record<string, string>>({});
  const [envRaw, setEnvRaw] = React.useState("");
  const [savedEnvRaw, setSavedEnvRaw] = React.useState("");
  const [rawMode, setRawMode] = React.useState(false);
  const [envSearch, setEnvSearch] = React.useState("");
  const [onlyModified, setOnlyModified] = React.useState(false);
  const [expanded, setExpanded] = React.useState<Record<number, boolean>>({ 0: true });
  const [saving, setSaving] = React.useState(false);

  const loadEnv = React.useCallback(async () => {
    if (!api) return;
    const res = await api.getEnvConfig();
    setEnvGroups(res.groups || []);
    setEnvValues(res.values || {});
    setSavedEnvValues(res.values || {});
    setEnvRaw(res.raw_text || "");
    setSavedEnvRaw(res.raw_text || "");
  }, [api]);

  React.useEffect(() => {
    void loadEnv();
  }, [loadEnv]);

  React.useEffect(() => {
    if (pendingAdvSearch) {
      setRawMode(false);
      setOnlyModified(false);
      setEnvSearch(pendingAdvSearch);
      clearPendingAdvNav();
    }
  }, [pendingAdvSearch, clearPendingAdvNav]);

  const dirtyKeysCount = React.useMemo(() => {
    if (rawMode) return envRaw !== savedEnvRaw ? 1 : 0;
    const allKeys = new Set([...Object.keys(envValues), ...Object.keys(savedEnvValues)]);
    let n = 0;
    for (const k of allKeys) {
      if ((envValues[k] ?? "") !== (savedEnvValues[k] ?? "")) n++;
    }
    return n;
  }, [rawMode, envRaw, savedEnvRaw, envValues, savedEnvValues]);

  const envDirty = dirtyKeysCount > 0;

  React.useEffect(() => {
    setSettingsDirty(envDirty);
    return () => setSettingsDirty(false);
  }, [envDirty, setSettingsDirty]);

  const modifiedFromDefaultCount = React.useMemo(() => {
    let n = 0;
    for (const g of envGroups) {
      for (const f of g.fields || []) {
        const val = envValues[f.key] ?? f.default ?? "";
        if (normalizeDefaultCompare(f, val)) n++;
      }
    }
    return n;
  }, [envGroups, envValues]);

  const saveEnv = React.useCallback(async (): Promise<boolean> => {
    if (!api) return false;
    setSaving(true);
    try {
      const res = rawMode
        ? await api.saveEnvConfig({ raw_text: envRaw })
        : await api.saveEnvConfig({ updates: envValues });
      setEnvValues(res.values || {});
      setSavedEnvValues(res.values || {});
      setEnvRaw(res.raw_text || "");
      setSavedEnvRaw(res.raw_text || "");
      toast.success(".env 配置已保存");
      void refreshHealth();
      return true;
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
      return false;
    } finally {
      setSaving(false);
    }
  }, [api, rawMode, envRaw, envValues, refreshHealth]);

  React.useEffect(() => registerSettingsSaver(saveEnv), [saveEnv]);

  const discardChanges = () => {
    setEnvValues(savedEnvValues);
    setEnvRaw(savedEnvRaw);
  };

  const syncMissing = async () => {
    if (!api) return;
    const res = await api.syncMissingEnv();
    setEnvGroups(res.groups || []);
    setEnvValues(res.values || {});
    setSavedEnvValues(res.values || {});
    setEnvRaw(res.raw_text || "");
    setSavedEnvRaw(res.raw_text || "");
    toast.success("已补齐缺失的 .env 默认键");
    void refreshHealth();
  };

  const allExpanded = envGroups.length > 0 && envGroups.every((_, idx) => Boolean(expanded[idx]));
  const toggleAllGroups = () => {
    if (allExpanded) {
      setExpanded({});
    } else {
      const next: Record<number, boolean> = {};
      envGroups.forEach((_, idx) => {
        next[idx] = true;
      });
      setExpanded(next);
    }
  };

  const q = envSearch.trim().toLowerCase();

  return (
    <div className="flex h-full min-h-0 flex-col gap-3">
      {/* Toolbar */}
      <div className="flex flex-wrap items-center gap-2 shrink-0">
        <Input
          value={envSearch}
          onChange={(e) => setEnvSearch(e.target.value)}
          disabled={rawMode}
          leadingIcon={<Search className="size-3.5" />}
          placeholder="筛选 .env 键名或说明（如 API_KEY / MFA / FFMPEG / NVENC）..."
          clearable
          onClear={() => setEnvSearch("")}
          className="flex-1 min-w-[220px]"
        />
        {!rawMode ? (
          <>
            <Button
              variant={onlyModified ? "tonal" : "outline"}
              size="sm"
              onClick={() => setOnlyModified((v) => !v)}
              title="仅显示与默认模板不同的自定义配置（类似 VS Code @modified）"
            >
              <Filter className="size-3.5" />
              已自定义 {modifiedFromDefaultCount > 0 ? `(${modifiedFromDefaultCount})` : ""}
            </Button>
            <Button
              variant="outline"
              size="sm"
              onClick={toggleAllGroups}
              title={allExpanded ? "收起全部分组" : "展开全部分组"}
            >
              {allExpanded ? <ChevronsDownUp className="size-3.5" /> : <ChevronsUpDown className="size-3.5" />}
              {allExpanded ? "全收起" : "全展开"}
            </Button>
          </>
        ) : null}
        <Button variant="outline" size="sm" onClick={() => setRawMode((m) => !m)}>
          <Code2 className="size-3.5" />
          {rawMode ? "分组表单" : "原始文本"}
        </Button>
        <Button variant="outline" size="sm" onClick={() => void syncMissing()}>
          <RefreshCw className="size-3.5" />
          补齐缺失键
        </Button>
        <Button variant="primary" size="sm" disabled={saving || !envDirty} onClick={() => void saveEnv()}>
          <Save className="size-3.5" />
          {envDirty ? `保存 (${dirtyKeysCount})` : "已同步"}
        </Button>
      </div>

      {rawMode ? (
        <div className="min-h-0 flex-1 overflow-hidden">
          <CodeMirrorEditor value={envRaw} onChange={setEnvRaw} language="text" />
        </div>
      ) : (
        <div data-adv-env-list="true" className="min-h-0 flex-1 overflow-y-auto space-y-3 pr-1 pb-4">
          {envGroups.map((group, gIdx) => {
            const fields = (group.fields || []).filter((f) => {
              const val = envValues[f.key] ?? f.default ?? "";
              if (onlyModified && !normalizeDefaultCompare(f, val)) return false;
              if (!q) return true;
              const hay = `${f.key} ${f.label || ""} ${f.description || ""}`.toLowerCase();
              return hay.includes(q);
            });
            if (fields.length === 0) return null;
            const modInGroup = fields.filter((f) =>
              normalizeDefaultCompare(f, envValues[f.key] ?? f.default ?? "")
            ).length;
            const isOpen = q.length > 0 || onlyModified || Boolean(expanded[gIdx]);

            return (
              <Card key={group.title || gIdx} className="overflow-hidden">
                <button
                  type="button"
                  onClick={() => setExpanded((e) => ({ ...e, [gIdx]: !e[gIdx] }))}
                  className="flex w-full items-center justify-between gap-2 px-4 py-3 text-left hover:bg-subtle/50 transition-colors cursor-pointer"
                >
                  <div className="flex items-center gap-2 min-w-0">
                    <span className="text-[13.5px] font-semibold text-ink truncate">{group.title}</span>
                    {modInGroup > 0 ? (
                      <Badge tone="accent" className="text-[10px] px-1.5 py-0">
                        已改 {modInGroup}
                      </Badge>
                    ) : null}
                  </div>
                  <div className="flex items-center gap-2 shrink-0">
                    <Badge tone="neutral">{fields.length} 项</Badge>
                    <ChevronDown
                      className={cn(
                        "size-4 text-ink-subtle transition-transform duration-200",
                        isOpen ? "rotate-180 text-accent" : ""
                      )}
                    />
                  </div>
                </button>

                <div className="sf-accordion" data-open={isOpen ? "true" : "false"}>
                  <div>
                    <div className="divide-y divide-line border-t border-line">
                      {fields.map((f) => {
                        const val = envValues[f.key] ?? f.default ?? "";
                        const isModified = normalizeDefaultCompare(f, val);
                        const isUnsaved = (envValues[f.key] ?? "") !== (savedEnvValues[f.key] ?? "");

                        return (
                          <div
                            key={f.key}
                            data-env-key={f.key}
                            data-env-modified={isModified ? "true" : "false"}
                            className={cn(
                              "group/row relative flex flex-col @[680px]:flex-row @[680px]:items-center justify-between gap-2.5 @[680px]:gap-4 px-4 py-2.5 transition-colors",
                              isModified
                                ? "border-l-2 border-l-accent bg-accent-soft/15 pl-[14px]"
                                : "hover:bg-subtle/30"
                            )}
                          >
                            <div className="min-w-0 flex-1">
                              <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
                                <span className="text-[13px] font-medium text-ink">{f.label || f.key}</span>
                                {f.label && f.label !== f.key ? (
                                  <span className="font-mono text-[11px] text-ink-subtle break-all">{f.key}</span>
                                ) : null}
                                {isUnsaved ? (
                                  <span className="size-1.5 rounded-full bg-warn shrink-0" title="尚未保存" />
                                ) : null}
                                {isModified ? (
                                  <button
                                    type="button"
                                    title={`恢复默认值${f.default ? ` (${f.default})` : "（留空）"}`}
                                    onClick={() => setEnvValues((p) => ({ ...p, [f.key]: f.default ?? "" }))}
                                    className="inline-flex shrink-0 whitespace-nowrap items-center gap-1 rounded px-1.5 py-0.5 text-[10.5px] text-accent-ink opacity-80 hover:opacity-100 hover:bg-accent-soft transition cursor-pointer"
                                  >
                                    <RotateCcw className="size-2.5 shrink-0" />
                                    <span>恢复默认</span>
                                  </button>
                                ) : null}
                              </div>
                              {f.description ? (
                                <div className="mt-0.5 text-xs text-ink-muted">{f.description}</div>
                              ) : null}
                            </div>

                            <div className="w-full @[680px]:w-[340px] shrink-0 flex justify-end">
                              {f.type === "boolean" ? (
                                <Switch
                                  checked={["1", "true", "yes", "on"].includes(val.toLowerCase())}
                                  onCheckedChange={(c) =>
                                    setEnvValues((p) => ({ ...p, [f.key]: c ? "1" : "0" }))
                                  }
                                />
                              ) : f.type === "select" && f.options && f.options.length > 0 ? (
                                (() => {
                                  const normalizedOpts = f.options.map((opt) => {
                                    const rawVal = typeof opt === "string" ? opt : opt.value;
                                    const optLabel =
                                      typeof opt === "string"
                                        ? rawVal === ""
                                          ? "默认 / 留空"
                                          : rawVal
                                        : opt.label || rawVal || "默认 / 留空";
                                    return { safeVal: rawVal === "" ? "__empty__" : rawVal, optLabel };
                                  });
                                  const curSafe = val === "" ? "__empty__" : val;
                                  const hasCur = normalizedOpts.some((o) => o.safeVal === curSafe);
                                  return (
                                    <Select
                                      value={curSafe}
                                      onValueChange={(v) =>
                                        setEnvValues((p) => ({ ...p, [f.key]: v === "__empty__" ? "" : v }))
                                      }
                                    >
                                      <SelectTrigger><SelectValue /></SelectTrigger>
                                      <SelectContent>
                                        <SelectGroup>
                                          {!hasCur ? (
                                            <SelectItem value={curSafe}>{val} (自定义)</SelectItem>
                                          ) : null}
                                          {normalizedOpts.map((o) => (
                                            <SelectItem key={o.safeVal} value={o.safeVal}>
                                              {o.optLabel}
                                            </SelectItem>
                                          ))}
                                        </SelectGroup>
                                      </SelectContent>
                                    </Select>
                                  );
                                })()
                              ) : (
                                <div className="flex w-full gap-1.5">
                                  <Input
                                    type={f.type === "secret" || f.secret ? "password" : "text"}
                                    mono={
                                      f.type === "number" ||
                                      f.type === "integer" ||
                                      f.type === "float" ||
                                      f.type === "path" ||
                                      f.type === "secret" ||
                                      f.type === "json_array"
                                    }
                                    value={val}
                                    onChange={(e) =>
                                      setEnvValues((p) => ({ ...p, [f.key]: e.target.value }))
                                    }
                                  />
                                  {f.type === "path" ? (
                                    <Button
                                      variant="outline"
                                      size="icon"
                                      onClick={async () => {
                                        const picked = await getPlatform().pickFiles({
                                          title: `选择 ${f.key}`,
                                          defaultPath: settings?.project_dir,
                                        });
                                        if (picked[0]) {
                                          setEnvValues((p) => ({ ...p, [f.key]: picked[0] }));
                                        }
                                      }}
                                    >
                                      <FolderOpen className="size-3.5" />
                                    </Button>
                                  ) : null}
                                </div>
                              )}
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  </div>
                </div>
              </Card>
            );
          })}

          {onlyModified && modifiedFromDefaultCount === 0 ? (
            <div className="py-12 text-center text-xs text-ink-subtle">
              当前所有 .env 参数均与默认模板一致
            </div>
          ) : null}

          <FloatingSaveBar
            visible={envDirty}
            saving={saving}
            message={`有 ${dirtyKeysCount} 项 .env 参数尚未保存`}
            onDiscard={discardChanges}
            onSave={() => void saveEnv()}
          />
        </div>
      )}

      {rawMode ? (
        <FloatingSaveBar
          visible={envDirty}
          saving={saving}
          message=".env 原始文本有未保存修改"
          onDiscard={discardChanges}
          onSave={() => void saveEnv()}
        />
      ) : null}
    </div>
  );
}
