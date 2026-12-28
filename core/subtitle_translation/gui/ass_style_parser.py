"""Pure-Python lossless parser, serializer, and presets for template.ass ([V4+ Styles])."""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any

STANDARD_STYLE_FIELDS = [
    "Name",
    "Fontname",
    "Fontsize",
    "PrimaryColour",
    "SecondaryColour",
    "OutlineColour",
    "BackColour",
    "Bold",
    "Italic",
    "Underline",
    "StrikeOut",
    "ScaleX",
    "ScaleY",
    "Spacing",
    "Angle",
    "BorderStyle",
    "Outline",
    "Shadow",
    "Alignment",
    "MarginL",
    "MarginR",
    "MarginV",
    "Encoding",
]


def _clamp_byte(value: int) -> int:
    return max(0, min(255, int(value)))


def ass_color_to_rgba(raw: str) -> tuple[int, int, int, int]:
    """Convert ASS &HAABBGGRR (or &HBBGGRR) to RGBA (0..255 where 255 is opaque)."""
    cleaned = (raw or "").strip().upper()
    if cleaned.startswith("&H"):
        cleaned = cleaned[2:]
    elif cleaned.startswith("#"):
        cleaned = cleaned[1:]
    cleaned = cleaned.rstrip("&")

    if len(cleaned) == 6:
        try:
            b = int(cleaned[0:2], 16)
            g = int(cleaned[2:4], 16)
            r = int(cleaned[4:6], 16)
            return (r, g, b, 255)
        except ValueError:
            return (255, 255, 255, 255)
    if len(cleaned) == 8:
        try:
            ass_alpha = int(cleaned[0:2], 16)
            b = int(cleaned[2:4], 16)
            g = int(cleaned[4:6], 16)
            r = int(cleaned[6:8], 16)
            return (r, g, b, 255 - ass_alpha)
        except ValueError:
            return (255, 255, 255, 255)
    return (255, 255, 255, 255)


def rgba_to_ass_color(r: int, g: int, b: int, a: int = 255) -> str:
    """Convert RGBA (255=opaque) to standard ASS &HAABBGGRR (00=opaque, FF=transparent)."""
    rr = _clamp_byte(r)
    gg = _clamp_byte(g)
    bb = _clamp_byte(b)
    ass_alpha = 255 - _clamp_byte(a)
    return f"&H{ass_alpha:02X}{bb:02X}{gg:02X}{rr:02X}"


def _fmt_num(value: float) -> str:
    if abs(value - round(value)) < 1e-6:
        return str(int(round(value)))
    return f"{value:.2f}".rstrip("0").rstrip(".")


@dataclass
class AssStyle:
    name: str
    fontname: str = "Microsoft YaHei UI"
    fontsize: float = 64.0
    primary_colour: str = "&H00FFFFFF"
    secondary_colour: str = "&H0000FFFF"
    outline_colour: str = "&H001A1A1A"
    back_colour: str = "&H00000000"
    bold: bool = False
    italic: bool = False
    underline: bool = False
    strikeout: bool = False
    scale_x: float = 100.0
    scale_y: float = 100.0
    spacing: float = 0.0
    angle: float = 0.0
    border_style: int = 1
    outline: float = 3.0
    shadow: float = 1.0
    alignment: int = 2
    margin_l: int = 0
    margin_r: int = 0
    margin_v: int = 20
    encoding: int = 1
    extra_fields: dict[str, str] = field(default_factory=dict)

    def to_field_map(self) -> dict[str, str]:
        mapping = {
            "Name": self.name,
            "Fontname": self.fontname,
            "Fontsize": _fmt_num(self.fontsize),
            "PrimaryColour": self.primary_colour,
            "SecondaryColour": self.secondary_colour,
            "OutlineColour": self.outline_colour,
            "BackColour": self.back_colour,
            "Bold": "-1" if self.bold else "0",
            "Italic": "-1" if self.italic else "0",
            "Underline": "-1" if self.underline else "0",
            "StrikeOut": "-1" if self.strikeout else "0",
            "ScaleX": _fmt_num(self.scale_x),
            "ScaleY": _fmt_num(self.scale_y),
            "Spacing": _fmt_num(self.spacing),
            "Angle": _fmt_num(self.angle),
            "BorderStyle": str(int(self.border_style)),
            "Outline": _fmt_num(self.outline),
            "Shadow": _fmt_num(self.shadow),
            "Alignment": str(int(self.alignment)),
            "MarginL": str(int(self.margin_l)),
            "MarginR": str(int(self.margin_r)),
            "MarginV": str(int(self.margin_v)),
            "Encoding": str(int(self.encoding)),
        }
        for key, val in self.extra_fields.items():
            mapping.setdefault(key, val)
        return mapping

    def serialize(self, format_fields: list[str]) -> str:
        fmap = self.to_field_map()
        values = [fmap.get(col, "0") for col in format_fields]
        return "Style: " + ",".join(values)


@dataclass
class AssTemplateDocument:
    lines: list[str]
    newline: str
    trailing_newline: bool
    play_res_x: int
    play_res_y: int
    format_fields: list[str]
    styles: dict[str, AssStyle]
    style_line_indices: dict[str, int]
    dirty_styles: set[str] = field(default_factory=set)

    def clone(self) -> AssTemplateDocument:
        return copy.deepcopy(self)

    def mark_dirty(self, style_name: str) -> None:
        if style_name in self.styles:
            self.dirty_styles.add(style_name)


def _to_float(raw: str, default: float) -> float:
    try:
        return float(raw.strip())
    except (TypeError, ValueError):
        return default


def _to_int(raw: str, default: int) -> int:
    try:
        return int(round(float(raw.strip())))
    except (TypeError, ValueError):
        return default


def _to_bool(raw: str) -> bool:
    return raw.strip() in {"-1", "1", "true", "True"}


def parse_ass_template(text: str) -> AssTemplateDocument:
    """Parse an ASS v4+ template into structured AssStyle records while preserving raw lines."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("template.ass 内容为空")

    newline = "\r\n" if "\r\n" in text else "\n"
    trailing_newline = text.endswith("\n")
    raw_lines = text.splitlines()

    section = ""
    play_res_x = 1920
    play_res_y = 1080
    format_fields: list[str] = []
    styles: dict[str, AssStyle] = {}
    style_line_indices: dict[str, int] = {}

    for idx, line in enumerate(raw_lines):
        stripped = line.strip()
        if not stripped or stripped.startswith(";"):
            continue
        if stripped.startswith("[") and stripped.endswith("]"):
            section = stripped[1:-1].strip().lower()
            continue

        if section == "script info":
            if ":" in stripped:
                k, v = stripped.split(":", 1)
                kl = k.strip().lower()
                if kl == "playresx":
                    play_res_x = max(320, _to_int(v, 1920))
                elif kl == "playresy":
                    play_res_y = max(240, _to_int(v, 1080))
        elif section in {"v4+ styles", "v4 styles"}:
            if stripped.lower().startswith("format:"):
                raw_cols = stripped.split(":", 1)[1]
                format_fields = [col.strip() for col in raw_cols.split(",") if col.strip()]
            elif stripped.lower().startswith("style:"):
                cols = format_fields or list(STANDARD_STYLE_FIELDS)
                body = stripped.split(":", 1)[1].lstrip()
                parts = [p.strip() for p in body.split(",")]
                if len(parts) < len(cols):
                    raise ValueError(f"第 {idx + 1} 行 Style 字段数量不足（需要 {len(cols)}，实际 {len(parts)}）")
                row = dict(zip(cols, parts[: len(cols)], strict=False))
                name = row.get("Name", "").strip()
                if not name:
                    raise ValueError(f"第 {idx + 1} 行 Style 缺少 Name 字段")
                known_keys = set(STANDARD_STYLE_FIELDS)
                extras = {k: v for k, v in row.items() if k not in known_keys}
                styles[name] = AssStyle(
                    name=name,
                    fontname=row.get("Fontname", "Microsoft YaHei UI"),
                    fontsize=_to_float(row.get("Fontsize", "64"), 64.0),
                    primary_colour=row.get("PrimaryColour", "&H00FFFFFF"),
                    secondary_colour=row.get("SecondaryColour", "&H0000FFFF"),
                    outline_colour=row.get("OutlineColour", "&H001A1A1A"),
                    back_colour=row.get("BackColour", "&H00000000"),
                    bold=_to_bool(row.get("Bold", "0")),
                    italic=_to_bool(row.get("Italic", "0")),
                    underline=_to_bool(row.get("Underline", "0")),
                    strikeout=_to_bool(row.get("StrikeOut", "0")),
                    scale_x=_to_float(row.get("ScaleX", "100"), 100.0),
                    scale_y=_to_float(row.get("ScaleY", "100"), 100.0),
                    spacing=_to_float(row.get("Spacing", "0"), 0.0),
                    angle=_to_float(row.get("Angle", "0"), 0.0),
                    border_style=_to_int(row.get("BorderStyle", "1"), 1),
                    outline=_to_float(row.get("Outline", "3"), 3.0),
                    shadow=_to_float(row.get("Shadow", "1"), 1.0),
                    alignment=_to_int(row.get("Alignment", "2"), 2),
                    margin_l=_to_int(row.get("MarginL", "0"), 0),
                    margin_r=_to_int(row.get("MarginR", "0"), 0),
                    margin_v=_to_int(row.get("MarginV", "20"), 20),
                    encoding=_to_int(row.get("Encoding", "1"), 1),
                    extra_fields=extras,
                )
                style_line_indices[name] = idx

    if not styles:
        raise ValueError("未在 template.ass 的 [V4+ Styles] 段中找到任何有效的 Style 定义")

    return AssTemplateDocument(
        lines=raw_lines,
        newline=newline,
        trailing_newline=trailing_newline,
        play_res_x=play_res_x,
        play_res_y=play_res_y,
        format_fields=format_fields or list(STANDARD_STYLE_FIELDS),
        styles=styles,
        style_line_indices=style_line_indices,
    )


def serialize_ass_template(doc: AssTemplateDocument) -> str:
    """Write modified styles back into original line positions, preserving comments and Events."""
    out_lines = list(doc.lines)
    for name, style in doc.styles.items():
        if name not in doc.dirty_styles:
            continue
        rendered = style.serialize(doc.format_fields)
        line_idx = doc.style_line_indices.get(name)
        if line_idx is not None and 0 <= line_idx < len(out_lines):
            out_lines[line_idx] = rendered
        else:
            out_lines.append(rendered)
    joined = doc.newline.join(out_lines)
    if doc.trailing_newline:
        joined += doc.newline
    return joined


ASS_STYLE_PRESETS: list[dict[str, Any]] = [
    {
        "id": "classic_warm",
        "name": "经典烤肉暖黄",
        "desc": "衬线暖米黄 + 深描边（默认）",
        "zh": {
            "fontname": "Noto Serif CJK SC",
            "fontsize": 90.0,
            "primary_rgba": (255, 242, 204, 255),
            "outline_rgba": (26, 26, 26, 255),
            "back_rgba": (0, 0, 0, 0),
            "bold": True,
            "border_style": 1,
            "outline": 4.0,
            "shadow": 1.0,
            "margin_v": 74,
        },
        "en": {
            "fontname": "Cascadia Code",
            "fontsize": 48.0,
            "primary_rgba": (212, 212, 216, 255),
            "outline_rgba": (26, 26, 26, 255),
            "back_rgba": (0, 0, 0, 0),
            "bold": False,
            "border_style": 1,
            "outline": 3.0,
            "shadow": 1.0,
            "margin_v": 20,
        },
    },
    {
        "id": "frosted_box",
        "name": "磨砂黑底护眼条",
        "desc": "BorderStyle=4 亮背景不糊字",
        "zh": {
            "fontname": "Microsoft YaHei UI",
            "fontsize": 80.0,
            "primary_rgba": (255, 255, 255, 255),
            "outline_rgba": (20, 20, 20, 255),
            "back_rgba": (24, 24, 28, 175),
            "bold": True,
            "border_style": 4,
            "outline": 2.0,
            "shadow": 0.5,
            "margin_v": 74,
        },
        "en": {
            "fontname": "Cascadia Code",
            "fontsize": 44.0,
            "primary_rgba": (228, 232, 238, 255),
            "outline_rgba": (20, 20, 20, 255),
            "back_rgba": (24, 24, 28, 175),
            "bold": False,
            "border_style": 4,
            "outline": 1.5,
            "shadow": 0.5,
            "margin_v": 22,
        },
    },
    {
        "id": "documentary",
        "name": "纪录片纯净白",
        "desc": "克制电影字号 + 细描边",
        "zh": {
            "fontname": "Noto Serif CJK SC",
            "fontsize": 78.0,
            "primary_rgba": (252, 252, 252, 255),
            "outline_rgba": (18, 18, 18, 255),
            "back_rgba": (0, 0, 0, 0),
            "bold": True,
            "border_style": 1,
            "outline": 2.5,
            "shadow": 1.5,
            "margin_v": 76,
        },
        "en": {
            "fontname": "Segoe UI",
            "fontsize": 42.0,
            "primary_rgba": (226, 226, 230, 255),
            "outline_rgba": (18, 18, 18, 255),
            "back_rgba": (0, 0, 0, 0),
            "bold": False,
            "border_style": 1,
            "outline": 2.0,
            "shadow": 1.0,
            "margin_v": 26,
        },
    },
    {
        "id": "bilibili_bold",
        "name": "B站高能粗黄字",
        "desc": "大字重强对比 · 手机端清晰",
        "zh": {
            "fontname": "Microsoft YaHei UI",
            "fontsize": 96.0,
            "primary_rgba": (255, 213, 79, 255),
            "outline_rgba": (16, 16, 16, 255),
            "back_rgba": (0, 0, 0, 0),
            "bold": True,
            "border_style": 1,
            "outline": 5.0,
            "shadow": 1.5,
            "margin_v": 76,
        },
        "en": {
            "fontname": "Cascadia Code",
            "fontsize": 48.0,
            "primary_rgba": (245, 245, 245, 255),
            "outline_rgba": (16, 16, 16, 255),
            "back_rgba": (0, 0, 0, 0),
            "bold": True,
            "border_style": 1,
            "outline": 3.5,
            "shadow": 1.0,
            "margin_v": 20,
        },
    },
    {
        "id": "minimal_clean",
        "name": "极简电影细描边",
        "desc": "现代无衬线 · 清爽通透",
        "zh": {
            "fontname": "Microsoft YaHei UI",
            "fontsize": 74.0,
            "primary_rgba": (245, 247, 250, 255),
            "outline_rgba": (24, 26, 30, 255),
            "back_rgba": (0, 0, 0, 0),
            "bold": False,
            "border_style": 1,
            "outline": 1.8,
            "shadow": 1.2,
            "margin_v": 74,
        },
        "en": {
            "fontname": "Segoe UI",
            "fontsize": 40.0,
            "primary_rgba": (210, 214, 222, 255),
            "outline_rgba": (24, 26, 30, 255),
            "back_rgba": (0, 0, 0, 0),
            "bold": False,
            "border_style": 1,
            "outline": 1.5,
            "shadow": 1.0,
            "margin_v": 26,
        },
    },
]


def apply_preset_to_document(doc: AssTemplateDocument, preset: dict[str, Any]) -> None:
    """Apply a bilingual preset to bi-zh/bi-en and sync matching single-language and box styles."""

    def _apply_one(style: AssStyle, spec: dict[str, Any], *, force_box: bool = False) -> None:
        style.fontname = str(spec["fontname"])
        style.fontsize = float(spec["fontsize"])
        style.primary_colour = rgba_to_ass_color(*spec["primary_rgba"])
        style.outline_colour = rgba_to_ass_color(*spec["outline_rgba"])
        back_rgba = spec["back_rgba"]
        style.back_colour = rgba_to_ass_color(*back_rgba)
        style.bold = bool(spec["bold"])
        style.outline = float(spec["outline"])
        style.shadow = float(spec["shadow"])
        style.margin_v = int(spec["margin_v"])
        if force_box:
            style.border_style = 4
            if back_rgba[3] == 0:
                style.back_colour = rgba_to_ass_color(24, 24, 28, 175)
        else:
            style.border_style = int(spec["border_style"])

    zh_spec = preset["zh"]
    en_spec = preset["en"]

    if "bi-zh" in doc.styles:
        _apply_one(doc.styles["bi-zh"], zh_spec)
        doc.mark_dirty("bi-zh")
    if "bi-en" in doc.styles:
        _apply_one(doc.styles["bi-en"], en_spec)
        doc.mark_dirty("bi-en")
    if "zh" in doc.styles:
        zh_single = dict(zh_spec, margin_v=en_spec["margin_v"])
        _apply_one(doc.styles["zh"], zh_single)
        doc.mark_dirty("zh")
    if "en" in doc.styles:
        _apply_one(doc.styles["en"], en_spec)
        doc.mark_dirty("en")
    if "bg-bi-zh" in doc.styles:
        _apply_one(doc.styles["bg-bi-zh"], zh_spec, force_box=True)
        doc.mark_dirty("bg-bi-zh")
    if "bg-bi-en" in doc.styles:
        _apply_one(doc.styles["bg-bi-en"], en_spec, force_box=True)
        doc.mark_dirty("bg-bi-en")
