import * as React from "react";
import * as PopoverPrimitive from "@radix-ui/react-popover";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { Check, ChevronDown, Clock, Copy, ExternalLink, ListTree } from "lucide-react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { getPlatform } from "@/lib/platform";
import { remarkCjkEmphasis } from "@/lib/remarkCjkEmphasis";
import { cn, parseTimestampStr } from "@/lib/utils";

interface ParsedMeta {
  url?: string;
  title?: string;
  author?: string;
  uploadDate?: string;
  tags: string[];
  rawDescLines: string[];
  bodyMarkdown: string;
}

function splitGlossaryMetadata(content: string): ParsedMeta {
  const lines = content.split(/\r?\n/);
  const metaStart = lines.findIndex((l) => /^##\s*视频元信息/.test(l.trim()));
  if (metaStart < 0) {
    return { tags: [], rawDescLines: [], bodyMarkdown: content };
  }

  let endIdx = lines.length;
  for (let i = metaStart + 1; i < lines.length; i++) {
    if (/^#\s+/.test(lines[i].trim())) {
      endIdx = i;
      break;
    }
  }

  const metaSlice = lines.slice(metaStart + 1, endIdx);
  const meta: ParsedMeta = {
    tags: [],
    rawDescLines: [],
    bodyMarkdown: [...lines.slice(0, metaStart), ...lines.slice(endIdx)].join("\n").trim(),
  };

  let inDesc = false;
  for (const raw of metaSlice) {
    const trimmed = raw.trim();
    if (!inDesc) {
      if (/^原视频[:：]/.test(trimmed)) meta.url = trimmed.replace(/^原视频[:：]\s*/, "");
      else if (/^原标题[:：]/.test(trimmed)) meta.title = trimmed.replace(/^原标题[:：]\s*/, "");
      else if (/^原作者[:：]/.test(trimmed)) meta.author = trimmed.replace(/^原作者[:：]\s*/, "");
      else if (/^上传时间[:：]/.test(trimmed)) meta.uploadDate = trimmed.replace(/^上传时间[:：]\s*/, "");
      else if (/^标签[:：]/.test(trimmed)) {
        meta.tags = trimmed
          .replace(/^标签[:：]\s*/, "")
          .split(/[,，]/)
          .map((t) => t.trim())
          .filter(Boolean);
      } else if (/^原简介[:：]?/.test(trimmed)) {
        inDesc = true;
      }
    } else {
      if (trimmed) meta.rawDescLines.push(raw);
    }
  }
  return meta;
}

function extractMarkdownHeadings(md: string): { level: number; text: string; id: string }[] {
  const list: { level: number; text: string; id: string }[] = [];
  let fenceChar: string | null = null;
  let fenceLen = 0;

  for (const rawLine of md.split(/\r?\n/)) {
    const trimmed = rawLine.trim();
    const fenceMatch = trimmed.match(/^(`{3,}|~{3,})/);
    if (fenceMatch) {
      const marker = fenceMatch[1];
      if (!fenceChar) {
        fenceChar = marker[0];
        fenceLen = marker.length;
      } else if (marker[0] === fenceChar && marker.length >= fenceLen && trimmed === marker) {
        fenceChar = null;
        fenceLen = 0;
      }
      continue;
    }
    if (fenceChar) continue;

    const m = rawLine.match(/^\s{0,3}(#{1,3})\s+(.+?)\s*#*$/);
    if (m) {
      list.push({ level: m[1].length, text: m[2].trim(), id: `h-${list.length}` });
    }
  }
  return list;
}

function renderTextWithLinks(line: string): React.ReactNode {
  const parts = line.split(/(https?:\/\/[^\s<>()]+)/g);
  if (parts.length === 1) return line;
  return parts.map((part, idx) =>
    /^https?:\/\//i.test(part) ? (
      <button
        key={idx}
        type="button"
        onClick={() => void getPlatform().openExternal(part)}
        className="inline font-mono text-[12.5px] text-accent-ink underline underline-offset-2 hover:opacity-80 cursor-pointer break-all"
      >
        {part}
      </button>
    ) : (
      <React.Fragment key={idx}>{part}</React.Fragment>
    )
  );
}

function CopyCodeBlock({ code }: { code: string }) {
  const [copied, setCopied] = React.useState(false);
  return (
    <div className="group relative my-3 overflow-hidden rounded-xl border border-line bg-[#11151f] text-[#dbe4f3]">
      <button
        type="button"
        onClick={async () => {
          await navigator.clipboard.writeText(code);
          setCopied(true);
          toast.success("已复制代码");
          setTimeout(() => setCopied(false), 1500);
        }}
        className="absolute right-2.5 top-2 inline-flex h-6.5 items-center gap-1 rounded-md border border-white/10 bg-white/10 px-2 text-[11px] text-white/85 opacity-80 hover:opacity-100 transition cursor-pointer"
      >
        {copied ? <Check className="size-3 text-[#4ade80]" /> : <Copy className="size-3" />}
        <span>{copied ? "已复制" : "复制"}</span>
      </button>
      <pre className="overflow-x-auto p-3.5 pr-18 font-mono text-[12.5px] leading-relaxed">
        <code>{code}</code>
      </pre>
    </div>
  );
}

interface EditorialPreviewProps {
  filename: string;
  content: string;
  onSeekVideo?: (seconds: number) => void;
}

export function EditorialPreview({ filename, content, onSeekVideo }: EditorialPreviewProps) {
  const [descExpanded, setDescExpanded] = React.useState(false);
  const [tocOpen, setTocOpen] = React.useState(false);

  const isDescription = filename.toLowerCase().endsWith(".description");
  const isJson = filename.toLowerCase().endsWith(".json");

  const parsed = React.useMemo(() => splitGlossaryMetadata(content), [content]);
  const headings = React.useMemo(() => extractMarkdownHeadings(parsed.bodyMarkdown), [parsed.bodyMarkdown]);

  if (isJson) {
    let pretty = content;
    try {
      pretty = JSON.stringify(JSON.parse(content), null, 2);
    } catch {
      // keep raw
    }
    return (
      <div className="h-full overflow-y-auto p-4">
        <CopyCodeBlock code={pretty} />
      </div>
    );
  }

  if (isDescription) {
    const lines = content.split(/\r?\n/);
    const title = lines[0] || filename;
    const bodyLines = lines.slice(1);
    return (
      <div className="h-full overflow-y-auto px-6 py-5">
        <div className="mx-auto max-w-3xl flex flex-col gap-3">
          <h1 className="text-[19px] font-bold tracking-tight text-ink border-b border-line pb-3">{title}</h1>
          <div className="flex flex-col gap-1.5 text-[14px] leading-relaxed text-ink">
            {bodyLines.map((line, i) => {
              const trimmed = line.trim();
              if (!trimmed) return <div key={i} className="h-2" />;
              const chapMatch = trimmed.match(/^((?:\d{1,2}:)?\d{1,2}:\d{2})\s+(.+)$/);
              if (chapMatch) {
                const sec = parseTimestampStr(chapMatch[1]);
                return (
                  <div key={i} className="flex items-center gap-2.5 py-0.5">
                    <button
                      type="button"
                      onClick={() => sec !== null && onSeekVideo?.(sec)}
                      title={`跳转到视频 ${chapMatch[1]}`}
                      className="inline-flex items-center gap-1 rounded-md bg-accent-soft px-2 py-0.5 font-mono text-xs font-semibold text-accent-ink hover:bg-accent/20 transition-colors cursor-pointer tabular-nums"
                    >
                      <Clock className="size-3" />
                      {chapMatch[1]}
                    </button>
                    <span className="text-ink">{chapMatch[2]}</span>
                  </div>
                );
              }
              return (
                <p key={i} className="whitespace-pre-wrap break-words text-ink/90">
                  {renderTextWithLinks(line)}
                </p>
              );
            })}
          </div>
        </div>
      </div>
    );
  }

  const hasMeta = Boolean(parsed.title || parsed.url || parsed.author || parsed.tags.length > 0);
  let headingCounter = 0;

  return (
    <div className="flex h-full min-h-0 flex-col overflow-hidden">
      {/* Non-overlapping TOC Header Strip */}
      {headings.length > 1 ? (
        <div className="flex shrink-0 items-center justify-between gap-2 border-b border-line/70 bg-canvas/70 px-5 py-1.5">
          <span className="truncate font-mono text-[11.5px] text-ink-subtle">{filename}</span>
          <PopoverPrimitive.Root open={tocOpen} onOpenChange={setTocOpen}>
            <PopoverPrimitive.Trigger asChild>
              <button
                type="button"
                className="inline-flex h-7 shrink-0 items-center gap-1.5 rounded-full border border-line-strong bg-surface px-2.5 text-xs font-medium text-ink-muted shadow-xs hover:text-ink cursor-pointer"
              >
                <ListTree className="size-3.5 text-accent" />
                <span>目录 · {headings.length}</span>
              </button>
            </PopoverPrimitive.Trigger>
            <PopoverPrimitive.Portal>
              <PopoverPrimitive.Content
                align="end"
                sideOffset={6}
                className="sf-popover-content sf-glass-overlay z-50 w-64 rounded-2xl p-2 shadow-[var(--shadow-popover)] space-y-0.5 max-h-72 overflow-y-auto outline-none"
              >
                {headings.map((h) => (
                  <button
                    key={h.id}
                    type="button"
                    onClick={() => {
                      document.getElementById(h.id)?.scrollIntoView({ behavior: "smooth", block: "start" });
                      setTocOpen(false);
                    }}
                    style={{ paddingLeft: `${(h.level - 1) * 10 + 8}px` }}
                    className="block w-full truncate rounded-md py-1.5 pr-2 text-left text-xs text-ink-muted hover:bg-subtle hover:text-ink cursor-pointer"
                  >
                    {h.text}
                  </button>
                ))}
              </PopoverPrimitive.Content>
            </PopoverPrimitive.Portal>
          </PopoverPrimitive.Root>
        </div>
      ) : null}

      <div className="min-h-0 flex-1 overflow-y-auto px-6 py-5">
      <div className="mx-auto max-w-3xl flex flex-col gap-4">
        {/* Obsidian-style Video Metadata Card */}
        {hasMeta ? (
          <div className="overflow-hidden rounded-xl border border-line bg-canvas/75">
            <div className="flex items-center gap-2 border-b border-line px-4 py-2.5 text-xs font-semibold text-ink">
              <span className="size-2 rounded-full bg-accent" />
              <span>视频元信息</span>
            </div>
            <div className="grid grid-cols-[76px_1fr] gap-y-2 gap-x-3 px-4 py-3 text-[13px]">
              {parsed.url ? (
                <>
                  <span className="text-ink-subtle">原视频</span>
                  <button
                    type="button"
                    onClick={() => void getPlatform().openExternal(parsed.url!)}
                    className="inline-flex w-fit max-w-full items-center gap-1.5 truncate rounded-md bg-accent-soft px-2 py-0.5 font-mono text-xs text-accent-ink hover:underline cursor-pointer"
                  >
                    <span className="truncate">{parsed.url}</span>
                    <ExternalLink className="size-3 shrink-0" />
                  </button>
                </>
              ) : null}
              {parsed.title ? (
                <>
                  <span className="text-ink-subtle">原标题</span>
                  <span className="font-medium text-ink">{parsed.title}</span>
                </>
              ) : null}
              {parsed.author ? (
                <>
                  <span className="text-ink-subtle">原作者</span>
                  <span className="text-ink">{parsed.author}</span>
                </>
              ) : null}
              {parsed.uploadDate ? (
                <>
                  <span className="text-ink-subtle">上传时间</span>
                  <span className="font-mono text-xs text-ink-muted tabular-nums">{parsed.uploadDate}</span>
                </>
              ) : null}
              {parsed.tags.length > 0 ? (
                <>
                  <span className="text-ink-subtle">标签</span>
                  <div className="flex flex-wrap gap-1">
                    {parsed.tags.map((tag) => (
                      <Badge key={tag} tone="accent" className="text-[11px]">
                        {tag}
                      </Badge>
                    ))}
                  </div>
                </>
              ) : null}
            </div>

            {parsed.rawDescLines.length > 0 ? (
              <div className="border-t border-line">
                <button
                  type="button"
                  onClick={() => setDescExpanded((v) => !v)}
                  className="flex w-full items-center justify-between px-4 py-2 text-xs text-ink-muted hover:bg-subtle/60 transition-colors cursor-pointer"
                >
                  <span>原视频简介</span>
                  <span className="inline-flex items-center gap-1 text-ink-subtle">
                    {parsed.rawDescLines.length} 行 · {descExpanded ? "收起" : "点击展开"}
                    <ChevronDown className={cn("size-3.5 transition-transform", descExpanded ? "rotate-180" : "")} />
                  </span>
                </button>
                <div className="sf-accordion" data-open={descExpanded ? "true" : "false"}>
                  <div>
                    <div className="border-t border-line/60 bg-surface/60 px-4 py-3 text-xs leading-relaxed text-ink-muted whitespace-pre-wrap">
                      {parsed.rawDescLines.join("\n")}
                    </div>
                  </div>
                </div>
              </div>
            ) : null}
          </div>
        ) : null}

        {/* Editorial GFM Markdown Body */}
        <article className="sf-prose">
          <ReactMarkdown
            remarkPlugins={[remarkGfm, remarkCjkEmphasis]}
            components={{
              h1: ({ children }) => {
                const id = `h-${headingCounter++}`;
                return <h1 id={id}>{children}</h1>;
              },
              h2: ({ children }) => {
                const id = `h-${headingCounter++}`;
                return <h2 id={id}>{children}</h2>;
              },
              h3: ({ children }) => {
                const id = `h-${headingCounter++}`;
                return <h3 id={id}>{children}</h3>;
              },
              pre: ({ children }) => {
                const child = children as React.ReactElement<{ children?: React.ReactNode }>;
                const rawCode = String(child?.props?.children || "").replace(/\n$/, "");
                return <CopyCodeBlock code={rawCode} />;
              },
              a: ({ href, children }) => (
                <a
                  href={href}
                  onClick={(e) => {
                    e.preventDefault();
                    if (href && /^https?:\/\//i.test(href)) void getPlatform().openExternal(href);
                  }}
                >
                  {children}
                </a>
              ),
            }}
          >
            {parsed.bodyMarkdown}
          </ReactMarkdown>
        </article>
      </div>
      </div>
    </div>
  );
}
