"""High-throughput QAbstractListModels for Qt Quick (Direct3D 11) 165Hz virtualized ListViews."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import Property, QAbstractListModel, QByteArray, QModelIndex, Qt, Signal, Slot
from PySide6.QtGui import QUndoCommand, QUndoStack

from ..gui.progress_tracker import stage_label
from .widgets import format_seconds


STATUS_META: dict[str, tuple[str, str]] = {
    "running": ("运行中", "primary"),
    "queued": ("排队中", "neutral"),
    "stopping": ("停止中", "warn"),
    "succeeded": ("已完成", "ok"),
    "failed": ("失败", "danger"),
    "cancelled": ("已取消", "neutral"),
    "interrupted": ("已中断", "warn"),
}


class QmlJobListModel(QAbstractListModel):
    """Virtualized task queue model for DeckPage QML ListView."""

    countChanged = Signal()

    JobIdRole = Qt.ItemDataRole.UserRole + 1
    StatusRole = Qt.ItemDataRole.UserRole + 2
    StatusLabelRole = Qt.ItemDataRole.UserRole + 3
    ToneRole = Qt.ItemDataRole.UserRole + 4
    CommandRole = Qt.ItemDataRole.UserRole + 5
    StageRole = Qt.ItemDataRole.UserRole + 6
    SummaryRole = Qt.ItemDataRole.UserRole + 7
    CreatedAtRole = Qt.ItemDataRole.UserRole + 8
    ErrorRole = Qt.ItemDataRole.UserRole + 9
    StageLabelRole = Qt.ItemDataRole.UserRole + 10
    OverallPercentRole = Qt.ItemDataRole.UserRole + 11

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._jobs: list[dict[str, Any]] = []

    def roleNames(self) -> dict[int, QByteArray]:  # noqa: N802
        return {
            self.JobIdRole: QByteArray(b"jobId"),
            self.StatusRole: QByteArray(b"status"),
            self.StatusLabelRole: QByteArray(b"statusLabel"),
            self.ToneRole: QByteArray(b"tone"),
            self.CommandRole: QByteArray(b"command"),
            self.StageRole: QByteArray(b"stage"),
            self.SummaryRole: QByteArray(b"summary"),
            self.CreatedAtRole: QByteArray(b"createdAt"),
            self.ErrorRole: QByteArray(b"errorText"),
            self.StageLabelRole: QByteArray(b"stageLabel"),
            self.OverallPercentRole: QByteArray(b"overallPercent"),
        }

    @Property(int, notify=countChanged)
    def count(self) -> int:
        return len(self._jobs)

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self._jobs)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid() or not (0 <= index.row() < len(self._jobs)):
            return None
        job = self._jobs[index.row()]
        st = str(job.get("status") or "queued")
        st_lbl, tone = STATUS_META.get(st, (st, "neutral"))
        if role == self.JobIdRole:
            return str(job.get("id") or "")
        if role == self.StatusRole:
            return st
        if role == self.StatusLabelRole:
            return st_lbl
        if role == self.ToneRole:
            return tone
        if role == self.CommandRole:
            return str(job.get("command") or "")
        if role == self.StageRole:
            return str(job.get("stage") or "")
        if role == self.SummaryRole:
            return str(job.get("summary") or job.get("id") or "")
        if role == self.CreatedAtRole:
            return str(job.get("created_at") or "").replace("T", " ")[:16]
        if role == self.ErrorRole:
            return str(job.get("error") or "")
        if role == self.StageLabelRole:
            prog = job.get("progress") if isinstance(job.get("progress"), dict) else None
            if st == "running" and prog:
                cur_lbl = str(prog.get("current_label") or stage_label(str(job.get("stage") or "")))
                cur_pct = int(prog.get("current_percent") or 0)
                return f"{cur_lbl} {cur_pct}%" if cur_pct > 0 else cur_lbl
            return stage_label(str(job.get("stage") or st))
        if role == self.OverallPercentRole:
            if st == "succeeded":
                return 100
            prog = job.get("progress") if isinstance(job.get("progress"), dict) else None
            return int(prog.get("overall_percent") or 0) if prog else 0
        return None

    def set_jobs(self, jobs: list[dict[str, Any]]) -> None:
        self.beginResetModel()
        self._jobs = [dict(j) for j in jobs]
        self.endResetModel()
        self.countChanged.emit()

    def upsert_job(self, job: dict[str, Any]) -> None:
        jid = str(job.get("id") or "")
        for idx, existing in enumerate(self._jobs):
            if str(existing.get("id") or "") == jid:
                self._jobs[idx] = dict(job)
                mi = self.index(idx)
                self.dataChanged.emit(mi, mi)
                return
        self.beginInsertRows(QModelIndex(), 0, 0)
        self._jobs.insert(0, dict(job))
        self.endInsertRows()
        self.countChanged.emit()

    def job_at(self, row: int) -> dict[str, Any] | None:
        return self._jobs[row] if 0 <= row < len(self._jobs) else None


class QmlProjectListModel(QAbstractListModel):
    """Virtualized workspace projects model with built-in instant keyword filtering."""

    countChanged = Signal()

    NameRole = Qt.ItemDataRole.UserRole + 1
    PathRole = Qt.ItemDataRole.UserRole + 2
    DateRole = Qt.ItemDataRole.UserRole + 3
    HasAssRole = Qt.ItemDataRole.UserRole + 4
    HasSubRole = Qt.ItemDataRole.UserRole + 5
    HasVideoRole = Qt.ItemDataRole.UserRole + 6
    HasGlossaryRole = Qt.ItemDataRole.UserRole + 7

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._all: list[dict[str, Any]] = []
        self._filtered: list[dict[str, Any]] = []
        self._query = ""

    def roleNames(self) -> dict[int, QByteArray]:  # noqa: N802
        return {
            self.NameRole: QByteArray(b"name"),
            self.PathRole: QByteArray(b"projectPath"),
            self.DateRole: QByteArray(b"dateLabel"),
            self.HasAssRole: QByteArray(b"hasAss"),
            self.HasSubRole: QByteArray(b"hasSub"),
            self.HasVideoRole: QByteArray(b"hasVideo"),
            self.HasGlossaryRole: QByteArray(b"hasGlossary"),
        }

    @Property(int, notify=countChanged)
    def count(self) -> int:
        return len(self._filtered)

    @Property(int, notify=countChanged)
    def totalCount(self) -> int:  # noqa: N802
        return len(self._all)

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self._filtered)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid() or not (0 <= index.row() < len(self._filtered)):
            return None
        p = self._filtered[index.row()]
        badges = p.get("badges") or {}
        if role == self.NameRole:
            return str(p.get("name") or "")
        if role == self.PathRole:
            return str(p.get("path") or "")
        if role == self.DateRole:
            mod = str(p.get("modified_at") or "")
            return mod[5:10] if len(mod) >= 10 else ""
        if role == self.HasAssRole:
            return bool(badges.get("has_ass"))
        if role == self.HasSubRole:
            return bool(badges.get("has_beautified"))
        if role == self.HasVideoRole:
            return bool(badges.get("has_video"))
        if role == self.HasGlossaryRole:
            return bool(badges.get("has_glossary"))
        return None

    def set_projects(self, projects: list[dict[str, Any]]) -> None:
        self._all = list(projects)
        self._rebuild_filter()

    @Slot(str)
    def setFilter(self, query: str) -> None:  # noqa: N802
        clean = (query or "").strip().lower()
        if clean == self._query:
            return
        self._query = clean
        self._rebuild_filter()

    def _rebuild_filter(self) -> None:
        self.beginResetModel()
        if not self._query:
            self._filtered = list(self._all)
        else:
            q = self._query
            self._filtered = [p for p in self._all if q in str(p.get("name") or "").lower()]
        self.endResetModel()
        self.countChanged.emit()

    def find_project(self, path: str) -> dict[str, Any] | None:
        for p in self._all:
            if str(p.get("path") or "") == path:
                return p
        return None


@dataclass
class _SubCue:
    idx: int
    seg_id: int
    event_id: str
    is_event: bool
    start: float
    end: float
    en: str
    original_zh: str
    coarse: bool
    fallback: bool
    time_label: str


class _QmlEditCueCmd(QUndoCommand):
    def __init__(self, model: QmlSubtitleListModel, src_row: int, old_zh: str, new_zh: str) -> None:
        super().__init__(f"Edit #{src_row + 1}")
        self._model = model
        self._src_row = src_row
        self._old_zh = old_zh
        self._new_zh = new_zh

    def redo(self) -> None:
        self._model._apply_single_edit(self._src_row, self._new_zh)

    def undo(self) -> None:
        self._model._apply_single_edit(self._src_row, self._old_zh)


class _QmlBatchReplaceCmd(QUndoCommand):
    def __init__(self, model: QmlSubtitleListModel, changes: list[tuple[int, str, str]]) -> None:
        super().__init__(f"Replace {len(changes)} cues")
        self._model = model
        self._changes = changes

    def redo(self) -> None:
        self._model._apply_batch_edits([(r, new_t) for r, _old, new_t in self._changes])

    def undo(self) -> None:
        self._model._apply_batch_edits([(r, old_t) for r, old_t, _new in self._changes])


class QmlSubtitleListModel(QAbstractListModel):
    """Virtualized bilingual subtitle list model with QUndoStack, dirty tracking & sub-5ms 2000-row filtering."""

    statsChanged = Signal()
    undoStateChanged = Signal()
    emptyEditRejected = Signal()

    CueNumRole = Qt.ItemDataRole.UserRole + 1
    EventIdRole = Qt.ItemDataRole.UserRole + 2
    StartRole = Qt.ItemDataRole.UserRole + 3
    TimeLabelRole = Qt.ItemDataRole.UserRole + 4
    SourceTextRole = Qt.ItemDataRole.UserRole + 5
    TargetTextRole = Qt.ItemDataRole.UserRole + 6
    IsDirtyRole = Qt.ItemDataRole.UserRole + 7
    TagLabelRole = Qt.ItemDataRole.UserRole + 8
    TagToneRole = Qt.ItemDataRole.UserRole + 9
    SrcRowRole = Qt.ItemDataRole.UserRole + 10
    CanEditCueRole = Qt.ItemDataRole.UserRole + 11

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._cues: list[_SubCue] = []
        self._dirty: dict[tuple[int, str], str] = {}
        self._visible_rows: list[int] = []
        self._filter_mode = "all"
        self._search_text = ""
        self._editable = False
        self.undo_stack = QUndoStack(self)
        self.undo_stack.canUndoChanged.connect(self.undoStateChanged)
        self.undo_stack.canRedoChanged.connect(self.undoStateChanged)

    def roleNames(self) -> dict[int, QByteArray]:  # noqa: N802
        return {
            self.CueNumRole: QByteArray(b"cueNum"),
            self.EventIdRole: QByteArray(b"eventId"),
            self.StartRole: QByteArray(b"startSec"),
            self.TimeLabelRole: QByteArray(b"timeLabel"),
            self.SourceTextRole: QByteArray(b"sourceText"),
            self.TargetTextRole: QByteArray(b"targetText"),
            self.IsDirtyRole: QByteArray(b"isDirty"),
            self.TagLabelRole: QByteArray(b"tagLabel"),
            self.TagToneRole: QByteArray(b"tagTone"),
            self.SrcRowRole: QByteArray(b"srcRow"),
            self.CanEditCueRole: QByteArray(b"canEditCue"),
        }

    @Property(int, notify=statsChanged)
    def count(self) -> int:
        return len(self._visible_rows)

    @Property(int, notify=statsChanged)
    def totalCount(self) -> int:  # noqa: N802
        return len(self._cues)

    @Property(int, notify=statsChanged)
    def dirtyCount(self) -> int:  # noqa: N802
        return len(self._dirty)

    @Property(int, notify=statsChanged)
    def coarseCount(self) -> int:  # noqa: N802
        return sum(1 for c in self._cues if c.coarse)

    @Property(bool, notify=statsChanged)
    def editable(self) -> bool:
        return self._editable

    @Property(bool, notify=undoStateChanged)
    def canUndo(self) -> bool:  # noqa: N802
        return self.undo_stack.canUndo()

    @Property(bool, notify=undoStateChanged)
    def canRedo(self) -> bool:  # noqa: N802
        return self.undo_stack.canRedo()

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self._visible_rows)

    def _cue_key(self, cue: _SubCue) -> tuple[int, str]:
        return (cue.seg_id, cue.event_id)

    def _current_zh(self, cue: _SubCue) -> str:
        return self._dirty.get(self._cue_key(cue), cue.original_zh)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid() or not (0 <= index.row() < len(self._visible_rows)):
            return None
        src_row = self._visible_rows[index.row()]
        cue = self._cues[src_row]
        is_dirty = self._cue_key(cue) in self._dirty
        if role == self.CueNumRole:
            return cue.idx
        if role == self.EventIdRole:
            return cue.event_id
        if role == self.StartRole:
            return cue.start
        if role == self.TimeLabelRole:
            return cue.time_label
        if role == self.SourceTextRole:
            return cue.en
        if role == self.TargetTextRole:
            return self._current_zh(cue)
        if role == self.IsDirtyRole:
            return is_dirty
        if role == self.SrcRowRole:
            return src_row
        if role == self.CanEditCueRole:
            return bool(self._editable and cue.is_event)
        if role == self.TagLabelRole or role == self.TagToneRole:
            tags: list[tuple[str, str]] = []
            if is_dirty:
                tags.append(("已改", "primary"))
            if cue.coarse:
                tags.append(("粗轴", "warn"))
            if cue.fallback:
                tags.append(("兜底", "warn"))
            if not tags:
                tags.append(("精确", "neutral"))
            if role == self.TagLabelRole:
                return "·".join(t for t, _ in tags[:2])
            return "warn" if any(k == "warn" for _, k in tags) else tags[0][1]
        return None

    def load_document(self, doc: dict[str, Any] | None) -> None:
        self._dirty.clear()
        self.undo_stack.clear()
        cues: list[_SubCue] = []
        self._editable = bool(doc and doc.get("editable"))
        if doc:
            seq = 0
            for seg in doc.get("segments") or []:
                seg_id = int(seg.get("id") or 0)
                split_status = str(seg.get("split_status") or "")
                fallback = split_status in {"whole_fallback", "fallback_unsplit"}
                events = seg.get("split_events") or []
                if events:
                    for ev in events:
                        seq += 1
                        st = float(ev.get("start") or 0.0)
                        ed = float(ev.get("end") or st)
                        cues.append(
                            _SubCue(
                                idx=seq,
                                seg_id=seg_id,
                                event_id=str(ev.get("id") or f"row-{seq}"),
                                is_event=True,
                                start=st,
                                end=ed,
                                en=str(ev.get("en") or ""),
                                original_zh=str(ev.get("zh") or ""),
                                coarse=bool(ev.get("coarse")),
                                fallback=fallback,
                                time_label=f"{format_seconds(st)} → {format_seconds(ed)}",
                            )
                        )
                else:
                    seq += 1
                    st = float(seg.get("start") or 0.0)
                    ed = float(seg.get("end") or st)
                    cues.append(
                        _SubCue(
                            idx=seq,
                            seg_id=seg_id,
                            event_id="",
                            is_event=False,
                            start=st,
                            end=ed,
                            en=str(seg.get("text") or ""),
                            original_zh=str(seg.get("translation") or ""),
                            coarse=str(seg.get("timing_quality") or "") == "coarse",
                            fallback=fallback,
                            time_label=f"{format_seconds(st)} → {format_seconds(ed)}",
                        )
                    )
        self._cues = cues
        self._rebuild_visible()
        self.undoStateChanged.emit()

    @Slot(str, str)
    def setFilter(self, mode: str, search: str) -> None:  # noqa: N802
        m = mode or "all"
        q = (search or "").strip().lower()
        if m == self._filter_mode and q == self._search_text:
            return
        self._filter_mode = m
        self._search_text = q
        self._rebuild_visible()

    def _matches(self, cue: _SubCue) -> bool:
        if self._filter_mode == "dirty" and self._cue_key(cue) not in self._dirty:
            return False
        if self._filter_mode == "coarse" and not cue.coarse:
            return False
        if self._filter_mode == "fallback" and not cue.fallback:
            return False
        if self._search_text:
            q = self._search_text
            if q not in cue.en.lower() and q not in self._current_zh(cue).lower():
                return False
        return True

    def _rebuild_visible(self) -> None:
        self.beginResetModel()
        self._visible_rows = [i for i, cue in enumerate(self._cues) if self._matches(cue)]
        self.endResetModel()
        self.statsChanged.emit()

    @Slot(int, str, result=bool)
    def editCue(self, src_row: int, new_zh: str) -> bool:  # noqa: N802
        if not self._editable or not (0 <= src_row < len(self._cues)):
            return False
        cue = self._cues[src_row]
        if not cue.is_event:
            return False
        cleaned = str(new_zh or "").strip()
        if not cleaned:
            self.emptyEditRejected.emit()
            return False
        old_zh = self._current_zh(cue)
        if cleaned == old_zh:
            return True
        self.undo_stack.push(_QmlEditCueCmd(self, src_row, old_zh, cleaned))
        return True

    def _apply_single_edit(self, src_row: int, new_zh: str) -> None:
        cue = self._cues[src_row]
        key = self._cue_key(cue)
        if new_zh == cue.original_zh:
            self._dirty.pop(key, None)
        else:
            self._dirty[key] = new_zh
        if self._filter_mode == "dirty":
            self._rebuild_visible()
        else:
            try:
                vis_idx = self._visible_rows.index(src_row)
                mi = self.index(vis_idx)
                self.dataChanged.emit(mi, mi)
            except ValueError:
                pass
            self.statsChanged.emit()

    def _apply_batch_edits(self, updates: list[tuple[int, str]]) -> None:
        for src_row, new_zh in updates:
            cue = self._cues[src_row]
            key = self._cue_key(cue)
            if new_zh == cue.original_zh:
                self._dirty.pop(key, None)
            else:
                self._dirty[key] = new_zh
        if self._filter_mode == "dirty":
            self._rebuild_visible()
        else:
            if self._visible_rows:
                self.dataChanged.emit(self.index(0), self.index(len(self._visible_rows) - 1))
            self.statsChanged.emit()

    @Slot(str, str, result=int)
    def replaceAll(self, find_text: str, replace_text: str) -> int:  # noqa: N802
        if not self._editable or not find_text:
            return 0
        changes: list[tuple[int, str, str]] = []
        for idx, cue in enumerate(self._cues):
            if not cue.is_event:
                continue
            cur = self._current_zh(cue)
            if find_text in cur:
                nxt = cur.replace(find_text, replace_text).strip()
                if nxt and nxt != cur:
                    changes.append((idx, cur, nxt))
        if not changes:
            return 0
        self.undo_stack.push(_QmlBatchReplaceCmd(self, changes))
        return len(changes)

    @Slot()
    def undo(self) -> None:
        self.undo_stack.undo()

    @Slot()
    def redo(self) -> None:
        self.undo_stack.redo()

    @Slot(int, result=bool)
    def revertRow(self, src_row: int) -> bool:  # noqa: N802
        if not (0 <= src_row < len(self._cues)):
            return False
        cue = self._cues[src_row]
        old_zh = self._current_zh(cue)
        if old_zh == cue.original_zh:
            return False
        self.undo_stack.push(_QmlEditCueCmd(self, src_row, old_zh, cue.original_zh))
        return True

    @Slot()
    def revertAll(self) -> None:  # noqa: N802
        if not self._dirty:
            return
        changes: list[tuple[int, str, str]] = []
        for idx, cue in enumerate(self._cues):
            key = self._cue_key(cue)
            if key in self._dirty:
                changes.append((idx, self._dirty[key], cue.original_zh))
        if changes:
            self.undo_stack.push(_QmlBatchReplaceCmd(self, changes))

    def clear_dirty(self) -> None:
        self._dirty.clear()
        self.undo_stack.clear()
        self._rebuild_visible()
        self.undoStateChanged.emit()

    def build_segments_patch(self) -> list[dict[str, Any]]:
        by_seg: dict[int, list[dict[str, str]]] = {}
        for (seg_id, ev_id), new_zh in self._dirty.items():
            by_seg.setdefault(seg_id, []).append({"id": ev_id, "zh": new_zh})
        return [{"id": seg_id, "split_events": evs} for seg_id, evs in sorted(by_seg.items())]

    def dirty_payload(self) -> list[dict[str, Any]]:
        return self.build_segments_patch()
