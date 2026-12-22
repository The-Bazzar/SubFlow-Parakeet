"""Lightweight Qt QTextDocument RichText fallback renderer (offscreen / headless mode)."""

from __future__ import annotations

import html
import re
from typing import Any, Callable, Mapping

try:
    from markdown_it import MarkdownIt
except ImportError:  # pragma: no cover
    MarkdownIt = None  # type: ignore[assignment]

_URL_RE = re.compile(r"https?://[^\s<>\"'\)\]]+")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^\s\)]+)\)")
_INLINE_CODE_RE = re.compile(r"`([^`]+)`")
_BOLD_RE = re.compile(r"\*\*([^*]+)\*\*")
_ITALIC_RE = re.compile(r"(?<!\*)\*([^*\n]+)\*(?!\*)")
_STRIKE_RE = re.compile(r"~~([^~]+)~~")
_CHAPTER_LINE_RE = re.compile(r"^\s*((?:\d{1,2}:)?\d{1,2}:\d{2})\s+(.+?)\s*$")


def _pal(palette: Mapping[str, Any], key: str, default: str) -> str:
    val = palette.get(key)
    return str(val) if val else default


def _format_inline_qt(raw: str, palette: Mapping[str, Any]) -> str:
    primary = _pal(palette, "primary", "#1A73E8")
    code_bg = _pal(palette, "surfaceHigh", "#E9EEF6")
    code_fg = _pal(palette, "onSurface", "#1F2328")
    mono_font = _pal(palette, "monoFont", "Consolas, monospace")

    placeholders: list[str] = []

    def _stash(frag: str) -> str:
        idx = len(placeholders)
        placeholders.append(frag)
        return f"\x00PH{idx}\x00"

    text = _INLINE_CODE_RE.sub(
        lambda m: _stash(
            f'<span style="font-family:{mono_font};font-size:12px;'
            f'background-color:{code_bg};color:{code_fg};">&nbsp;{html.escape(m.group(1))}&nbsp;</span>'
        ),
        raw,
    )
    text = _MD_LINK_RE.sub(
        lambda m: _stash(
            f'<a href="{html.escape(m.group(2), quote=True)}" style="color:{primary};text-decoration:none;">'
            f"{html.escape(m.group(1))}</a>"
        ),
        text,
    )

    def _repl_url(m: re.Match[str]) -> str:
        url = m.group(0)
        trailing = ""
        while url and url[-1] in ".,;:!?。，；：！？":
            trailing = url[-1] + trailing
            url = url[:-1]
        href = html.escape(url, quote=True)
        return _stash(f'<a href="{href}" style="color:{primary};text-decoration:none;">{href}</a>') + html.escape(trailing)

    text = _URL_RE.sub(_repl_url, text)
    text = html.escape(text)
    text = _BOLD_RE.sub(r"<b>\1</b>", text)
    text = _ITALIC_RE.sub(r"<i>\1</i>", text)
    text = _STRIKE_RE.sub(r"<s>\1</s>", text)
    for idx, frag in enumerate(placeholders):
        text = text.replace(f"\x00PH{idx}\x00", frag)
    return text


def _wrap_qt_doc(body_html: str, palette: Mapping[str, Any]) -> str:
    fg = _pal(palette, "onSurface", "#1F2328")
    ui_font = _pal(palette, "uiFont", "Microsoft YaHei UI, Segoe UI, sans-serif")
    return f'<div style="font-family:{ui_font};font-size:13.5px;color:{fg};line-height:168%;">{body_html}</div>'


def render_markdown_qt_html(
    text: str,
    palette: Mapping[str, Any],
    *,
    sanitize_hrefs: Callable[[str], str],
    linkify_nodes: Callable[[str], str],
) -> str:
    fg = _pal(palette, "onSurface", "#1F2328")
    muted = _pal(palette, "onSurfaceVariant", "#5F6368")
    primary = _pal(palette, "primary", "#1A73E8")
    surface_low = _pal(palette, "surfaceLow", "#F5F7FA")
    surface_high = _pal(palette, "surfaceHigh", "#E9EEF6")
    border = _pal(palette, "outlineVariant", "#D8E0EB")

    if MarkdownIt is not None:
        md = MarkdownIt("gfm-like", {"html": False, "breaks": True, "linkify": False})
        raw_html = linkify_nodes(sanitize_hrefs(md.render((text or "").replace("\r\n", "\n"))))
        raw_html = (
            raw_html.replace("<strong>", "<b>").replace("</strong>", "</b>")
            .replace("<table>", f'<table width="100%" cellspacing="0" cellpadding="6" border="1" style="border-color:{border};border-style:solid;margin:8px 0 14px 0;">')
            .replace("<th>", f'<th align="left" bgcolor="{surface_high}" style="color:{fg};font-size:12.5px;font-weight:600;padding:7px 10px;">')
            .replace("<td>", f'<td style="color:{fg};font-size:12.5px;padding:7px 10px;vertical-align:top;">')
            .replace("<h1>", f'<h1 style="font-size:19px;font-weight:700;color:{fg};margin:10px 0 8px 0;">')
            .replace("<h2>", f'<h2 style="font-size:16px;font-weight:700;color:{primary};margin:16px 0 6px 0;">')
            .replace("<h3>", f'<h3 style="font-size:14.5px;font-weight:600;color:{fg};margin:12px 0 4px 0;">')
            .replace("<hr />", f'<table width="100%" cellspacing="0" cellpadding="0" border="0" style="margin:14px 0;"><tr><td height="1" bgcolor="{border}" style="font-size:1px;line-height:1px;">&nbsp;</td></tr></table>')
            .replace("<blockquote>", f'<blockquote style="background-color:{surface_low};color:{muted};padding:8px 12px;margin:8px 0;">')
        )
        return _wrap_qt_doc(raw_html or f'<p style="color:{muted};">（空文档）</p>', palette)
    return _wrap_qt_doc(f'<p style="color:{fg};">{_format_inline_qt(text or "", palette)}</p>', palette)


def render_description_qt_html(
    text: str,
    palette: Mapping[str, Any],
    *,
    is_meta_pair: Callable[[str], tuple[str, str] | None],
) -> str:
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
    if i < n:
        first = lines[i].strip()
        next_line = lines[i + 1].strip() if i + 1 < n else ""
        if (
            first
            and not _URL_RE.match(first)
            and is_meta_pair(first) is None
            and not _CHAPTER_LINE_RE.match(first)
            and (not next_line or is_meta_pair(next_line) is not None)
            and len(first) <= 180
        ):
            out.append(
                f'<table width="100%" cellspacing="0" cellpadding="0" border="0" '
                f'bgcolor="{surface_low}" style="border:1px solid {border};margin:2px 0 12px 0;">'
                f'<tr><td width="4" bgcolor="{primary}"></td><td style="padding:10px 14px;">'
                f'<div style="font-size:11px;font-weight:600;color:{muted};margin-bottom:4px;">视频标题</div>'
                f'<div style="font-size:17px;font-weight:700;color:{fg};">{html.escape(first)}</div></td></tr></table>'
            )
            i += 1

    while i < n:
        stripped = lines[i].strip()
        if not stripped:
            i += 1
            continue
        cm = _CHAPTER_LINE_RE.match(lines[i])
        if cm:
            out.append(
                f'<p style="margin:3px 0;"><span style="font-family:{mono_font};font-size:12px;'
                f'background-color:{chip_bg};color:{chip_fg};">&nbsp;{html.escape(cm.group(1))}&nbsp;</span> '
                f"{_format_inline_qt(cm.group(2), palette)}</p>"
            )
            i += 1
            continue
        out.append(f'<p style="margin:4px 0 9px 0;">{_format_inline_qt(stripped, palette)}</p>')
        i += 1

    return _wrap_qt_doc("".join(out) or f'<p style="color:{muted};">（空简介）</p>', palette)


def render_tags_qt_html(text: str, palette: Mapping[str, Any]) -> str:
    muted = _pal(palette, "onSurfaceVariant", "#5F6368")
    chip_bg = _pal(palette, "primaryContainer", "#E8F0FE")
    chip_fg = _pal(palette, "onPrimaryContainer", "#174EA6")
    tags = [t.strip() for t in re.split(r"[\r\n,，、]+", (text or "").strip()) if t.strip()]
    if not tags:
        return _wrap_qt_doc(f'<p style="color:{muted};">（暂无标签）</p>', palette)
    chips = " &nbsp; ".join(
        f'<span style="background-color:{chip_bg};color:{chip_fg};font-size:12px;">&nbsp;&nbsp;{html.escape(t)}&nbsp;&nbsp;</span>'
        for t in tags
    )
    return _wrap_qt_doc(f'<p style="font-size:13px;font-weight:600;color:{muted};">共 {len(tags)} 个视频标签</p><p>{chips}</p>', palette)
