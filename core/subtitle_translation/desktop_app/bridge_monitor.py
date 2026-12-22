"""Monitor, subtitle editing & artifact rich-preview mixin for WorkbenchBridge."""

from __future__ import annotations

import urllib.parse
from pathlib import Path
from typing import Any

from PySide6.QtCore import QUrl, Slot
from PySide6.QtGui import QDesktopServices

from ..gui import workspace_api
from .rich_preview import artifact_preview_kind, render_artifact_html, render_artifact_web_payload
from .widgets import format_seconds, launch_mpv_preview, run_in_background


class MonitorAndArtifactsMixin:
    """Project selection, bilingual subtitle editor, mpv preview & artifact studio slots."""

    def _pick_preferred_ass(self, proj: dict[str, Any] | None) -> Path | None:
        ass_files = list(((proj or {}).get("artifacts") or {}).get("ass_files") or [])
        if not ass_files:
            return None
        for p in ass_files:
            nm = Path(p).name.lower()
            if ".en-zh." in nm or "-zh." in nm or "bilingual" in nm:
                return Path(p)
        return Path(ass_files[0])

    @Slot(str, str, "QVariantMap", result=str)
    def renderArtifactPreview(self, text: str, filename: str, palette: dict[str, Any]) -> str:  # noqa: N802
        return render_artifact_html(text or "", filename or self._current_artifact_name, palette or {})

    @Slot(str, str, "QVariantMap", result="QVariantMap")
    def renderArtifactWebPayload(self, text: str, filename: str, palette: dict[str, Any]) -> dict[str, Any]:  # noqa: N802
        fname = filename or self._current_artifact_name
        pal = palette or {}
        if self._web_preview_available:
            return render_artifact_web_payload(text or "", fname, pal)
        return {
            "kind": artifact_preview_kind(fname),
            "fallback_html": render_artifact_html(text or "", fname, pal),
            "toc": [],
        }

    @Slot(str)
    def handleRichPreviewUrl(self, raw_url: str) -> None:  # noqa: N802
        clean = (raw_url or "").strip()
        if not clean:
            return
        if clean.startswith("subflow://"):
            parsed = urllib.parse.urlparse(clean)
            qs = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
            action = (parsed.netloc or parsed.path.lstrip("/")).strip().lower()
            if action == "copy":
                text_val = (qs.get("text") or [""])[0]
                if text_val:
                    self.copyText(text_val)
            elif action == "seek":
                raw_sec = (qs.get("sec") or ["0"])[0]
                try:
                    self.previewInMpv(max(0.0, float(raw_sec)))
                except ValueError:
                    return
            return
        if clean.startswith(("https://", "http://", "mailto:")):
            QDesktopServices.openUrl(QUrl(clean))

    @Slot()
    def refreshProjects(self) -> None:  # noqa: N802
        self.controller.refresh_projects()

    @Slot(str)
    def selectProject(self, path: str) -> None:  # noqa: N802
        proj = self.project_model.find_project(path)
        if proj is None:
            return
        self._current_project = proj
        self._current_doc = None
        self._sub_files = []
        self._current_sub_file = ""

        artifacts = proj.get("artifacts") or {}
        if isinstance(artifacts, dict):
            for p_str in artifacts.get("beautified_jsons") or []:
                nm = Path(str(p_str)).name
                self._sub_files.append({"path": str(p_str), "name": nm, "label": f"[成品] {nm}"})
            for p_str in artifacts.get("asr_jsons") or []:
                nm = Path(str(p_str)).name
                if not any(s["path"] == str(p_str) for s in self._sub_files):
                    self._sub_files.append({"path": str(p_str), "name": nm, "label": f"[原始ASR] {nm}"})

        arts: list[dict[str, Any]] = []
        if isinstance(artifacts, dict):
            def _add_art(tag: str, p_val: str | None) -> None:
                if p_val:
                    nm = Path(str(p_val)).name
                    arts.append({"path": str(p_val), "name": nm, "label": f"[{tag}] {nm}"})

            _add_art("词表", artifacts.get("glossary"))
            _add_art("源文审校", artifacts.get("source_review"))
            for desc in artifacts.get("descriptions") or []:
                _add_art("简介", desc)
            _add_art("场景切点", artifacts.get("scenes"))
            _add_art("联网查证", artifacts.get("web_evidence"))
            _add_art("运行日志", artifacts.get("log"))
            for tr in artifacts.get("harness_traces") or []:
                _add_art("Harness Trace", tr)
            for ass in artifacts.get("ass_files") or []:
                _add_art("ASS", ass)
            for srt in artifacts.get("srt_files") or []:
                _add_art("SRT", srt)

        self._artifacts = arts
        self._current_artifact_name = ""
        self._current_artifact_content = ""
        self._current_artifact_sha = None
        self._current_artifact_path = None
        self._current_artifact_writable = True
        self.artifactStateChanged.emit()

        if self._sub_files:
            self._current_sub_file = self._sub_files[0]["path"]
            self.monitorStateChanged.emit()
            self._load_subtitle_doc_async(Path(self._current_sub_file))
        else:
            self.subtitle_model.load_document(None)
            self.monitorStateChanged.emit()

        if self._artifact_view_active and self._artifacts:
            self.loadArtifact(str(self._artifacts[0]["path"]))

    @Slot(bool)
    def setArtifactViewActive(self, active: bool) -> None:  # noqa: N802
        self._artifact_view_active = bool(active)
        if self._artifact_view_active and self._artifacts and self._current_artifact_path is None:
            self.loadArtifact(str(self._artifacts[0]["path"]))

    @Slot(str)
    def switchSubFile(self, sub_path: str) -> None:  # noqa: N802
        if not self._current_project or not sub_path or sub_path == self._current_sub_file:
            return
        self._current_sub_file = sub_path
        self.monitorStateChanged.emit()
        self._load_subtitle_doc_async(Path(sub_path))

    def _load_subtitle_doc_async(self, sub_path: Path) -> None:
        pdir = self.controller.project_dir
        target_str = str(sub_path)

        try:
            st = sub_path.stat()
            cache_hit = self._subtitle_doc_cache.get(target_str)
            if cache_hit is not None and cache_hit[0] == st.st_mtime_ns and cache_hit[1] == st.st_size:
                self._current_doc = cache_hit[2]
                self.subtitle_model.load_document(cache_hit[2])
                self.monitorStateChanged.emit()
                return
        except OSError:
            pass

        def _worker() -> tuple[int, int, dict[str, Any]]:
            st_now = sub_path.stat()
            doc = workspace_api.load_subtitle_document(sub_path, pdir)
            return st_now.st_mtime_ns, st_now.st_size, doc

        def _done(result: tuple[int, int, dict[str, Any]]) -> None:
            mtime_ns, size, doc = result
            if len(self._subtitle_doc_cache) >= 16:
                oldest_key = next(iter(self._subtitle_doc_cache))
                self._subtitle_doc_cache.pop(oldest_key, None)
            self._subtitle_doc_cache[target_str] = (mtime_ns, size, doc)
            if self._current_sub_file != target_str:
                return
            self._current_doc = doc
            self.subtitle_model.load_document(doc)
            self.monitorStateChanged.emit()

        run_in_background(
            self,
            _worker,
            on_success=_done,
            on_error=lambda err: self.toastEmitted.emit(f"加载字幕失败：{err}", "danger"),
        )

    @Slot(float)
    def previewInMpv(self, start_sec: float = 0.0) -> None:  # noqa: N802
        if not self._current_project:
            return
        video_raw = self._current_project.get("primary_video")
        if not video_raw:
            self.toastEmitted.emit("该项目目录内未找到可播放视频", "warn")
            return
        ass_path = self._pick_preferred_ass(self._current_project)
        sec = float(start_sec) if start_sec and float(start_sec) > 0.0 else None
        try:
            launch_mpv_preview(
                project_dir=self.controller.project_dir,
                workspace_dir=self.controller.workspace_dir,
                video_path=Path(str(video_raw)),
                subtitle_path=ass_path,
                start_seconds=sec,
            )
            at_str = f"（定位到 {format_seconds(sec)}）" if sec is not None else ""
            self.toastEmitted.emit(f"已唤起视频预览{at_str}", "ok")
        except (OSError, ValueError, RuntimeError) as exc:
            self.toastEmitted.emit(f"启动预览失败：{exc}", "danger")

    @Slot(bool)
    def saveSubtitles(self, reexport: bool = True) -> None:  # noqa: N802
        if not self._current_project or not self._current_doc or not self._current_doc.get("editable"):
            self.toastEmitted.emit("当前字幕不可编辑", "warn")
            return
        segments_patch = self.subtitle_model.build_segments_patch()
        dirty_n = self.subtitle_model.dirtyCount
        if not segments_patch and not reexport:
            self.toastEmitted.emit("没有待保存的修改", "info")
            return
        pdir = self.controller.project_dir
        target_path = Path(str(self._current_doc["path"]))
        expected_sha = str(self._current_doc.get("sha256") or "")

        def _done(_res: dict[str, Any]) -> None:
            self._subtitle_doc_cache.pop(str(target_path), None)
            self.subtitle_model.clear_dirty()
            msg = f"已保存 {dirty_n} 处修改并原子重导 ASS/SRT" if reexport else f"已保存 {dirty_n} 处修改到 JSON"
            self.toastEmitted.emit(msg, "ok")
            self._load_subtitle_doc_async(target_path)

        run_in_background(
            self,
            lambda: workspace_api.save_subtitle_document(
                target_path, pdir, expected_sha, segments_patch, reexport=reexport
            ),
            on_success=_done,
            on_error=lambda err: self.toastEmitted.emit(f"保存字幕失败：{err}", "danger"),
        )

    @Slot()
    def runProjectProofread(self) -> None:  # noqa: N802
        if not self._current_project or not self._current_project.get("primary_beautified"):
            self.toastEmitted.emit("当前项目没有 .beautified.json，无法校对", "warn")
            return
        try:
            self.controller.submit_job(
                "proofread",
                {"json": str(self._current_project["primary_beautified"])},
                workspace_override=Path(str(self._current_project["path"])),
                switch_to_deck=False,
            )
            self.navigateRequested.emit(0)
        except (OSError, ValueError, RuntimeError) as exc:
            self.toastEmitted.emit(f"提交校对任务失败：{exc}", "danger")

    @Slot()
    def runProjectBurn(self) -> None:  # noqa: N802
        if not self._current_project or not self._current_project.get("primary_video"):
            self.toastEmitted.emit("未找到可硬压的视频文件", "warn")
            return
        ass_path = self._pick_preferred_ass(self._current_project)
        params: dict[str, Any] = {"video": str(self._current_project["primary_video"])}
        if ass_path:
            params["subtitle"] = str(ass_path)
        try:
            self.controller.submit_job(
                "burn",
                params,
                workspace_override=Path(str(self._current_project["path"])),
                switch_to_deck=False,
            )
            self.navigateRequested.emit(0)
        except (OSError, ValueError, RuntimeError) as exc:
            self.toastEmitted.emit(f"提交硬压任务失败：{exc}", "danger")

    @Slot()
    def openCurrentProjectDir(self) -> None:  # noqa: N802
        if self._current_project:
            try:
                workspace_api.open_in_file_manager(Path(str(self._current_project["path"])))
            except (OSError, ValueError, RuntimeError) as exc:
                self.toastEmitted.emit(f"打开目录失败：{exc}", "danger")

    @Slot(str)
    def loadArtifact(self, path_or_name: str) -> None:  # noqa: N802
        if not self._current_project or not path_or_name:
            return
        target = Path(path_or_name)
        if not target.is_file():
            for a in self._artifacts:
                if a.get("name") == path_or_name or a.get("path") == path_or_name:
                    target = Path(str(a["path"]))
                    break
        target_str = str(target)

        def _done(data: dict[str, Any]) -> None:
            self._current_artifact_path = target
            self._current_artifact_name = target.name
            self._current_artifact_content = str(data.get("content") or "")
            self._current_artifact_sha = str(data.get("sha256") or "")
            self._current_artifact_writable = bool(data.get("writable", True))
            self.artifactStateChanged.emit()

        def _err(err: str) -> None:
            if str(target) == target_str:
                self._current_artifact_path = target
                self._current_artifact_name = target.name
                self._current_artifact_content = f"无法读取文件：{err}"
                self._current_artifact_writable = False
                self.artifactStateChanged.emit()

        run_in_background(
            self,
            lambda: workspace_api.read_artifact(target),
            on_success=_done,
            on_error=_err,
        )

    @Slot(str)
    def saveArtifact(self, content: str) -> None:  # noqa: N802
        if not self._current_artifact_path or not self._current_artifact_writable:
            return
        path = self._current_artifact_path
        expected = self._current_artifact_sha

        def _done(res: dict[str, Any]) -> None:
            self._current_artifact_sha = str(res.get("sha256") or "")
            self._current_artifact_content = content
            self.artifactStateChanged.emit()
            self.toastEmitted.emit(f"已保存 {path.name}", "ok")

        run_in_background(
            self,
            lambda: workspace_api.write_artifact(path, content, expected_sha256=expected),
            on_success=_done,
            on_error=lambda err: self.toastEmitted.emit(f"保存失败：{err}", "danger"),
        )
