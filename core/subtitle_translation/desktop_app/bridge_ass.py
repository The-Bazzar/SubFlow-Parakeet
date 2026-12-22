"""ASS subtitle style studio mixin for WorkbenchBridge."""

from __future__ import annotations

import json
from typing import Any

from PySide6.QtCore import Slot
from PySide6.QtGui import QColor

from ..gui import config_api
from .ass_style_parser import (
    ASS_STYLE_PRESETS,
    apply_preset_to_document,
    ass_color_to_rgba,
    parse_ass_template,
    rgba_to_ass_color,
    serialize_ass_template,
)


def _rgba_to_hex(r: int, g: int, b: int) -> str:
    return f"#{r:02x}{g:02x}{b:02x}"


class AssStyleStudioMixin:
    """Interactive template.ass style editor & preset management slots."""

    def _build_ass_state_dict(self) -> dict[str, Any]:
        if self._ass_doc is None:
            return {"loaded": False, "target": self._ass_edit_target, "targets": []}
        styles = self._ass_doc.styles
        targets = [{"key": "__bilingual__", "label": "双语主样式联动 (bi-zh + bi-en)"}]
        for name in styles:
            targets.append({"key": name, "label": f"单独样式：{name}"})
        zh_st = styles.get("bi-zh") or styles.get("zh") or next(iter(styles.values()))
        en_st = styles.get("bi-en") or styles.get("en") or zh_st
        cur = zh_st if self._ass_edit_target == "__bilingual__" else styles.get(self._ass_edit_target, zh_st)

        pr, pg, pb, _pa = ass_color_to_rgba(cur.primary_colour)
        epr, epg, epb, _epa = ass_color_to_rgba(en_st.primary_colour)
        or_, og, ob, _oa = ass_color_to_rgba(cur.outline_colour)
        br, bg, bb, ba = ass_color_to_rgba(cur.back_colour)

        gap = max(0, int(zh_st.margin_v - en_st.margin_v)) if self._ass_edit_target == "__bilingual__" else 0
        bottom_v = int(en_st.margin_v) if self._ass_edit_target == "__bilingual__" else int(cur.margin_v)

        return {
            "loaded": True,
            "target": self._ass_edit_target,
            "targets": targets,
            "bilingual": self._ass_edit_target == "__bilingual__",
            "fontname": cur.fontname,
            "zhSize": int(round(zh_st.fontsize if self._ass_edit_target == "__bilingual__" else cur.fontsize)),
            "enSize": int(round(en_st.fontsize)),
            "bold": bool(cur.bold),
            "italic": bool(cur.italic),
            "outline": round(float(cur.outline), 1),
            "shadow": round(float(cur.shadow), 1),
            "borderStyle": int(cur.border_style),
            "alignment": int(cur.alignment),
            "marginV": bottom_v,
            "lineGap": gap,
            "primaryHex": _rgba_to_hex(pr, pg, pb),
            "enPrimaryHex": _rgba_to_hex(epr, epg, epb),
            "outlineHex": _rgba_to_hex(or_, og, ob),
            "backHex": _rgba_to_hex(br, bg, bb),
            "backAlpha": int(ba),
            "dirty": bool(self._ass_doc.dirty_styles),
        }

    @Slot()
    def loadAssTemplate(self) -> None:  # noqa: N802
        try:
            data = config_api.read_config_file(self.controller.project_dir, self.controller.workspace_dir, "template_ass")
            self._ass_doc = parse_ass_template(str(data.get("content") or ""))
            self._ass_revision += 1
            self.assStateChanged.emit()
        except (OSError, ValueError, KeyError) as exc:
            self.toastEmitted.emit(f"解析 template.ass 失败：{exc}", "danger")

    @Slot(str)
    def setAssEditTarget(self, target: str) -> None:  # noqa: N802
        self._ass_edit_target = target or "__bilingual__"
        self._ass_revision += 1
        self.assStateChanged.emit()

    @Slot(str)
    def applyAssPreset(self, preset_id: str) -> None:  # noqa: N802
        if self._ass_doc is None:
            self.loadAssTemplate()
        if self._ass_doc is None:
            return
        preset = next((p for p in ASS_STYLE_PRESETS if p["id"] == preset_id), None)
        if not preset:
            return
        apply_preset_to_document(self._ass_doc, preset)
        self._ass_revision += 1
        self.assStateChanged.emit()
        self.toastEmitted.emit(f"已应用预设「{preset['name']}」（点击保存写入 template.ass）", "info")

    @Slot(str)
    def updateAssProps(self, changes_json: str) -> None:  # noqa: N802
        if self._ass_doc is None:
            return
        try:
            chg = json.loads(changes_json or "{}")
        except ValueError:
            return
        styles = self._ass_doc.styles
        if self._ass_edit_target == "__bilingual__":
            zh_targets = [styles[k] for k in ("bi-zh", "zh") if k in styles]
            en_targets = [styles[k] for k in ("bi-en", "en") if k in styles]
            all_targets = zh_targets + en_targets
        else:
            st = styles.get(self._ass_edit_target)
            all_targets = [st] if st else []
            zh_targets = all_targets
            en_targets = []

        if not all_targets:
            return

        for st in all_targets:
            self._ass_doc.mark_dirty(st.name)
            if "fontname" in chg:
                st.fontname = str(chg["fontname"])
            if "bold" in chg:
                st.bold = bool(chg["bold"])
            if "italic" in chg:
                st.italic = bool(chg["italic"])
            if "outline" in chg:
                st.outline = float(chg["outline"])
            if "shadow" in chg:
                st.shadow = float(chg["shadow"])
            if "borderStyle" in chg:
                st.border_style = int(chg["borderStyle"])
            if "alignment" in chg:
                st.alignment = int(chg["alignment"])
            if "outlineHex" in chg:
                c = QColor(str(chg["outlineHex"]))
                st.outline_colour = rgba_to_ass_color(c.red(), c.green(), c.blue(), 255)
            if "backHex" in chg or "backAlpha" in chg:
                br, bg, bb, ba = ass_color_to_rgba(st.back_colour)
                if "backHex" in chg:
                    c = QColor(str(chg["backHex"]))
                    br, bg, bb = c.red(), c.green(), c.blue()
                if "backAlpha" in chg:
                    ba = max(0, min(255, int(chg["backAlpha"])))
                st.back_colour = rgba_to_ass_color(br, bg, bb, ba)

        for st in zh_targets:
            if "zhSize" in chg:
                st.fontsize = float(chg["zhSize"])
            if "primaryHex" in chg:
                c = QColor(str(chg["primaryHex"]))
                st.primary_colour = rgba_to_ass_color(c.red(), c.green(), c.blue(), 255)

        for st in en_targets:
            if "enSize" in chg:
                st.fontsize = float(chg["enSize"])
            if "enPrimaryHex" in chg:
                c = QColor(str(chg["enPrimaryHex"]))
                st.primary_colour = rgba_to_ass_color(c.red(), c.green(), c.blue(), 255)

        if "marginV" in chg or "lineGap" in chg:
            if self._ass_edit_target == "__bilingual__":
                base_v = int(chg.get("marginV", styles.get("bi-en", all_targets[0]).margin_v))
                gap = int(chg.get("lineGap", max(0, styles.get("bi-zh", all_targets[0]).margin_v - base_v)))
                for st in en_targets:
                    st.margin_v = base_v
                for st in zh_targets:
                    st.margin_v = base_v + gap
            else:
                for st in all_targets:
                    st.margin_v = int(chg.get("marginV", st.margin_v))

        self._ass_revision += 1
        self.assStateChanged.emit()

    @Slot(result=bool)
    def saveAssTemplate(self) -> bool:  # noqa: N802
        if self._ass_doc is None:
            return False
        try:
            text = serialize_ass_template(self._ass_doc)
            config_api.write_config_file(self.controller.project_dir, self.controller.workspace_dir, "template_ass", text)
            self._ass_doc.dirty_styles.clear()
            self._ass_revision += 1
            self.assStateChanged.emit()
            self.toastEmitted.emit("已原子保存 template.ass 字幕样式", "ok")
            return True
        except (OSError, ValueError, KeyError) as exc:
            self.toastEmitted.emit(f"保存 template.ass 失败：{exc}", "danger")
            return False

    @Slot()
    def resetAssTemplate(self) -> None:  # noqa: N802
        try:
            res = config_api.reset_config_file(self.controller.project_dir, self.controller.workspace_dir, "template_ass")
            self._ass_doc = parse_ass_template(str(res.get("content") or ""))
            self._ass_revision += 1
            self.assStateChanged.emit()
            self.toastEmitted.emit("已恢复内置默认 template.ass", "info")
        except (OSError, ValueError, KeyError) as exc:
            self.toastEmitted.emit(f"重置失败：{exc}", "danger")
