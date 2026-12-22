"""Lightweight, XSS-safe Markdown & video description RichText HTML renderer for Qt Quick."""

from __future__ import annotations

import html
import re
from typing import Any, Mapping

_META_KEYS = frozenset({
    "原视频", "原标题", "原作者", "上传时间", "标签", "原简介",
    "来源", "频道", "发布时间", "视频链接", "标题", "简介",
    "Original URL", "Original Title", "Channel", "Uploader", "Upload Date", "Tags",
})

_URL_RE = re.compile(r"https?://[^\s<>\"'\)\]]+")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^\s\)]+)\)")
_INLINE_CODE_RE = re.compile(r"`([^`]+)`")
_BOLD_RE = re.compile(r"\*\*([^*]+)\*\*")
_ITALIC_RE = re.compile(r"(?<!\*)\*([^*\n]+)\*(?!\*)")
_STRIKE_RE = re.compile(r"~~([^~]+)~~")
_HEADING_RE = re.compile(r"^(#{1,4})\s+(.*)$")
_HR_RE = re.compile(r"^\s*(?:---+|\*\*\*+|___+)\s*$")
_UL_RE = re.compile(r"^(\s*)[-*+]\s+(.*)$")
_OL_RE = re.compile(r"^(\s*)(\d+)\.\s+(.*)$")
_TABLE_SEP_RE = re.compile(r"^\s*\|?(?:\s*:?-{2,}:?\s*\|)+\s*:?-{2,}:?\s*\|?\s*$")
_CHAPTER_LINE_RE = re.compile(r"^\s*((?:\d{1,2}:)?\d{1,2}:\d{2})\s+(.+?)\s*$")
_META_LINE_RE = re.compile(r"^\s*([^：:\n]{1,18})[：:]\s*(.*)$")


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


def _format_inline(raw: str, palette: Mapping[str, Any]) -> str:
    """Escape raw text and convert safe Markdown inline spans and URLs to Qt RichText HTML."""
    primary = _pal(palette, "primary", "#1A73E8")
    code_bg = _pal(palette, "surfaceHigh", "#E9EEF6")
    code_fg = _pal(palette, "onSurface", "#1F2328")
    mono_font = _pal(palette, "monoFont", "Consolas, monospace")

    placeholders: list[str] = []

    def _stash(html_fragment: str) -> str:
        idx = len(placeholders)
        placeholders.append(html_fragment)
        return f"\x00PH{idx}\x00"

    # 1. Inline code spans first so contents are never parsed as emphasis or URLs
    def _repl_code(m: re.Match[str]) -> str:
        esc = html.escape(m.group(1))
        return _stash(
            f'<span style="font-family:{mono_font};font-size:12px;'
            f'background-color:{code_bg};color:{code_fg};">&nbsp;{esc}&nbsp;</span>'
        )

    text = _INLINE_CODE_RE.sub(_repl_code, raw)

    # 2. Markdown links [label](https://...)
    def _repl_md_link(m: re.Match[str]) -> str:
        label = html.escape(m.group(1))
        href = html.escape(m.group(2), quote=True)
        return _stash(f'<a href="{href}" style="color:{primary};text-decoration:none;">{label}</a>')

    text = _MD_LINK_RE.sub(_repl_md_link, text)

    # 3. Bare http(s) URLs
    def _repl_url(m: re.Match[str]) -> str:
        url = m.group(0)
        trailing = ""
        while url and url[-1] in ".,;:!?。，；：！？":
            trailing = url[-1] + trailing
            url = url[:-1]
        href = html.escape(url, quote=True)
        return _stash(f'<a href="{href}" style="color:{primary};text-decoration:none;">{href}</a>') + html.escape(trailing)

    text = _URL_RE.sub(_repl_url, text)

    # 4. Escape remaining plain text, then apply bold / italic / strikethrough
    text = html.escape(text)
    text = _BOLD_RE.sub(r"<b>\1</b>", text)
    text = _ITALIC_RE.sub(r"<i>\1</i>", text)
    text = _STRIKE_RE.sub(r"<s>\1</s>", text)

    for idx, frag in enumerate(placeholders):
        text = text.replace(f"\x00PH{idx}\x00", frag)
    return text


def _split_table_row(line: str) -> list[str]:
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    return [cell.strip() for cell in stripped.split("|")]


def _is_meta_pair(line: str) -> tuple[str, str] | None:
    m = _META_LINE_RE.match(line)
    if not m:
        return None
    key = m.group(1).strip()
    val = m.group(2).strip()
    if key in _META_KEYS and val:
        return key, val
    return None


def _render_meta_table(rows: list[tuple[str, str]], palette: Mapping[str, Any]) -> str:
    bg = _pal(palette, "surfaceLow", "#F5F7FA")
    border = _pal(palette, "outlineVariant", "#D8E0EB")
    fg = _pal(palette, "onSurface", "#1F2328")
    muted = _pal(palette, "onSurfaceVariant", "#5F6368")
    trs: list[str] = []
    for key, val in rows:
        trs.append(
            f"<tr>"
            f'<td width="88" style="padding:5px 10px;color:{muted};font-size:12px;'
            f'font-weight:600;vertical-align:top;white-space:nowrap;">{html.escape(key)}</td>'
            f'<td style="padding:5px 10px;color:{fg};font-size:12.5px;vertical-align:top;">'
            f"{_format_inline(val, palette)}</td>"
            f"</tr>"
        )
    return (
        f'<table width="100%" cellspacing="0" cellpadding="0" '
        f'style="background-color:{bg};border:1px solid {border};margin-top:6px;margin-bottom:12px;">'
        + "".join(trs)
        + "</table>"
    )


def _render_tag_chips(tags: list[str], palette: Mapping[str, Any]) -> str:
    chip_bg = _pal(palette, "primaryContainer", "#E8F0FE")
    chip_fg = _pal(palette, "onPrimaryContainer", "#174EA6")
    parts = [
        f'<span style="background-color:{chip_bg};color:{chip_fg};font-size:12px;font-weight:500;">'
        f"&nbsp;&nbsp;{html.escape(t)}&nbsp;&nbsp;</span>"
        for t in tags
        if t.strip()
    ]
    return '<p style="margin:6px 0 12px 0;line-height:190%;">' + " &nbsp; ".join(parts) + "</p>"


def _wrap_document(body_html: str, palette: Mapping[str, Any]) -> str:
    fg = _pal(palette, "onSurface", "#1F2328")
    ui_font = _pal(palette, "uiFont", "Microsoft YaHei UI, Segoe UI, sans-serif")
    return (
        f'<div style="font-family:{ui_font};font-size:13.5px;color:{fg};line-height:165%;">'
        f"{body_html}</div>"
    )


def render_markdown_html(text: str, palette: Mapping[str, Any]) -> str:
    """Render Markdown (headings, GFM tables, lists, metadata blocks, code, links) to Qt RichText HTML."""
    fg = _pal(palette, "onSurface", "#1F2328")
    muted = _pal(palette, "onSurfaceVariant", "#5F6368")
    primary = _pal(palette, "primary", "#1A73E8")
    surface_low = _pal(palette, "surfaceLow", "#F5F7FA")
    surface_high = _pal(palette, "surfaceHigh", "#E9EEF6")
    border = _pal(palette, "outlineVariant", "#D8E0EB")
    code_bg = _pal(palette, "consoleBg", "#F3F6FA")
    code_fg = _pal(palette, "consoleFg", "#1F2328")
    mono_font = _pal(palette, "monoFont", "Consolas, monospace")

    lines = (text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out: list[str] = []
    i = 0
    n = len(lines)

    while i < n:
        line = lines[i]
        stripped = line.strip()

        if not stripped:
            i += 1
            continue

        # 1. Fenced code block ```
        if stripped.startswith("```"):
            code_lines: list[str] = []
            i += 1
            while i < n and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            if i < n:
                i += 1
            code_esc = html.escape("\n".join(code_lines))
            out.append(
                f'<table width="100%" cellspacing="0" cellpadding="10" '
                f'style="background-color:{code_bg};border:1px solid {border};margin:8px 0 12px 0;">'
                f'<tr><td style="font-family:{mono_font};font-size:12px;color:{code_fg};'
                f'white-space:pre-wrap;">{code_esc}</td></tr></table>'
            )
            continue

        # 2. Horizontal rule (Qt QTextDocument renders <hr> black; use a theme-tinted 1px table bar)
        if _HR_RE.match(stripped):
            out.append(
                f'<table width="100%" cellspacing="0" cellpadding="0" border="0" style="margin:14px 0;">'
                f'<tr><td height="1" bgcolor="{border}" style="font-size:1px;line-height:1px;">&nbsp;</td></tr></table>'
            )
            i += 1
            continue

        # 3. Headings (# .. ####)
        hm = _HEADING_RE.match(stripped)
        if hm:
            level = len(hm.group(1))
            content = _format_inline(hm.group(2).strip(), palette)
            if level == 1:
                out.append(
                    f'<p style="font-size:19px;font-weight:700;color:{fg};'
                    f'margin:10px 0 8px 0;padding-bottom:6px;border-bottom:1px solid {border};">{content}</p>'
                )
            elif level == 2:
                out.append(
                    f'<p style="font-size:16px;font-weight:700;color:{primary};'
                    f'margin:16px 0 6px 0;">{content}</p>'
                )
            elif level == 3:
                out.append(
                    f'<p style="font-size:14.5px;font-weight:600;color:{fg};'
                    f'margin:12px 0 4px 0;">{content}</p>'
                )
            else:
                out.append(
                    f'<p style="font-size:13.5px;font-weight:600;color:{muted};'
                    f'margin:10px 0 4px 0;">{content}</p>'
                )
            i += 1
            continue

        # 4. GFM Pipe Table
        if "|" in line and i + 1 < n and _TABLE_SEP_RE.match(lines[i + 1]):
            headers = _split_table_row(line)
            i += 2
            body_rows: list[list[str]] = []
            while i < n and lines[i].strip() and "|" in lines[i]:
                body_rows.append(_split_table_row(lines[i]))
                i += 1
            col_count = max(len(headers), max((len(r) for r in body_rows), default=0))
            ths = "".join(
                f'<th align="left" bgcolor="{surface_high}" style="color:{fg};'
                f'font-size:12.5px;font-weight:600;padding:7px 10px;">'
                f"{_format_inline(headers[c] if c < len(headers) else '', palette)}</th>"
                for c in range(col_count)
            )
            trs: list[str] = [f"<tr>{ths}</tr>"]
            for r_idx, row in enumerate(body_rows):
                bg_attr = f' bgcolor="{surface_low}"' if (r_idx % 2 == 1) else ""
                tds = "".join(
                    f'<td{bg_attr} style="color:{fg};font-size:12.5px;'
                    f'padding:7px 10px;vertical-align:top;">'
                    f"{_format_inline(row[c] if c < len(row) else '', palette)}</td>"
                    for c in range(col_count)
                )
                trs.append(f"<tr>{tds}</tr>")
            out.append(
                f'<table width="100%" cellspacing="0" cellpadding="0" border="1" '
                f'style="border-color:{border};border-style:solid;margin:8px 0 14px 0;">'
                + "".join(trs)
                + "</table>"
            )
            continue

        # 5. Blockquote (> ...)
        if stripped.startswith(">"):
            q_lines: list[str] = []
            while i < n and lines[i].strip().startswith(">"):
                q_lines.append(lines[i].strip().lstrip(">").strip())
                i += 1
            q_html = "<br/>".join(_format_inline(ql, palette) for ql in q_lines)
            out.append(
                f'<table width="100%" cellspacing="0" cellpadding="0" border="0" '
                f'bgcolor="{surface_low}" style="margin:8px 0 12px 0;">'
                f'<tr><td width="4" bgcolor="{primary}"></td>'
                f'<td style="padding:9px 14px;color:{muted};font-size:13px;">{q_html}</td></tr></table>'
            )
            continue

        # 6. Contiguous metadata key: value block (e.g. glossary.md top video metadata)
        meta_pair = _is_meta_pair(line)
        if meta_pair is not None:
            meta_rows: list[tuple[str, str]] = [meta_pair]
            i += 1
            while i < n:
                nxt = _is_meta_pair(lines[i])
                if nxt is None:
                    break
                meta_rows.append(nxt)
                i += 1
            out.append(_render_meta_table(meta_rows, palette))
            continue

        # 7. Unordered list
        if _UL_RE.match(line):
            items: list[str] = []
            while i < n:
                um = _UL_RE.match(lines[i])
                if not um:
                    break
                indent = len(um.group(1))
                pad = "margin-left:18px;" if indent >= 2 else ""
                items.append(f'<li style="margin:3px 0;{pad}">{_format_inline(um.group(2).strip(), palette)}</li>')
                i += 1
            out.append('<ul style="margin:4px 0 10px 0;padding-left:20px;">' + "".join(items) + "</ul>")
            continue

        # 8. Ordered list
        if _OL_RE.match(line):
            items = []
            while i < n:
                om = _OL_RE.match(lines[i])
                if not om:
                    break
                items.append(f'<li style="margin:3px 0;">{_format_inline(om.group(3).strip(), palette)}</li>')
                i += 1
            out.append('<ol style="margin:4px 0 10px 0;padding-left:22px;">' + "".join(items) + "</ol>")
            continue

        # 9. Regular paragraph (merge consecutive plain text lines)
        para: list[str] = [stripped]
        i += 1
        while i < n:
            nxt_raw = lines[i]
            nxt_s = nxt_raw.strip()
            if (
                not nxt_s
                or nxt_s.startswith(("```", ">"))
                or _HEADING_RE.match(nxt_s)
                or _HR_RE.match(nxt_s)
                or _UL_RE.match(nxt_raw)
                or _OL_RE.match(nxt_raw)
                or _is_meta_pair(nxt_raw) is not None
                or ("|" in nxt_raw and i + 1 < n and _TABLE_SEP_RE.match(lines[i + 1]))
            ):
                break
            para.append(nxt_s)
            i += 1
        out.append(
            f'<p style="margin:4px 0 10px 0;color:{fg};">'
            + "<br/>".join(_format_inline(pl, palette) for pl in para)
            + "</p>"
        )

    if not out:
        out.append(f'<p style="color:{muted};">（空文档）</p>')
    return _wrap_document("".join(out), palette)


def render_description_html(text: str, palette: Mapping[str, Any]) -> str:
    """Render video .description / .zh.description as a clean publishing-ready preview card."""
    fg = _pal(palette, "onSurface", "#1F2328")
    muted = _pal(palette, "onSurfaceVariant", "#5F6368")
    primary = _pal(palette, "primary", "#1A73E8")
    chip_bg = _pal(palette, "primaryContainer", "#E8F0FE")
    chip_fg = _pal(palette, "onPrimaryContainer", "#174EA6")
    surface_low = _pal(palette, "surfaceLow", "#F5F7FA")
    border = _pal(palette, "outlineVariant", "#D8E0EB")
    mono_font = _pal(palette, "monoFont", "Consolas, monospace")

    lines = (text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out: list[str] = []
    i = 0
    n = len(lines)

    while i < n and not lines[i].strip():
        i += 1

    # Detect translated title on first non-empty line (followed by blank line or metadata block)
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
                f'<table width="100%" cellspacing="0" cellpadding="0" border="0" '
                f'bgcolor="{surface_low}" style="border:1px solid {border};margin:2px 0 12px 0;">'
                f'<tr><td width="4" bgcolor="{primary}"></td>'
                f'<td style="padding:10px 14px;">'
                f'<div style="font-size:11px;font-weight:600;color:{muted};margin-bottom:4px;">视频标题</div>'
                f'<div style="font-size:17px;font-weight:700;color:{fg};line-height:140%;">'
                f"{html.escape(first)}</div></td></tr></table>"
            )
            i += 1

    in_chapters = False
    chapter_rows: list[tuple[str, str]] = []

    def _flush_chapters() -> None:
        if not chapter_rows:
            return
        trs = []
        for tc, title in chapter_rows:
            trs.append(
                f"<tr>"
                f'<td width="76" style="padding:5px 8px;vertical-align:top;white-space:nowrap;">'
                f'<span style="font-family:{mono_font};font-size:12px;font-weight:600;'
                f'background-color:{chip_bg};color:{chip_fg};">&nbsp;{html.escape(tc)}&nbsp;</span></td>'
                f'<td style="padding:5px 8px;color:{fg};font-size:13px;vertical-align:top;">'
                f"{_format_inline(title, palette)}</td>"
                f"</tr>"
            )
        out.append(
            f'<table width="100%" cellspacing="0" cellpadding="0" '
            f'style="background-color:{surface_low};border:1px solid {border};margin:6px 0 14px 0;">'
            + "".join(trs)
            + "</table>"
        )
        chapter_rows.clear()

    while i < n:
        line = lines[i]
        stripped = line.strip()
        if not stripped:
            _flush_chapters()
            in_chapters = False
            i += 1
            continue

        # Section headers like "章节：" / "Chapters:" / "标签：..."
        if stripped in {"章节：", "章节:", "Chapters:", "Chapters：", "时间轴：", "时间轴:"}:
            _flush_chapters()
            in_chapters = True
            out.append(
                f'<p style="font-size:14.5px;font-weight:700;color:{primary};margin:14px 0 4px 0;">'
                f"{html.escape(stripped.rstrip('：:'))}</p>"
            )
            i += 1
            continue

        if stripped.startswith(("标签：", "标签:", "Tags:", "Tags：")):
            _flush_chapters()
            in_chapters = False
            tag_raw = stripped.split("：", 1)[-1] if "：" in stripped else stripped.split(":", 1)[-1]
            tags = [t.strip() for t in re.split(r"[,，、]+", tag_raw) if t.strip()]
            out.append(f'<p style="font-size:13px;font-weight:600;color:{muted};margin:12px 0 2px 0;">标签</p>')
            out.append(_render_tag_chips(tags, palette))
            i += 1
            continue

        # Chapter timestamp rows (either inside 章节： or standalone contiguous timestamp lines)
        cm = _CHAPTER_LINE_RE.match(line)
        if cm and (in_chapters or (i + 1 < n and _CHAPTER_LINE_RE.match(lines[i + 1])) or chapter_rows):
            if not in_chapters and not chapter_rows:
                out.append(f'<p style="font-size:14.5px;font-weight:700;color:{primary};margin:14px 0 4px 0;">章节时间轴</p>')
            in_chapters = True
            chapter_rows.append((cm.group(1), cm.group(2)))
            i += 1
            continue

        _flush_chapters()
        in_chapters = False

        # Contiguous metadata key-value pairs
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
            out.append(_render_meta_table(meta_rows, palette))
            continue

        # Paragraph
        para: list[str] = [stripped]
        i += 1
        while i < n:
            ns = lines[i].strip()
            if (
                not ns
                or ns in {"章节：", "章节:", "Chapters:", "Chapters：", "时间轴：", "时间轴:"}
                or ns.startswith(("标签：", "标签:", "Tags:", "Tags："))
                or _is_meta_pair(lines[i]) is not None
                or _CHAPTER_LINE_RE.match(lines[i]) is not None
            ):
                break
            para.append(ns)
            i += 1
        out.append(
            f'<p style="margin:5px 0 10px 0;color:{fg};">'
            + "<br/>".join(_format_inline(pl, palette) for pl in para)
            + "</p>"
        )

    _flush_chapters()
    if not out:
        out.append(f'<p style="color:{muted};">（空简介）</p>')
    return _wrap_document("".join(out), palette)


def render_tags_html(text: str, palette: Mapping[str, Any]) -> str:
    """Render .tags.txt as clean tag chips with tag count."""
    muted = _pal(palette, "onSurfaceVariant", "#5F6368")
    raw = (text or "").strip()
    tags = [t.strip() for t in re.split(r"[\r\n,，]+", raw) if t.strip()]
    if not tags:
        return _wrap_document(f'<p style="color:{muted};">（暂无标签）</p>', palette)
    header = f'<p style="font-size:13px;font-weight:600;color:{muted};margin:2px 0 8px 0;">共 {len(tags)} 个视频标签</p>'
    return _wrap_document(header + _render_tag_chips(tags, palette), palette)


def render_artifact_html(text: str, filename: str, palette: Mapping[str, Any]) -> str:
    """Dispatch artifact text to the appropriate rich preview renderer."""
    kind = artifact_preview_kind(filename)
    if kind == "markdown":
        return render_markdown_html(text, palette)
    if kind == "description":
        return render_description_html(text, palette)
    if kind == "tags":
        return render_tags_html(text, palette)
    return render_markdown_html(text, palette)
