"""GPU-composited QQuickPaintedItem for live 16:9 libass-style template.ass subtitle preview."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Property, QRectF, QSize, QTimer, Qt, Signal, Slot
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontInfo,
    QFontMetricsF,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)
from PySide6.QtQuick import QQuickPaintedItem

from .ass_style_parser import AssStyle, AssTemplateDocument, ass_color_to_rgba

_PREVIEW_FONT_CACHE: dict[str, str] = {}
_SERIF_FALLBACKS = ("WenYuan Serif SC C", "Noto Serif SC", "Noto Serif CJK SC", "Source Han Serif SC", "SimSun", "MiSans", "Microsoft YaHei UI")
_SANS_FALLBACKS = ("MiSans", "Alibaba PuHuiTi 2.0", "Noto Sans SC", "WenYuan Sans SC C", "Microsoft YaHei UI", "SimHei")
_GENERIC_LATIN_FALLBACKS = {"tahoma", "ms shell dlg 2", "ms shell dlg", "segoe ui", "arial", "helvetica"}


def _resolve_preview_font(fontname: str) -> str:
    """Resolve requested ASS font to an installed CJK-capable family to avoid 1.9s Windows missing-font fallback scans."""
    key = (fontname or "").strip()
    if key in _PREVIEW_FONT_CACHE:
        return _PREVIEW_FONT_CACHE[key]
    if key:
        resolved = QFontInfo(QFont(key)).family()
        if resolved and (resolved.lower() == key.lower() or resolved.lower() not in _GENERIC_LATIN_FALLBACKS):
            _PREVIEW_FONT_CACHE[key] = resolved
            return resolved
    low = key.lower()
    is_serif = any(tok in low for tok in ("serif", "song", "ming", "kai", "宋体", "明体", "楷"))
    chain = _SERIF_FALLBACKS if is_serif else _SANS_FALLBACKS
    for cand in chain:
        resolved = QFontInfo(QFont(cand)).family()
        if resolved and resolved.lower() == cand.lower():
            _PREVIEW_FONT_CACHE[key] = resolved
            return resolved
    fallback = "Microsoft YaHei UI"
    _PREVIEW_FONT_CACHE[key] = fallback
    return fallback


class AssPreviewCanvas(QQuickPaintedItem):
    """QML-hosted 16:9 ASS subtitle stage painted cleanly to GPU texture on change (0ms during scroll)."""

    sceneModeChanged = Signal()
    editTargetChanged = Signal()
    zhSampleChanged = Signal()
    enSampleChanged = Signal()
    revisionChanged = Signal()
    zoomScaleChanged = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setAntialiasing(True)
        self.setOpaquePainting(False)
        self._doc: AssTemplateDocument | None = None
        self._scene_mode = "dark"
        self._edit_target = "__bilingual__"
        self._zh_sample = "当年这颗 4 通道声音芯片，把 8-bit 硬件压榨到了极限"
        self._en_sample = "This four-channel sound chip pushed 8-bit hardware to its limit."
        self._revision = 0
        self._zoom_scale = 1.0
        self._resync_queued = False
        self._bridge: Any = None

    @Property(str, notify=sceneModeChanged)
    def sceneMode(self) -> str:  # noqa: N802
        return self._scene_mode

    @sceneMode.setter
    def sceneMode(self, val: str) -> None:
        if val != self._scene_mode:
            self._scene_mode = val
            self.sceneModeChanged.emit()
            self.update()

    @Property(str, notify=editTargetChanged)
    def editTarget(self) -> str:  # noqa: N802
        return self._edit_target

    @editTarget.setter
    def editTarget(self, val: str) -> None:
        if val != self._edit_target:
            self._edit_target = val
            self.editTargetChanged.emit()
            self.update()

    @Property(str, notify=zhSampleChanged)
    def zhSample(self) -> str:  # noqa: N802
        return self._zh_sample

    @zhSample.setter
    def zhSample(self, val: str) -> None:
        clean = val or "双语字幕中文预览示例"
        if clean != self._zh_sample:
            self._zh_sample = clean
            self.zhSampleChanged.emit()
            self.update()

    @Property(str, notify=enSampleChanged)
    def enSample(self) -> str:  # noqa: N802
        return self._en_sample

    @enSample.setter
    def enSample(self, val: str) -> None:
        clean = val or "Bilingual subtitle English preview sample."
        if clean != self._en_sample:
            self._en_sample = clean
            self.enSampleChanged.emit()
            self.update()

    @Property(int, notify=revisionChanged)
    def revision(self) -> int:
        return self._revision

    @revision.setter
    def revision(self, val: int) -> None:
        if val != self._revision:
            self._revision = val
            if self._bridge is not None and hasattr(self._bridge, "current_ass_document"):
                self._doc = self._bridge.current_ass_document()
            self.revisionChanged.emit()
            self.update()

    @Property(float, notify=zoomScaleChanged)
    def zoomScale(self) -> float:  # noqa: N802
        return self._zoom_scale

    @zoomScale.setter
    def zoomScale(self, val: float) -> None:
        clean = max(0.75, min(2.0, float(val or 1.0)))
        if abs(clean - self._zoom_scale) > 1e-4:
            self._zoom_scale = clean
            self.zoomScaleChanged.emit()
            self._sync_texture_size()
            self.update()

    def _target_texture_size(self) -> QSize | None:
        w, h = float(self.width()), float(self.height())
        if w <= 4.0 or h <= 4.0:
            return None
        win = self.window()
        dpr = float(win.devicePixelRatio()) if win is not None else 1.0
        eff = max(1.0, dpr * max(0.75, self._zoom_scale))
        tw = max(4, min(4096, int(round(w * eff))))
        th = max(4, min(4096, int(round(h * eff))))
        return QSize(tw, th)

    def _sync_texture_size(self) -> bool:
        target = self._target_texture_size()
        if target is None:
            return False
        if self.textureSize() != target:
            self.setTextureSize(target)
            return True
        return False

    def _deferred_resync(self) -> None:
        self._resync_queued = False
        if self._sync_texture_size():
            self.update()

    def geometryChange(self, newGeometry: QRectF, oldGeometry: QRectF) -> None:  # noqa: N802
        super().geometryChange(newGeometry, oldGeometry)
        self._sync_texture_size()

    def itemChange(self, change, value) -> None:  # noqa: N802
        super().itemChange(change, value)
        if change == QQuickPaintedItem.ItemChange.ItemSceneChange:
            self._sync_texture_size()

    @Slot("QVariant")
    def bindBridge(self, bridge: Any) -> None:  # noqa: N802
        self._bridge = bridge
        if bridge is not None and hasattr(bridge, "current_ass_document"):
            self._doc = bridge.current_ass_document()
            self._sync_texture_size()
            self.update()

    def _draw_background(self, painter: QPainter, rect: QRectF) -> None:
        if self._scene_mode == "bright":
            grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
            grad.setColorAt(0.0, QColor("#eef3f8"))
            grad.setColorAt(0.55, QColor("#d7e1ec"))
            grad.setColorAt(1.0, QColor("#b7c7d8"))
            painter.fillRect(rect, grad)
        elif self._scene_mode == "vivid":
            grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
            grad.setColorAt(0.0, QColor("#a61c2b"))
            grad.setColorAt(0.48, QColor("#d97706"))
            grad.setColorAt(1.0, QColor("#0284c7"))
            painter.fillRect(rect, grad)
        else:
            grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
            grad.setColorAt(0.0, QColor("#1f2633"))
            grad.setColorAt(0.58, QColor("#11151d"))
            grad.setColorAt(1.0, QColor("#1d1613"))
            painter.fillRect(rect, grad)
            glow = QRadialGradient(rect.left() + rect.width() * 0.72, rect.top() + rect.height() * 0.25, rect.width() * 0.45)
            glow.setColorAt(0.0, QColor(255, 184, 108, 48))
            glow.setColorAt(1.0, QColor(255, 184, 108, 0))
            painter.fillRect(rect, glow)

        inset_x = rect.width() * 0.045
        inset_y = rect.height() * 0.055
        safe_rect = rect.adjusted(inset_x, inset_y, -inset_x, -inset_y)
        guide_color = QColor(0, 0, 0, 48) if self._scene_mode == "bright" else QColor(255, 255, 255, 36)
        painter.setPen(QPen(guide_color, 1.0, Qt.PenStyle.DashLine))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(safe_rect, 4, 4)

    def _draw_ass_line(self, painter: QPainter, stage: QRectF, style: AssStyle, text: str, scale: float) -> None:
        if not text.strip():
            return
        px_size = max(10.0, style.fontsize * scale * 0.72)
        font = QFont(_resolve_preview_font(style.fontname))
        font.setPixelSize(int(round(px_size)))
        font.setBold(style.bold)
        font.setItalic(style.italic)
        font.setUnderline(style.underline)
        font.setStrikeOut(style.strikeout)
        if abs(style.spacing) > 0.01:
            font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, style.spacing * scale)

        fm = QFontMetricsF(font)
        text_w = fm.horizontalAdvance(text)
        text_h = fm.height()
        ascent = fm.ascent()

        margin_v = style.margin_v * scale
        margin_l = style.margin_l * scale
        margin_r = style.margin_r * scale

        align = style.alignment
        if align in (1, 4, 7):
            x = stage.left() + max(12.0, margin_l)
        elif align in (3, 6, 9):
            x = stage.right() - text_w - max(12.0, margin_r)
        else:
            x = stage.center().x() - text_w / 2.0

        if align in (7, 8, 9):
            y_top = stage.top() + max(10.0, margin_v)
        elif align in (4, 5, 6):
            y_top = stage.center().y() - text_h / 2.0
        else:
            y_top = stage.bottom() - margin_v - text_h

        baseline_y = y_top + ascent
        pr, pg, pb, pa = ass_color_to_rgba(style.primary_colour)
        or_, og, ob, oa = ass_color_to_rgba(style.outline_colour)
        br, bg, bb, ba = ass_color_to_rgba(style.back_colour)

        if style.border_style in (3, 4) and ba > 0:
            pad_x = max(6.0, style.outline * scale * 2.2)
            pad_y = max(3.0, style.outline * scale * 1.1)
            box_rect = QRectF(x - pad_x, y_top - pad_y, text_w + pad_x * 2, text_h + pad_y * 2)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(br, bg, bb, ba))
            painter.drawRoundedRect(box_rect, 4.0, 4.0)

        path = QPainterPath()
        path.addText(x, baseline_y, font, text)

        if style.shadow > 0.05:
            sh = max(1.0, style.shadow * scale * 1.35)
            shadow_path = QPainterPath(path)
            shadow_path.translate(sh, sh)
            painter.fillPath(shadow_path, QColor(0, 0, 0, 150))

        if style.outline > 0.05 and oa > 0:
            stroke_w = max(1.0, style.outline * scale * 1.6)
            pen = QPen(QColor(or_, og, ob, oa), stroke_w, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(path)

        painter.fillPath(path, QBrush(QColor(pr, pg, pb, pa)))

    def paint(self, painter: QPainter) -> None:
        w, h = float(self.width()), float(self.height())
        if w <= 4 or h <= 4:
            return
        target = self._target_texture_size()
        if target is not None and self.textureSize() != target and not self._resync_queued:
            self._resync_queued = True
            QTimer.singleShot(0, self._deferred_resync)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        outer = QRectF(1, 1, w - 2, h - 2)
        target_ratio = 16.0 / 9.0
        if outer.width() / max(1.0, outer.height()) > target_ratio:
            stage_h = outer.height()
            stage_w = stage_h * target_ratio
        else:
            stage_w = outer.width()
            stage_h = stage_w / target_ratio
        stage = QRectF(
            outer.center().x() - stage_w / 2.0,
            outer.center().y() - stage_h / 2.0,
            stage_w,
            stage_h,
        )

        clip = QPainterPath()
        clip.addRoundedRect(stage, 12, 12)
        painter.setClipPath(clip)
        self._draw_background(painter, stage)

        doc = self._doc
        if doc is None and self._bridge is not None and hasattr(self._bridge, "current_ass_document"):
            doc = self._bridge.current_ass_document()
            self._doc = doc

        if doc is not None:
            scale = stage.height() / max(240.0, float(doc.play_res_y))
            styles = doc.styles
            if self._edit_target == "__bilingual__":
                zh_style = styles.get("bi-zh") or styles.get("zh")
                en_style = styles.get("bi-en") or styles.get("en")
                if en_style is not None:
                    self._draw_ass_line(painter, stage, en_style, self._en_sample, scale)
                if zh_style is not None:
                    self._draw_ass_line(painter, stage, zh_style, self._zh_sample, scale)
            elif self._edit_target in styles:
                st = styles[self._edit_target]
                sample = (
                    self._en_sample
                    if "en" in self._edit_target.lower()
                    else ("译者注：原机型号 DMG-01" if self._edit_target.lower() == "anno" else self._zh_sample)
                )
                self._draw_ass_line(painter, stage, st, sample, scale)

            anno = styles.get("anno")
            if anno is not None and self._edit_target == "__bilingual__":
                self._draw_ass_line(painter, stage, anno, "译者注 · anno 样式", scale)

            badge_font = QFont("Cascadia Mono", 8)
            painter.setFont(badge_font)
            badge_txt = f"{doc.play_res_x}×{doc.play_res_y} · ASS Preview"
            bw = painter.fontMetrics().horizontalAdvance(badge_txt) + 14
            badge_rect = QRectF(stage.left() + 12, stage.top() + 10, bw, 20)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(0, 0, 0, 122))
            painter.drawRoundedRect(badge_rect, 6, 6)
            painter.setPen(QColor("#e5e7eb"))
            painter.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, badge_txt)

        painter.setClipping(False)
        painter.setPen(QPen(QColor(128, 128, 128, 90), 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(stage, 12, 12)
