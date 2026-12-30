import * as React from "react";
import { toast } from "sonner";
import { FloatingSaveBar } from "@/components/settings/FloatingSaveBar";
import { registerSettingsSaver } from "@/lib/settingsSaveBus";
import type { AssStyleState } from "@/lib/types";
import { useWorkbenchStore } from "@/stores/useWorkbenchStore";
import { detectMatchingPresetId } from "./assPresetsMeta";
import { AssPresetFilmstrip } from "./ass/AssPresetFilmstrip";
import { AssPreviewStage } from "./ass/AssPreviewStage";
import { AssStyleInspector } from "./ass/AssStyleInspector";

export function AssStudioSection() {
  const api = useWorkbenchStore((s) => s.api);
  const localFonts = useWorkbenchStore((s) => s.localFonts);
  const fontsLoading = useWorkbenchStore((s) => s.fontsLoading);
  const refreshFonts = useWorkbenchStore((s) => s.refreshFonts);
  const setSettingsDirty = useWorkbenchStore((s) => s.setSettingsDirty);

  const [state, setState] = React.useState<AssStyleState | null>(null);
  const [draft, setDraft] = React.useState<Partial<AssStyleState>>({});
  const [activePresetId, setActivePresetId] = React.useState<string>("");
  const [saving, setSaving] = React.useState(false);

  const load = React.useCallback(
    async (target = "__bilingual__") => {
      if (!api) return;
      try {
        const res = await api.getAssStyle(target);
        setState(res);
        setDraft({});
        setActivePresetId(detectMatchingPresetId(res));
      } catch (err) {
        toast.error(err instanceof Error ? err.message : String(err));
      }
    },
    [api]
  );

  React.useEffect(() => {
    void load("__bilingual__");
  }, [load]);

  const cur = React.useMemo(() => (state ? { ...state, ...draft } : null), [state, draft]);
  const effectivePresetId = activePresetId || detectMatchingPresetId(cur);
  const hasDraft = Object.keys(draft).length > 0;

  React.useEffect(() => {
    setSettingsDirty(hasDraft);
    return () => setSettingsDirty(false);
  }, [hasDraft, setSettingsDirty]);

  const handleSave = React.useCallback(async (): Promise<boolean> => {
    if (!api || !cur) return false;
    if (Object.keys(draft).length === 0) return true;
    setSaving(true);
    try {
      const updated = await api.saveAssStyle(cur.target, draft);
      setState(updated);
      setDraft({});
      setActivePresetId(detectMatchingPresetId(updated));
      setSettingsDirty(false);
      toast.success("字幕样式已保存到 template.ass");
      return true;
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
      return false;
    } finally {
      setSaving(false);
    }
  }, [api, cur, draft, setSettingsDirty]);

  React.useEffect(() => registerSettingsSaver(handleSave), [handleSave]);

  const handlePreset = async (presetId: string) => {
    if (!api) return;
    try {
      const updated = await api.applyAssPreset(presetId);
      setState(updated);
      setDraft({});
      setActivePresetId(presetId);
      setSettingsDirty(false);
      toast.success("已应用预设并写入 template.ass");
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    }
  };

  const handleReset = async () => {
    if (!api) return;
    try {
      const updated = await api.resetAssStyle();
      setState(updated);
      setDraft({});
      setActivePresetId(detectMatchingPresetId(updated));
      setSettingsDirty(false);
      toast.success("已恢复默认 template.ass");
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    }
  };

  if (!cur) {
    return <div className="py-12 text-center text-xs text-ink-subtle">正在加载 template.ass 样式工作室...</div>;
  }

  return (
    <div className="flex flex-col gap-4 pb-8">
      <div className="grid grid-cols-1 lg:grid-cols-[1.36fr_1fr] items-stretch gap-4">
        <AssPreviewStage styleState={cur} />
        <AssStyleInspector
          styleState={cur}
          localFonts={localFonts}
          fontsLoading={fontsLoading}
          hasDraft={hasDraft}
          saving={saving}
          onTargetChange={(t) => void load(t)}
          onPatch={(p) => {
            setActivePresetId("");
            setDraft((prev) => ({ ...prev, ...p }));
          }}
          onRefreshFonts={() => void refreshFonts(true)}
          onReset={() => void handleReset()}
          onSave={() => void handleSave()}
        />
      </div>

      <AssPresetFilmstrip
        presets={cur.presets || []}
        activePresetId={effectivePresetId}
        onSelectPreset={(id) => void handlePreset(id)}
      />

      <FloatingSaveBar
        visible={hasDraft}
        saving={saving}
        message="字幕样式 (template.ass) 有未保存修改"
        onDiscard={() => {
          setDraft({});
          setActivePresetId(detectMatchingPresetId(state));
        }}
        onSave={() => void handleSave()}
      />
    </div>
  );
}
