"""Editorial-grade, XSS-safe Markdown & publishing-preview rendering engine.

Combines ``markdown-it-py`` (CommonMark + GFM) and ``Pygments`` highlighting
with separated CSS/JS assets under ``preview_assets/`` for the Chromium
``QtWebEngine`` previewer, plus a clean Qt ``QTextDocument`` fallback.
"""

from __future__ import annotations

import html
import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Mapping

from .rich_preview_fallback import (
    render_description_qt_html,
    render_markdown_qt_html,
    render_tags_qt_html,
)

try:
    from markdown_it import MarkdownIt
except ImportError:  # pragma: no cover
    MarkdownIt = None  # type: ignore[assignment]

try:
    from pygments import highlight as _pygments_highlight
    from pygments.formatters import HtmlFormatter as _PygmentsHtmlFormatter
    from pygments.lexers import get_lexer_by_name as _get_lexer_by_name
    from pygments.util import ClassNotFound as _PygmentsClassNotFound
except ImportError:  # pragma: no cover
    _pygments_highlight = None  # type: ignore[assignment]
    _PygmentsHtmlFormatter = None  # type: ignore[assignment]
    _get_lexer_by_name = None  # type: ignore[assignment]
    _PygmentsClassNotFound = ValueError  # type: ignore[assignment]


_ASSETS_DIR = Path(__file__).resolve().parent / "preview_assets"
_META_KEYS = frozenset({
    "原视频", "原标题", "原作者", "上传时间", "标签", "原简介",
    "来源", "频道", "发布时间", "视频链接", "标题", "简介",
    "Original URL", "Original Title", "Channel", "Uploader", "Upload Date", "Tags",
})
_ORIG_DESC_HEADERS = frozenset({"原简介", "Original Description"})
_CHAPTER_HEADERS = frozenset({"章节：", "章节:", "Chapters:", "Chapters：", "时间轴：", "时间轴:"})

_URL_RE = re.compile(r"https?://[^\s<>\"'\)\]]+")
_HEADING_RE = re.compile(r"^(#{1,4})\s+(.*)$")
_HR_RE = re.compile(r"^\s*(?:---+|\*\*\*+|___+)\s*$")
_CHAPTER_LINE_RE = re.compile(r"^\s*((?:\d{1,2}:)?\d{1,2}:\d{2})\s+(.+?)\s*$")
_META_LINE_RE = re.compile(r"^\s*([^：:\n]{1,18})[：:]\s*(.*)$")

_HTML_TAG_OR_TEXT_RE = re.compile(r"(<[^>]+>|[^<]+)")
_HEADING_HTML_RE = re.compile(r"<h([1-4])>(.*?)</h\1>", re.DOTALL)
_CALLOUT_BLOCK_RE = re.compile(
    r"<blockquote>\s*<p>\[!(NOTE|TIP|IMPORTANT|WARNING|CAUTION)\](?:<br\s*/?>|\s+)(.*?)</p>(.*?)</blockquote>",
    re.DOTALL | re.IGNORECASE,
)
_TASK_LI_RE = re.compile(r"<li>\s*\[([ xX])\]\s+")
_HREF_ATTR_RE = re.compile(r'href="([^"]*)"', re.IGNORECASE)

_CALLOUT_LABELS: dict[str, tuple[str, str]] = {
    "note": ("说明", "note"),
    "tip": ("提示", "tip"),
    "important": ("重要", "important"),
    "warning": ("注意", "warning"),
    "caution": ("警告", "caution"),
}


@lru_cache(maxsize=4)
def _load_asset(name: str) -> str:
    return (_ASSETS_DIR / name).read_text(encoding="utf-8")


def artifact_preview_kind(filename: str) -> str:
    """Return the preferred preview mode category for a project artifact filename."""
    lower = (filename or "").strip().lower()
    if lower.endswith((".md", ".markdown")):
        return "markdown"
    if lower.endswith(".description"):
        return "description"
    if lower.endswith(".tags.txt"):
        return "tags"
    return "code"


def _pal(palette: Mapping[str, Any], key: str, default: str) -> str:
    val = palette.get(key)
    return str(val) if val else default


def _is_dark_palette(palette: Mapping[str, Any]) -> bool:
    if "isDark" in palette:
        return bool(palette["isDark"])
    surf = _pal(palette, "surfaceContainer", _pal(palette, "surface", "#FFFFFF")).lstrip("#")
    if len(surf) == 6:
        try:
            r, g, b = int(surf[0:2], 16), int(surf[2:4], 16), int(surf[4:6], 16)
            return (0.299 * r + 0.587 * g + 0.114 * b) < 128
        except ValueError:
            return False
    return False


def _timestamp_to_seconds(tc: str) -> int:
    parts = [p for p in (tc or "").strip().split(":") if p.isdigit()]
    if len(parts) == 2:
        return int(parts[0]) * 60 + int(parts[1])
    if len(parts) == 3:
        return int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2])
    return 0


def _strip_tags(fragment: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", fragment or "")).strip()


def _is_meta_pair(line: str) -> tuple[str, str] | None:
    m = _META_LINE_RE.match(line)
    if not m:
        return None
    key, val = m.group(1).strip(), m.group(2).strip()
    return (key, val) if (key in _META_KEYS and val) else None


def _is_orig_desc_header(line: str) -> bool:
    s = line.strip()
    return s.endswith(("：", ":")) and s[:-1].strip() in _ORIG_DESC_HEADERS


def _sanitize_hrefs(markup: str) -> str:
    def _check(m: re.Match[str]) -> str:
        raw_href = html.unescape(m.group(1)).strip()
        if raw_href.lower().startswith(("http://", "https://", "mailto:", "#", "subflow://")):
            return f'href="{html.escape(raw_href, quote=True)}"'
        return 'href="#"'

    return _HREF_ATTR_RE.sub(_check, markup)


def _linkify_html_text_nodes(markup: str) -> str:
    """Convert bare http(s) URLs in HTML text nodes without touching tags, <a>, <code>, or <pre>."""
    skip_depth = {"a": 0, "code": 0, "pre": 0, "script": 0, "style": 0}
    parts: list[str] = []

    def _repl_url(m: re.Match[str]) -> str:
        url = m.group(0)
        trailing = ""
        while url and url[-1] in ".,;:!?。，；：！？":
            trailing = url[-1] + trailing
            url = url[:-1]
        if not url:
            return m.group(0)
        href = html.escape(html.unescape(url), quote=True)
        return f'<a href="{href}">{url}</a>{trailing}'

    for token in _HTML_TAG_OR_TEXT_RE.findall(markup):
        if token.startswith("<"):
            tag_m = re.match(r"<\s*(/?)\s*([a-zA-Z0-9]+)", token)
            if tag_m:
                closing, name = bool(tag_m.group(1)), tag_m.group(2).lower()
                if name in skip_depth:
                    if closing:
                        skip_depth[name] = max(0, skip_depth[name] - 1)
                    elif not token.rstrip().endswith("/>"):
                        skip_depth[name] += 1
            parts.append(token)
        else:
            parts.append(token if (any(skip_depth.values()) or "http" not in token) else _URL_RE.sub(_repl_url, token))
    return "".join(parts)


def _highlight_code_web(code: str, lang: str, _attrs: str = "") -> str:
    clean_lang = re.sub(r"[^a-zA-Z0-9_+#.-]", "", (lang or "").strip())
    code_html = html.escape(code)
    if clean_lang and _pygments_highlight is not None and _get_lexer_by_name is not None and _PygmentsHtmlFormatter is not None:
        try:
            lexer = _get_lexer_by_name(clean_lang, stripall=False)
            code_html = _pygments_highlight(code, lexer, _PygmentsHtmlFormatter(nowrap=True, classprefix="tok-"))
        except (_PygmentsClassNotFound, ValueError):
            code_html = html.escape(code)

    lang_label = html.escape(clean_lang.upper() if clean_lang else "TEXT")
    copy_attr = html.escape(code, quote=True)
    return (
        f'<div class="code-card">'
        f'<div class="code-head">'
        f'<span class="code-lang">{lang_label}</span>'
        f'<button type="button" class="copy-btn" data-copy="{copy_attr}">复制代码</button>'
        f"</div>"
        f'<pre class="code-body"><code>{code_html}</code></pre>'
        f"</div>"
    )


def _extract_leading_video_meta_block(text: str) -> tuple[dict[str, Any] | None, str]:
    lines = (text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    i, n = 0, len(lines)
    while i < n and not lines[i].strip():
        i += 1
    if i >= n:
        return None, text

    section_title = ""
    if lines[i].strip() in {"## 视频元信息", "# 视频元信息", "### 视频元信息"}:
        section_title = "视频元信息"
        i += 1
        while i < n and not lines[i].strip():
            i += 1

    meta_rows: list[tuple[str, str]] = []
    while i < n:
        pair = _is_meta_pair(lines[i])
        if pair is None:
            break
        meta_rows.append(pair)
        i += 1
    if len(meta_rows) < 2:
        return None, text

    orig_desc_lines: list[str] = []
    j = i
    while j < n and not lines[j].strip():
        j += 1
    if j < n and _is_orig_desc_header(lines[j]):
        j += 1
        while j < n:
            cur = lines[j]
            if _HEADING_RE.match(cur.strip()) or _HR_RE.match(cur.strip()):
                break
            orig_desc_lines.append(cur)
            j += 1
        i = j

    return {
        "title": section_title or "视频元信息",
        "rows": meta_rows,
        "orig_desc": "\n".join(orig_desc_lines).strip(),
    }, "\n".join(lines[i:]).lstrip("\n")


def _render_web_meta_card(meta: dict[str, Any]) -> str:
    title = html.escape(str(meta.get("title") or "视频元信息"))
    rows: list[tuple[str, str]] = list(meta.get("rows") or [])
    orig_desc = str(meta.get("orig_desc") or "").strip()

    row_html: list[str] = []
    for key, val in rows:
        if key in {"标签", "Tags"}:
            tags = [t.strip() for t in re.split(r"[,，、]+", val) if t.strip()]
            val_html = '<div class="chip-row compact">' + "".join(
                f'<button type="button" class="tag-chip" data-copy="{html.escape(t, quote=True)}">{html.escape(t)}</button>'
                for t in tags
            ) + "</div>"
        elif _URL_RE.fullmatch(val.strip()):
            href = html.escape(val.strip(), quote=True)
            val_html = f'<a class="url-pill" href="{href}">{href}</a>'
        else:
            val_html = _linkify_html_text_nodes(html.escape(val))
        row_html.append(
            f'<div class="prop-row"><div class="prop-key">{html.escape(key)}</div><div class="prop-val">{val_html}</div></div>'
        )

    orig_html = ""
    if orig_desc:
        desc_esc = _linkify_html_text_nodes(html.escape(orig_desc)).replace("\n", "<br/>")
        line_cnt = len([ln for ln in orig_desc.splitlines() if ln.strip()])
        orig_html = (
            f'<details class="orig-desc">'
            f'<summary><span>原视频简介</span><span class="badge-muted">{line_cnt} 行 · 点击展开</span></summary>'
            f'<div class="orig-desc-body">{desc_esc}</div>'
            f"</details>"
        )

    return (
        f'<section class="meta-card">'
        f'<div class="meta-head"><span class="meta-dot"></span><span class="meta-title">{title}</span></div>'
        f'<div class="prop-grid">{"".join(row_html)}</div>'
        f"{orig_html}</section>"
    )


def _render_markdown_web_body(text: str) -> tuple[str, list[dict[str, Any]]]:
    meta, body_md = _extract_leading_video_meta_block(text)
    prefix_html = _render_web_meta_card(meta) if meta else ""

    if MarkdownIt is not None:
        md = MarkdownIt("gfm-like", {"html": False, "breaks": True, "linkify": False})

        def _render_fence(tokens: Any, idx: int, _options: Any, _env: Any) -> str:
            tok = tokens[idx]
            info = (tok.info or "").strip().split()[0] if tok.info else ""
            return _highlight_code_web(tok.content, info)

        md.renderer.rules["fence"] = _render_fence
        rendered = md.render(body_md)
    else:
        rendered = "<p>" + html.escape(body_md).replace("\n\n", "</p><p>").replace("\n", "<br/>") + "</p>"

    def _repl_callout(m: re.Match[str]) -> str:
        label, css_kind = _CALLOUT_LABELS.get(m.group(1).lower(), ("说明", "note"))
        return (
            f'<div class="callout callout-{css_kind}">'
            f'<div class="callout-title">{label}</div>'
            f'<div class="callout-body"><p>{m.group(2).strip()}</p>{m.group(3).strip()}</div>'
            f"</div>"
        )

    rendered = _CALLOUT_BLOCK_RE.sub(_repl_callout, rendered)
    rendered = _TASK_LI_RE.sub(
        lambda m: (
            f'<li class="task-item"><span class="task-box{" checked" if m.group(1).lower() == "x" else ""}">'
            f'{"✓" if m.group(1).lower() == "x" else ""}</span>'
        ),
        rendered,
    )
    rendered = rendered.replace("<table>", '<div class="table-wrap"><table>').replace("</table>", "</table></div>")
    rendered = _linkify_html_text_nodes(_sanitize_hrefs(rendered))

    toc: list[dict[str, Any]] = []
    sec_counter = 0

    def _add_heading_id(m: re.Match[str]) -> str:
        nonlocal sec_counter
        level = int(m.group(1))
        inner = m.group(2)
        sec_counter += 1
        hid = f"sec-{sec_counter}"
        plain = _strip_tags(inner)
        if level <= 3 and plain:
            toc.append({"id": hid, "level": level, "text": plain})
        return f'<h{level} id="{hid}">{inner}</h{level}>'

    rendered = _HEADING_HTML_RE.sub(_add_heading_id, rendered)
    full_body = (prefix_html + rendered).strip()
    return (full_body or '<div class="empty-doc">（空文档）</div>'), toc


def _render_description_web_body(text: str) -> tuple[str, list[dict[str, Any]]]:
    lines = (text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out: list[str] = []
    toc: list[dict[str, Any]] = []
    i, n = 0, len(lines)
    while i < n and not lines[i].strip():
        i += 1

    if i < n:
        first = lines[i].strip()
        next_line = lines[i + 1].strip() if i + 1 < n else ""
        if (
            first
            and not _URL_RE.match(first)
            and _is_meta_pair(first) is None
            and not _CHAPTER_LINE_RE.match(first)
            and (not next_line or _is_meta_pair(next_line) is not None)
            and len(first) <= 180
        ):
            out.append(
                f'<section class="hero-title-card" id="sec-title">'
                f'<div class="hero-top"><span class="eyebrow">视频标题</span>'
                f'<span class="badge-muted">{len(first)} 字</span>'
                f'<button type="button" class="copy-btn" data-copy="{html.escape(first, quote=True)}">复制标题</button></div>'
                f'<h1 class="hero-title">{html.escape(first)}</h1></section>'
            )
            toc.append({"id": "sec-title", "level": 1, "text": "视频标题"})
            i += 1

    in_chapters = False
    chapter_rows: list[tuple[str, str]] = []
    chapter_idx = 0

    def _flush_chapters() -> None:
        nonlocal chapter_idx
        if not chapter_rows:
            return
        chapter_idx += 1
        cid = f"sec-chapters-{chapter_idx}"
        raw_chapters = "\n".join(f"{tc} {title}" for tc, title in chapter_rows)
        items_html = [
            f'<div class="chapter-row">'
            f'<a class="tc-pill" href="subflow://seek?sec={_timestamp_to_seconds(tc)}" title="在 mpv 中从此时间点起播">{html.escape(tc)}</a>'
            f'<span class="chapter-title">{_linkify_html_text_nodes(html.escape(title))}</span></div>'
            for tc, title in chapter_rows
        ]
        out.append(
            f'<section class="chapters-card" id="{cid}">'
            f'<div class="card-head"><span class="card-title">章节时间轴</span>'
            f'<span class="badge-muted">{len(chapter_rows)} 段 · 点击时间戳可在 mpv 起播</span>'
            f'<button type="button" class="copy-btn" data-copy="{html.escape(raw_chapters, quote=True)}">复制章节</button></div>'
            f'<div class="chapters-list">{"".join(items_html)}</div></section>'
        )
        toc.append({"id": cid, "level": 2, "text": f"章节时间轴 ({len(chapter_rows)})"})
        chapter_rows.clear()

    while i < n:
        line = lines[i]
        stripped = line.strip()
        if not stripped:
            _flush_chapters()
            in_chapters = False
            i += 1
            continue
        if stripped in _CHAPTER_HEADERS:
            _flush_chapters()
            in_chapters = True
            i += 1
            continue
        if stripped.startswith(("标签：", "标签:", "Tags:", "Tags：")):
            _flush_chapters()
            in_chapters = False
            tag_raw = stripped.split("：", 1)[-1] if "：" in stripped else stripped.split(":", 1)[-1]
            tags = [t.strip() for t in re.split(r"[,，、]+", tag_raw) if t.strip()]
            chips = "".join(
                f'<button type="button" class="tag-chip" data-copy="{html.escape(t, quote=True)}">#{html.escape(t)}</button>'
                for t in tags
            )
            out.append(
                f'<section class="tags-card" id="sec-tags">'
                f'<div class="card-head"><span class="card-title">发布标签</span>'
                f'<span class="badge-muted">{len(tags)} 个 · 单击复制</span>'
                f'<button type="button" class="copy-btn" data-copy="{html.escape(", ".join(tags), quote=True)}">复制全部</button></div>'
                f'<div class="chip-row">{chips}</div></section>'
            )
            toc.append({"id": "sec-tags", "level": 2, "text": "发布标签"})
            i += 1
            continue
        cm = _CHAPTER_LINE_RE.match(line)
        if cm and (in_chapters or (i + 1 < n and _CHAPTER_LINE_RE.match(lines[i + 1])) or chapter_rows):
            in_chapters = True
            chapter_rows.append((cm.group(1), cm.group(2)))
            i += 1
            continue

        _flush_chapters()
        in_chapters = False
        meta_pair = _is_meta_pair(line)
        if meta_pair is not None:
            meta_rows = [meta_pair]
            i += 1
            while i < n:
                nxt = _is_meta_pair(lines[i])
                if nxt is None:
                    break
                meta_rows.append(nxt)
                i += 1
            out.append(_render_web_meta_card({"title": "视频信息", "rows": meta_rows, "orig_desc": ""}))
            continue

        para = [stripped]
        i += 1
        while i < n:
            ns = lines[i].strip()
            if (
                not ns
                or ns in _CHAPTER_HEADERS
                or ns.startswith(("标签：", "标签:", "Tags:", "Tags："))
                or _is_meta_pair(lines[i]) is not None
                or _CHAPTER_LINE_RE.match(lines[i]) is not None
            ):
                break
            para.append(ns)
            i += 1
        out.append('<p class="desc-para">' + "<br/>".join(_linkify_html_text_nodes(html.escape(pl)) for pl in para) + "</p>")

    _flush_chapters()
    return ("\n".join(out) if out else '<div class="empty-doc">（空简介）</div>'), toc


def _render_tags_web_body(text: str) -> tuple[str, list[dict[str, Any]]]:
    tags = [t.strip() for t in re.split(r"[\r\n,，、]+", (text or "").strip()) if t.strip()]
    if not tags:
        return '<div class="empty-doc">（暂无标签）</div>', []
    comma_str = ", ".join(tags)
    hash_str = " ".join(f"#{t}" for t in tags)
    chips = "".join(
        f'<button type="button" class="tag-chip lg" data-copy="{html.escape(t, quote=True)}">#{html.escape(t)}</button>'
        for t in tags
    )
    return (
        f'<section class="tags-card">'
        f'<div class="card-head"><span class="card-title">共 {len(tags)} 个视频标签</span>'
        f'<span class="badge-muted">单击任意标签即可复制</span>'
        f'<div class="head-actions">'
        f'<button type="button" class="copy-btn" data-copy="{html.escape(comma_str, quote=True)}">逗号分隔复制</button>'
        f'<button type="button" class="copy-btn" data-copy="{html.escape(hash_str, quote=True)}">#标签 复制</button>'
        f"</div></div>"
        f'<div class="chip-row">{chips}</div></section>'
    ), []


def _css_font_token(name: str, fallback: str) -> str:
    clean = (name or fallback).strip().replace("\\", "").replace("'", "").replace('"', "").replace(";", "")
    return f"'{clean or fallback}'"


def _build_css_vars(palette: Mapping[str, Any]) -> dict[str, str]:
    dark = _is_dark_palette(palette)
    return {
        "--bg": _pal(palette, "surfaceContainer", "#1B1F27" if dark else "#FFFFFF"),
        "--surface-low": _pal(palette, "surfaceLow", "#141820" if dark else "#F6F8FA"),
        "--surface-high": _pal(palette, "surfaceHigh", "#252B36" if dark else "#EEF2F7"),
        "--fg": _pal(palette, "onSurface", "#E6EDF3" if dark else "#1F2328"),
        "--muted": _pal(palette, "onSurfaceVariant", "#8B949E" if dark else "#59636E"),
        "--primary": _pal(palette, "primary", "#6CB6FF" if dark else "#1A73E8"),
        "--primary-container": _pal(palette, "primaryContainer", "#1E3350" if dark else "#E8F0FE"),
        "--on-primary-container": _pal(palette, "onPrimaryContainer", "#D2E3FC" if dark else "#174EA6"),
        "--border": _pal(palette, "outlineVariant", "#30363D" if dark else "#D8DEE4"),
        "--border-soft": "rgba(255,255,255,0.08)" if dark else "rgba(31,35,40,0.08)",
        "--code-bg": _pal(palette, "consoleBg", "#12161D" if dark else "#F6F8FA"),
        "--code-fg": _pal(palette, "consoleFg", "#E6EDF3" if dark else "#1F2328"),
        "--code-inline-bg": "rgba(110,118,129,0.28)" if dark else "rgba(175,184,193,0.24)",
        "--row-alt": "rgba(255,255,255,0.025)" if dark else "rgba(246,248,250,0.72)",
        "--row-hover": "rgba(255,255,255,0.055)" if dark else "rgba(26,115,232,0.045)",
        "--scroll-thumb": "rgba(230,237,243,0.26)" if dark else "rgba(31,35,40,0.22)",
        "--scroll-thumb-hover": "rgba(230,237,243,0.48)" if dark else "rgba(31,35,40,0.44)",
        "--shadow-sm": "0 2px 10px rgba(0,0,0,0.28)" if dark else "0 1px 3px rgba(15,23,42,0.06)",
        "--shadow-pop": "0 12px 32px rgba(0,0,0,0.48)" if dark else "0 10px 28px rgba(15,23,42,0.12)",
        "--ui-font": _css_font_token(_pal(palette, "uiFont", "MiSans"), "MiSans"),
        "--mono-font": _css_font_token(_pal(palette, "monoFont", "JetBrains Maple Mono"), "JetBrains Maple Mono"),
    }


def render_artifact_web_payload(text: str, filename: str, palette: Mapping[str, Any]) -> dict[str, Any]:
    """Build full HTML5/CSS3 document + incremental patch payload for QtWebEngine preview."""
    kind = artifact_preview_kind(filename)
    if kind == "description":
        body_html, toc = _render_description_web_body(text)
    elif kind == "tags":
        body_html, toc = _render_tags_web_body(text)
    else:
        body_html, toc = _render_markdown_web_body(text)

    css_vars = _build_css_vars(palette)
    is_dark = _is_dark_palette(palette)
    var_decls = ";".join(f"{k}:{v}" for k, v in css_vars.items())
    toc_json = json.dumps(toc, ensure_ascii=False).replace("</", "<\\/")
    body_cls = ' class="dark"' if is_dark else ""
    shell_cls = "doc-shell has-toc" if len(toc) >= 2 else "doc-shell"

    full_html = (
        "<!doctype html>"
        '<html lang="zh-CN">'
        '<head><meta charset="utf-8"/><meta name="viewport" content="width=device-width,initial-scale=1"/>'
        f"<style>:root{{{var_decls}}}\n{_load_asset('editorial.css')}</style></head>"
        f"<body{body_cls}>"
        '<div id="toc-anchor" class="toc-anchor">'
        '<button id="toc-btn" type="button" class="toc-toggle">目录</button>'
        '<nav id="toc-pop" class="toc-popover" aria-label="文档目录"></nav></div>'
        f'<div id="doc-shell" class="{shell_cls}"><main id="doc-root">{body_html}</main></div>'
        f"<script>window.__INITIAL_TOC__ = {toc_json};{_load_asset('editorial.js')}</script>"
        "</body></html>"
    )
    return {
        "kind": kind,
        "body_html": body_html,
        "toc": toc,
        "css_vars": css_vars,
        "is_dark": is_dark,
        "full_html": full_html,
    }


def render_markdown_html(text: str, palette: Mapping[str, Any]) -> str:
    return render_markdown_qt_html(
        text,
        palette,
        sanitize_hrefs=_sanitize_hrefs,
        linkify_nodes=_linkify_html_text_nodes,
    )


def render_description_html(text: str, palette: Mapping[str, Any]) -> str:
    return render_description_qt_html(text, palette, is_meta_pair=_is_meta_pair)


def render_tags_html(text: str, palette: Mapping[str, Any]) -> str:
    return render_tags_qt_html(text, palette)


def render_artifact_html(text: str, filename: str, palette: Mapping[str, Any]) -> str:
    """Dispatch artifact text to the Qt RichText fallback renderer."""
    kind = artifact_preview_kind(filename)
    if kind == "description":
        return render_description_html(text, palette)
    if kind == "tags":
        return render_tags_html(text, palette)
    return render_markdown_html(text, palette)
