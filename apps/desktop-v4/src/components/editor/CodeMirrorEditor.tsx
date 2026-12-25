import * as React from "react";
import { Compartment, EditorState, type Extension } from "@codemirror/state";
import { EditorView, keymap, lineNumbers, highlightActiveLine, highlightActiveLineGutter } from "@codemirror/view";
import { defaultKeymap, history, historyKeymap } from "@codemirror/commands";
import { searchKeymap, highlightSelectionMatches, openSearchPanel } from "@codemirror/search";
import { markdown } from "@codemirror/lang-markdown";
import { json as jsonLang } from "@codemirror/lang-json";
import { syntaxHighlighting, defaultHighlightStyle } from "@codemirror/language";
import { oneDark } from "@codemirror/theme-one-dark";
import { Search, WrapText } from "lucide-react";
import { cn } from "@/lib/utils";
import { useWorkbenchStore } from "@/stores/useWorkbenchStore";

interface CodeMirrorEditorProps {
  value: string;
  onChange?: (val: string) => void;
  language?: "markdown" | "json" | "text";
  readOnly?: boolean;
  showToolbar?: boolean;
  className?: string;
}

const ZH_PHRASES = EditorState.phrases.of({
  Find: "查找关键字...",
  Replace: "替换为...",
  next: "下一个",
  previous: "上一个",
  all: "全选",
  "match case": "区分大小写",
  regexp: "正则",
  "by word": "全词匹配",
  replace: "替换",
  "replace all": "全部替换",
  close: "关闭",
});

const searchPanelStyles = {
  ".cm-panels": {
    backgroundColor: "var(--bg-canvas)",
    color: "var(--ink)",
    borderTop: "1px solid var(--line)",
    fontFamily: "var(--font-sans-stack)",
  },
  ".cm-panels.cm-panels-bottom": {
    borderTop: "1px solid var(--line)",
  },
  ".cm-search": {
    padding: "8px 12px",
    display: "flex",
    flexWrap: "wrap",
    alignItems: "center",
    gap: "6px",
    fontSize: "12px",
  },
  ".cm-search br": {
    display: "block",
    content: '""',
    flexBasis: "100%",
    height: "0",
  },
  ".cm-textfield": {
    height: "28px",
    padding: "0 10px",
    borderRadius: "7px",
    border: "1px solid var(--line-strong)",
    backgroundColor: "var(--bg-surface)",
    color: "var(--ink)",
    fontSize: "12px",
    outline: "none",
  },
  ".cm-textfield:focus": {
    borderColor: "var(--accent)",
    boxShadow: "0 0 0 2px var(--accent-soft)",
  },
  ".cm-button": {
    height: "28px",
    padding: "0 10px",
    borderRadius: "7px",
    border: "1px solid var(--line-strong)",
    backgroundImage: "none",
    backgroundColor: "var(--bg-surface)",
    color: "var(--ink)",
    fontSize: "12px",
    cursor: "pointer",
  },
  ".cm-button:hover": {
    backgroundColor: "var(--bg-subtle)",
  },
  ".cm-search label": {
    display: "inline-flex",
    alignItems: "center",
    gap: "4px",
    fontSize: "12px",
    color: "var(--ink-muted)",
    cursor: "pointer",
    marginLeft: "2px",
  },
  ".cm-search input[type='checkbox']": {
    accentColor: "var(--accent)",
    cursor: "pointer",
  },
  ".cm-panel button[name='close']": {
    top: "6px",
    right: "8px",
    width: "24px",
    height: "24px",
    borderRadius: "6px",
    color: "var(--ink-subtle)",
    fontSize: "16px",
    cursor: "pointer",
  },
  ".cm-panel button[name='close']:hover": {
    backgroundColor: "var(--bg-subtle)",
    color: "var(--ink)",
  },
};

const lightTheme = EditorView.theme({
  "&": {
    backgroundColor: "var(--bg-surface)",
    color: "var(--ink)",
    fontSize: "13px",
    fontFamily: "var(--font-mono-stack)",
    height: "100%",
  },
  ".cm-scroller": {
    overflow: "auto",
    lineHeight: "1.6",
    fontFamily: "var(--font-mono-stack)",
  },
  ".cm-gutters": {
    backgroundColor: "var(--bg-canvas)",
    color: "var(--ink-subtle)",
    borderRight: "1px solid var(--line)",
    paddingRight: "4px",
  },
  ".cm-activeLineGutter": {
    backgroundColor: "var(--accent-soft)",
    color: "var(--accent-ink)",
  },
  ".cm-activeLine": {
    backgroundColor: "color-mix(in srgb, var(--accent-soft) 50%, transparent)",
  },
  "&.cm-focused": {
    outline: "none",
  },
  ...searchPanelStyles,
});

const darkOverrideTheme = EditorView.theme(
  {
    "&": {
      backgroundColor: "#13161f",
      fontSize: "13px",
      fontFamily: "var(--font-mono-stack)",
      height: "100%",
    },
    ".cm-scroller": {
      overflow: "auto",
      lineHeight: "1.6",
      fontFamily: "var(--font-mono-stack)",
    },
    ".cm-gutters": {
      backgroundColor: "#0f1219",
      borderRight: "1px solid rgba(255,255,255,0.07)",
    },
    "&.cm-focused": {
      outline: "none",
    },
    ...searchPanelStyles,
  },
  { dark: true }
);

export function CodeMirrorEditor({
  value,
  onChange,
  language = "text",
  readOnly = false,
  showToolbar = true,
  className,
}: CodeMirrorEditorProps) {
  const effectiveTheme = useWorkbenchStore((s) => s.effectiveTheme);
  const hostRef = React.useRef<HTMLDivElement | null>(null);
  const viewRef = React.useRef<EditorView | null>(null);
  const onChangeRef = React.useRef(onChange);
  onChangeRef.current = onChange;

  const [softWrap, setSoftWrap] = React.useState(true);
  const [cursorInfo, setCursorInfo] = React.useState({ line: 1, col: 1, lines: 1 });

  const themeComp = React.useMemo(() => new Compartment(), []);
  const langComp = React.useMemo(() => new Compartment(), []);
  const wrapComp = React.useMemo(() => new Compartment(), []);
  const roComp = React.useMemo(() => new Compartment(), []);

  const getLangExt = (lang: string): Extension => {
    if (lang === "markdown") return markdown();
    if (lang === "json") return jsonLang();
    return [];
  };

  const getThemeExt = (mode: "light" | "dark"): Extension =>
    mode === "dark" ? [oneDark, darkOverrideTheme] : [lightTheme, syntaxHighlighting(defaultHighlightStyle)];

  React.useEffect(() => {
    if (!hostRef.current) return;
    const state = EditorState.create({
      doc: value,
      extensions: [
        ZH_PHRASES,
        lineNumbers(),
        highlightActiveLineGutter(),
        highlightActiveLine(),
        history(),
        highlightSelectionMatches(),
        keymap.of([...defaultKeymap, ...historyKeymap, ...searchKeymap]),
        themeComp.of(getThemeExt(effectiveTheme)),
        langComp.of(getLangExt(language)),
        wrapComp.of(softWrap ? EditorView.lineWrapping : []),
        roComp.of(EditorState.readOnly.of(readOnly)),
        EditorView.updateListener.of((upd) => {
          if (upd.docChanged && onChangeRef.current) {
            onChangeRef.current(upd.state.doc.toString());
          }
          if (upd.selectionSet || upd.docChanged) {
            const head = upd.state.selection.main.head;
            const lineObj = upd.state.doc.lineAt(head);
            setCursorInfo({
              line: lineObj.number,
              col: head - lineObj.from + 1,
              lines: upd.state.doc.lines,
            });
          }
        }),
      ],
    });
    const view = new EditorView({ state, parent: hostRef.current });
    viewRef.current = view;
    setCursorInfo({ line: 1, col: 1, lines: state.doc.lines });
    return () => {
      view.destroy();
      viewRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // External value sync (e.g. switching config files or reloading)
  React.useEffect(() => {
    const view = viewRef.current;
    if (!view) return;
    const cur = view.state.doc.toString();
    if (cur !== value) {
      view.dispatch({ changes: { from: 0, to: cur.length, insert: value } });
    }
  }, [value]);

  React.useEffect(() => {
    viewRef.current?.dispatch({ effects: themeComp.reconfigure(getThemeExt(effectiveTheme)) });
  }, [effectiveTheme, themeComp]);

  React.useEffect(() => {
    viewRef.current?.dispatch({ effects: langComp.reconfigure(getLangExt(language)) });
  }, [language, langComp]);

  React.useEffect(() => {
    viewRef.current?.dispatch({ effects: wrapComp.reconfigure(softWrap ? EditorView.lineWrapping : []) });
  }, [softWrap, wrapComp]);

  React.useEffect(() => {
    viewRef.current?.dispatch({ effects: roComp.reconfigure(EditorState.readOnly.of(readOnly)) });
  }, [readOnly, roComp]);

  return (
    <div className={cn("@container flex h-full min-h-0 flex-col overflow-hidden rounded-xl border border-line bg-surface", className)}>
      {showToolbar ? (
        <div className="flex h-8 shrink-0 items-center justify-between gap-2 border-b border-line bg-canvas/70 px-2.5 text-[11.5px] text-ink-muted select-none overflow-hidden">
          <div className="flex items-center gap-1 shrink-0">
            <button
              type="button"
              title="查找 / 替换 (Ctrl+F)"
              aria-label="查找或替换"
              onClick={() => viewRef.current && openSearchPanel(viewRef.current)}
              className="inline-flex h-6 shrink-0 whitespace-nowrap items-center gap-1 rounded px-2 hover:bg-subtle hover:text-ink transition-colors cursor-pointer"
            >
              <Search className="size-3 shrink-0" />
              <span className="hidden @[310px]:inline">查找 / 替换</span>
            </button>
            <button
              type="button"
              title="切换自动换行"
              aria-label="切换自动换行"
              onClick={() => setSoftWrap((w) => !w)}
              className={cn(
                "inline-flex h-6 shrink-0 whitespace-nowrap items-center gap-1 rounded px-2 transition-colors cursor-pointer",
                softWrap ? "bg-accent-soft text-accent-ink" : "hover:bg-subtle hover:text-ink"
              )}
            >
              <WrapText className="size-3 shrink-0" />
              <span className="hidden @[310px]:inline">自动换行</span>
            </button>
          </div>
          <span className="truncate font-mono text-[11px] tabular-nums text-ink-subtle whitespace-nowrap">
            {readOnly ? "只读 · " : ""}行 {cursorInfo.line}/{cursorInfo.lines} · 列 {cursorInfo.col}
          </span>
        </div>
      ) : null}
      <div ref={hostRef} className="min-h-0 flex-1 overflow-hidden" />
    </div>
  );
}
