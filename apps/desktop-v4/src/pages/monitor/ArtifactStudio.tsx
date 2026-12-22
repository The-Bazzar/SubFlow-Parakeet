import * as React from "react";
import { Copy, RefreshCw, Save } from "lucide-react";
import { toast } from "sonner";
import { CodeMirrorEditor } from "@/components/editor/CodeMirrorEditor";
import { EditorialPreview } from "@/components/editor/EditorialPreview";
import { Button } from "@/components/ui/button";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { Select, SelectContent, SelectGroup, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { basename, cn } from "@/lib/utils";
import { useMonitorStore } from "@/stores/useMonitorStore";
import { useWorkbenchStore } from "@/stores/useWorkbenchStore";

export function ArtifactStudio() {
  const requestUnsavedGuard = useWorkbenchStore((s) => s.requestUnsavedGuard);
  const project = useMonitorStore((s) => s.selectedProject);
  const selectedPath = useMonitorStore((s) => s.selectedArtifactPath);
  const artifactDoc = useMonitorStore((s) => s.artifactDoc);
  const draft = useMonitorStore((s) => s.artifactDraft);
  const loading = useMonitorStore((s) => s.artifactLoading);
  const saving = useMonitorStore((s) => s.artifactSaving);
  const mode = useMonitorStore((s) => s.artifactMode);
  const openArtifact = useMonitorStore((s) => s.openArtifact);
  const setDraft = useMonitorStore((s) => s.setArtifactDraft);
  const setMode = useMonitorStore((s) => s.setArtifactMode);
  const saveArtifact = useMonitorStore((s) => s.saveArtifact);
  const requestSeek = useMonitorStore((s) => s.requestSeek);
  const setActiveView = useMonitorStore((s) => s.setActiveView);

  const choices = React.useMemo(() => {
    const out: { path: string; label: string }[] = [];
    const a = project?.artifacts;
    if (a?.glossary) {
      out.push({ path: a.glossary, label: `[词表] ${basename(a.glossary)}` });
    }
    for (const d of a?.descriptions || []) {
      const tag = /\.zh\.description$/i.test(d) ? "中文简介" : "简介";
      out.push({ path: d, label: `[${tag}] ${basename(d)}` });
    }
    if (a?.source_review) out.push({ path: a.source_review, label: `[原文审阅] ${basename(a.source_review)}` });
    if (a?.web_evidence) out.push({ path: a.web_evidence, label: `[检索证据] ${basename(a.web_evidence)}` });
    if (a?.scenes) out.push({ path: a.scenes, label: `[转场点] ${basename(a.scenes)}` });
    for (const ass of a?.ass_files || []) {
      out.push({ path: ass, label: `[ASS] ${basename(ass)}` });
    }
    for (const srt of a?.srt_files || []) {
      out.push({ path: srt, label: `[SRT] ${basename(srt)}` });
    }
    if (a?.log) out.push({ path: a.log, label: `[日志] ${basename(a.log)}` });
    for (const tr of a?.harness_traces || []) {
      out.push({ path: tr, label: `[Harness 轨迹] ${basename(tr)}` });
    }
    return out;
  }, [project]);

  const filename = artifactDoc?.name || basename(selectedPath);
  const lang: "markdown" | "json" | "text" = filename.endsWith(".md")
    ? "markdown"
    : filename.endsWith(".json")
      ? "json"
      : "text";
  const dirty = Boolean(artifactDoc && draft !== artifactDoc.content);

  const handleSelectArtifact = (nextPath: string) => {
    if (!nextPath || nextPath === selectedPath) return;
    if (dirty && artifactDoc?.writable) {
      requestUnsavedGuard({
        title: "切换文件前是否保存修改？",
        description: `附属文件「${filename}」有尚未保存的更改。`,
        saveLabel: "保存并切换",
        discardLabel: "放弃并切换",
        onSave: () => saveArtifact(),
        onDiscard: () => void openArtifact(nextPath),
      });
      return;
    }
    void openArtifact(nextPath);
  };

  return (
    <div className="flex h-full min-h-0 flex-col gap-2.5 overflow-hidden">
      {/* Studio Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-2 shrink-0">
        <div className="flex items-center gap-2">
          <Select value={selectedPath} onValueChange={handleSelectArtifact}>
            <SelectTrigger className="w-64"><SelectValue placeholder="选择项目附属文件" /></SelectTrigger>
            <SelectContent>
              <SelectGroup>
                {choices.map((c) => (
                  <SelectItem key={c.path} value={c.path}>
                    {c.label}
                  </SelectItem>
                ))}
              </SelectGroup>
            </SelectContent>
          </Select>

          <SegmentedControl
            id="artifact-mode"
            size="sm"
            value={mode}
            onChange={(k) => setMode(k as "preview" | "edit" | "split")}
            items={[
              { key: "preview", label: "成品预览" },
              { key: "edit", label: "CodeMirror 编辑" },
              { key: "split", label: "双栏分屏" },
            ]}
          />
        </div>

        <div className="flex items-center gap-1.5">
          <Button
            variant="ghost"
            size="xs"
            onClick={async () => {
              await navigator.clipboard.writeText(draft);
              toast.success("已复制全文");
            }}
          >
            <Copy className="size-3.5" />
            复制
          </Button>
          <Button
            variant="ghost"
            size="iconSm"
            disabled={!selectedPath || loading}
            onClick={() => selectedPath && void openArtifact(selectedPath)}
          >
            <RefreshCw className={cn("size-3.5", loading ? "animate-spin" : "")} />
          </Button>
          <Button
            variant="primary"
            size="xs"
            disabled={!artifactDoc?.writable || saving || !dirty}
            onClick={() => void saveArtifact()}
          >
            <Save className="size-3.5" />
            {dirty ? "保存文件 *" : "已保存"}
          </Button>
        </div>
      </div>

      {/* Main Preview / Editor / Split Body */}
      <div className="min-h-0 flex-1 overflow-hidden rounded-xl border border-line bg-surface">
        {!selectedPath ? (
          <div className="flex h-full items-center justify-center text-xs text-ink-subtle">
            当前项目未找到词表或附属文件
          </div>
        ) : mode === "preview" ? (
          <EditorialPreview
            filename={filename}
            content={draft}
            onSeekVideo={(sec) => {
              setActiveView("subtitles");
              requestSeek(sec);
            }}
          />
        ) : mode === "edit" ? (
          <CodeMirrorEditor
            value={draft}
            onChange={setDraft}
            language={lang}
            readOnly={!artifactDoc?.writable}
            className="border-0 rounded-none"
          />
        ) : (
          <div className="grid h-full grid-cols-2 divide-x divide-line overflow-hidden">
            <CodeMirrorEditor
              value={draft}
              onChange={setDraft}
              language={lang}
              readOnly={!artifactDoc?.writable}
              className="border-0 rounded-none"
            />
            <EditorialPreview
              filename={filename}
              content={draft}
              onSeekVideo={(sec) => {
                setActiveView("subtitles");
                requestSeek(sec);
              }}
            />
          </div>
        )}
      </div>
    </div>
  );
}
