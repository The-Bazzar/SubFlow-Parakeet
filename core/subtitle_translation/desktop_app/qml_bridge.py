"""Python <-> Qt Quick (QML Direct3D 11) reactive bridge, Win11 DWM caption tinting & native dialogs."""

from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot
from PySide6.QtGui import QColor, QGuiApplication
from PySide6.QtWidgets import QApplication, QColorDialog, QFileDialog

from .. import __version__
from ..gui import workspace_api
from ..gui.jobs import preview_stage_plan
from ..gui.progress_tracker import format_duration_short, stage_label
from .ass_style_parser import ASS_STYLE_PRESETS, AssTemplateDocument, serialize_ass_template
from .bridge_ass import AssStyleStudioMixin
from .bridge_config import ConfigAndEngineMixin, _API_PROVIDER_LABELS, _harness_help_meta
from .bridge_monitor import MonitorAndArtifactsMixin
from .bridge_tools import ToolsAndProxyMixin
from .maintenance import (
    collect_app_info,
    export_diagnostics_bundle,
    reset_ui_settings,
)
from .qml_models import QmlJobListModel, QmlProjectListModel, QmlSubtitleListModel
from .rich_preview import artifact_preview_kind
from .settings import (
    DEFAULT_WINDOW_HEIGHT,
    DEFAULT_WINDOW_WIDTH,
    MIN_WINDOW_HEIGHT,
    MIN_WINDOW_WIDTH,
    choose_default_window_size,
    compute_window_placement,
    desktop_config_dir,
    select_screen_rect,
)
from .state import AppController
from .theme_bridge import (  # noqa: F401
    FREE_COMMERCIAL_MONO_FONTS,
    FREE_COMMERCIAL_UI_FONTS,
    UI_ZOOM_LABELS,
    ThemeBridge,
    _installed_font_set,
    apply_win11_dwm_caption,
    resolve_app_font,
)
from .widgets import run_in_background
from .win_taskbar import WinTaskbarProgress, resolve_taskbar_state

logger = logging.getLogger(__name__)


LOG_LEVEL_ORDER = {"DEBUG": 10, "INFO": 20, "WARNING": 30, "ERROR": 40, "CRITICAL": 50}

STAGE_LABELS: dict[str, str] = {
    "download": "下载",
    "prepare": "稳轴转码",
    "whisper": "语音识别",
    "transcribe": "语音识别",
    "scene_detection": "场景检测",
    "glossary": "词表",
    "glossary/source_review": "词表+审阅",
    "translate": "翻译断句",
    "harness": "AI Harness",
    "mfa": "MFA 对轴",
    "existing_ass": "已有字幕",
    "postprocess": "导出",
    "burn": "字幕硬压",
}


def _clean_gpu_name(raw: str | None) -> str:
    if not raw:
        return "未检测到 NVIDIA GPU"
    text = re.sub(r"^GPU\s+\d+:\s*", "", raw.strip())
    text = re.sub(r"\s*\(UUID:[^)]*\)", "", text).strip()
    return text or raw.strip()


def _clean_ffmpeg_ver(raw: str | None) -> str:
    if not raw:
        return "未找到"
    m = re.search(r"ffmpeg version\s+([^\s]+)", raw)
    return f"v{m.group(1).split('-')[0]}" if m else raw.strip()[:28]


class WorkbenchBridge(
    MonitorAndArtifactsMixin,
    ToolsAndProxyMixin,
    ConfigAndEngineMixin,
    AssStyleStudioMixin,
    QObject,
):
    """Unified ViewModel connecting AppController, models, and all 4 QML pages."""

    toastEmitted = Signal(str, str)  # message, tone
    navigateRequested = Signal(int)  # tab index 0..3
    navigateSettingsSection = Signal(str)  # env | download | appearance | common | styles | advanced
    quitRequested = Signal()
    dropHandled = Signal(str, str)  # targetKind (primary|batch|json|ass), textValue
    windowResetRequested = Signal("QVariantMap")  # initialWindowRect payload after UI reset

    dirsChanged = Signal()
    prefsChanged = Signal()
    queueStateChanged = Signal()
    jobProgressChanged = Signal()
    healthChanged = Signal()
    stagePreviewChanged = Signal()
    logsChanged = Signal()
    monitorStateChanged = Signal()
    artifactStateChanged = Signal()
    assStateChanged = Signal()
    toolsStateChanged = Signal()
    proxyTestChanged = Signal()
    buildInfoChanged = Signal()
    cliInstallChanged = Signal()
    apiModelsChanged = Signal()

    def __init__(
        self,
        controller: AppController,
        parent: QObject | None = None,
        *,
        web_preview_available: bool = False,
    ) -> None:
        super().__init__(parent)
        self.controller = controller
        self._web_preview_available = bool(web_preview_available)
        self.job_model = QmlJobListModel(self)
        self.project_model = QmlProjectListModel(self)
        self.subtitle_model = QmlSubtitleListModel(self)
        self.subtitle_model.emptyEditRejected.connect(lambda: self.toastEmitted.emit("目标译文不能为空，已还原", "warn"))
        self.subtitle_model.statsChanged.connect(self._on_subtitle_stats_changed)

        self._preview_seq = 0
        self._stage_pills: list[dict[str, Any]] = []
        self._stage_error = ""
        self._engine_summary = "正在探测引擎状态…"
        self._health_loading = False
        self._projects_loading = False
        self._health_info: dict[str, Any] = self._default_health_info()

        self._selected_log_job_id = ""
        self._log_min_level = "ALL"
        self._log_keyword = ""
        self._log_entries_by_job: dict[str, list[dict[str, Any]]] = {}
        self._pending_log_batch: list[dict[str, Any]] = []
        self._log_text = ""

        self._current_project: dict[str, Any] | None = None
        self._current_doc: dict[str, Any] | None = None
        self._subtitle_doc_cache: dict[str, tuple[int, int, dict[str, Any]]] = {}
        self._current_sub_file = ""
        self._sub_files: list[dict[str, str]] = []
        self._artifacts: list[dict[str, Any]] = []
        self._artifact_view_active: bool = False
        self._current_artifact_name = ""
        self._current_artifact_content = ""
        self._current_artifact_sha: str | None = None
        self._current_artifact_path: Path | None = None
        self._current_artifact_writable: bool = True
        self._pending_monitor_path: str | None = None

        self._ass_doc: AssTemplateDocument | None = None
        self._ass_edit_target = "__bilingual__"
        self._ass_revision = 0
        self._ass_fonts: list[str] = []

        self._managed_tools: list[dict[str, Any]] = []
        self._tools_checking = False
        self._app_build_info: dict[str, Any] | None = None
        self._hardware_summary: str | None = None
        self._build_info_loading = False
        self._cli_installing = False
        self._cli_install_status = ""
        self._api_models_loading = False
        self._api_models_provider = ""
        self._api_models_list: list[dict[str, Any]] = []
        self._api_models_source = ""
        self._api_models_source_label = ""
        self._api_models_detail = ""
        self._api_models_seq = 0
        self._onboarding_status: dict[str, Any] = {
            "needsSetup": False,
            "missingAsr": False,
            "missingSemantic": False,
            "missingTools": False,
            "summary": "",
        }
        self._tool_updating_id = ""
        self._tool_update_progress = 0
        self._tool_update_status = ""
        self._tool_update_log = ""
        self._ytdlp_channel = "stable"
        self._check_updates_on_startup = False
        self._github_token_set = False
        self._proxy_testing = False
        self._proxy_test_result: dict[str, Any] = {}
        self._sync_tool_prefs_from_env()

        self._active_job_summary = "空闲就绪"
        self._active_title_prefix = ""
        self._active_overall_percent = 0
        self._window_active = True
        self._last_failed_unseen = False
        self._taskbar = WinTaskbarProgress()
        self._selected_job_progress: dict[str, Any] = self._empty_job_progress()
        self._progress_req_seq = 0
        self._active_timer = QTimer(self)
        self._active_timer.setInterval(1000)
        self._active_timer.timeout.connect(self._tick_active_job)

        self._log_flush_timer = QTimer(self)
        self._log_flush_timer.setInterval(50)
        self._log_flush_timer.timeout.connect(self._flush_logs)

        self._connect_controller()
        ordered = self._ordered_jobs()
        self.job_model.set_jobs(ordered)
        if ordered:
            self._selected_log_job_id = str(ordered[0].get("id") or "")
            self._load_logs_for_job(self._selected_log_job_id)
            self._refresh_selected_job_progress(self._selected_log_job_id)

        QTimer.singleShot(50, lambda: self.previewStages("single", "", "", "", "", "", "", "{}"))
        QTimer.singleShot(80, self.controller.refresh_health)
        QTimer.singleShot(140, self.controller.refresh_projects)
        if os.environ.get("QT_QPA_PLATFORM", "").strip().lower() != "offscreen":
            QTimer.singleShot(260, self.refreshLocalTools)
            QTimer.singleShot(520, self._ensure_build_info_loaded)
            if self._check_updates_on_startup:
                QTimer.singleShot(1800, lambda: self._run_check_tool_updates(silent=True))

    def _connect_controller(self) -> None:
        c = self.controller
        c.directories_changed.connect(lambda _p, _w: self.dirsChanged.emit())
        c.toast_requested.connect(self.toastEmitted.emit)
        c.health_loading.connect(self._on_health_loading)
        c.health_partial_updated.connect(self._on_health_data)
        c.health_updated.connect(self._on_health_data)
        c.projects_loading.connect(self._on_projects_loading)
        c.projects_updated.connect(self._on_projects_updated)
        c.jobs_snapshot_received.connect(self._on_jobs_snapshot)
        c.queue_updated.connect(self._on_queue_updated)
        c.job_updated.connect(self._on_job_updated)
        c.job_log_received.connect(self._on_job_log)

    def _default_health_info(self) -> dict[str, Any]:
        return {
            "parakeet": {"status": "探测中", "tone": "neutral", "dot": "neutral", "short": "Parakeet …", "detail": "正在探测 ASR 运行时…"},
            "mfa": {"status": "探测中", "tone": "neutral", "dot": "neutral", "short": "MFA …", "detail": "正在检测 MFA 运行时…"},
            "harness": {"status": "探测中", "tone": "neutral", "dot": "neutral", "short": "Harness …", "detail": "正在检查翻译引擎…"},
            "gpu": {"status": "探测中", "tone": "neutral", "dot": "neutral", "short": "GPU …", "detail": "正在检测 NVIDIA GPU 与 NVENC…"},
            "tools": {"status": "探测中", "tone": "neutral", "dot": "neutral", "short": "工具链 …", "detail": "正在检测 ffmpeg / yt-dlp / mpv…"},
        }

    # ── Reactive Properties ──
    @Property(str, constant=True)
    def appVersion(self) -> str:  # noqa: N802
        return __version__

    def _ensure_build_info_loaded(self) -> None:
        if self._app_build_info is not None or self._build_info_loading:
            return
        self._build_info_loading = True
        pdir = self.controller.project_dir
        wdir = self.controller.workspace_dir

        def _done(info: dict[str, Any]) -> None:
            self._build_info_loading = False
            self._app_build_info = dict(info)
            hw = info.get("hardware") if isinstance(info.get("hardware"), dict) else {}
            self._hardware_summary = str(hw.get("summary") or "未知设备")
            self.buildInfoChanged.emit()

        def _err(_msg: str) -> None:
            self._build_info_loading = False

        run_in_background(
            self,
            lambda: collect_app_info(pdir, wdir),
            on_success=_done,
            on_error=_err,
        )

    @Property("QVariantMap", notify=buildInfoChanged)
    def appBuildInfo(self) -> dict[str, Any]:  # noqa: N802
        if self._app_build_info is None:
            self._ensure_build_info_loaded()
            return {"version": __version__, "build_summary": f"v{__version__}"}
        return dict(self._app_build_info)

    @Property(str, notify=buildInfoChanged)
    def hardwareSummary(self) -> str:  # noqa: N802
        if self._hardware_summary is None:
            self._ensure_build_info_loaded()
            return "正在识别硬件加速与设备画像…"
        return self._hardware_summary

    @Property(bool, notify=cliInstallChanged)
    def cliInstalling(self) -> bool:  # noqa: N802
        return self._cli_installing

    @Property(str, notify=cliInstallChanged)
    def cliInstallStatus(self) -> str:  # noqa: N802
        return self._cli_install_status

    @Property(bool, notify=apiModelsChanged)
    def apiModelsLoading(self) -> bool:  # noqa: N802
        return self._api_models_loading

    @Property("QVariantList", notify=apiModelsChanged)
    def apiModelsList(self) -> list[dict[str, Any]]:  # noqa: N802
        return self._api_models_list

    @Property(str, notify=apiModelsChanged)
    def apiModelsSource(self) -> str:  # noqa: N802
        return self._api_models_source

    @Property(str, notify=apiModelsChanged)
    def apiModelsSourceLabel(self) -> str:  # noqa: N802
        return self._api_models_source_label

    @Property(str, notify=apiModelsChanged)
    def apiModelsDetail(self) -> str:  # noqa: N802
        return self._api_models_detail

    @Property("QVariantMap", notify=healthChanged)
    def onboardingStatus(self) -> dict[str, Any]:  # noqa: N802
        return dict(self._onboarding_status)

    @Slot(str)
    def openSettingsSection(self, sec: str) -> None:  # noqa: N802
        self.navigateSettingsSection.emit(str(sec or "env"))

    @Property(str, notify=queueStateChanged)
    def windowTitle(self) -> str:  # noqa: N802
        return f"{self._active_title_prefix}烤肉工作台  ·  SubFlow Parakeet v{__version__}"

    def attach_window(self, window: Any) -> None:
        try:
            self._taskbar.attach(int(window.winId()))
            self._sync_taskbar()
        except (AttributeError, RuntimeError, TypeError, ValueError) as exc:
            logger.debug("Taskbar HWND attach skipped: %s", exc)

    @Slot(bool)
    def setWindowActive(self, active: bool) -> None:  # noqa: N802
        self._window_active = bool(active)
        if self._window_active and self._last_failed_unseen:
            self._last_failed_unseen = False
            self._sync_taskbar()

    def _sync_taskbar(self) -> None:
        state, pct = resolve_taskbar_state(
            has_active_job=bool(self.controller.active_job_id),
            overall_percent=self._active_overall_percent,
            last_failed_unseen=self._last_failed_unseen,
        )
        self._taskbar.update(state, pct)

    @Property(str, notify=dirsChanged)
    def workspaceDir(self) -> str:  # noqa: N802
        return str(self.controller.workspace_dir)

    @Property(str, notify=dirsChanged)
    def workspaceShortName(self) -> str:  # noqa: N802
        w = str(self.controller.workspace_dir)
        return w if len(w) <= 14 else Path(w).name

    @Property(str, notify=dirsChanged)
    def projectDir(self) -> str:  # noqa: N802
        return str(self.controller.project_dir)

    @Property(bool, notify=prefsChanged)
    def minimizeToTray(self) -> bool:  # noqa: N802
        return bool(self.controller.settings.minimize_to_tray)

    @Property(bool, notify=prefsChanged)
    def autoScrollLogs(self) -> bool:  # noqa: N802
        return bool(self.controller.settings.auto_scroll_logs)

    @Property(int, notify=queueStateChanged)
    def queueBadgeCount(self) -> int:  # noqa: N802
        return (1 if self.controller.active_job_id else 0) + len(self.controller.queued_ids)

    @Property(bool, notify=queueStateChanged)
    def hasActiveJob(self) -> bool:  # noqa: N802
        return bool(self.controller.active_job_id)

    @Property(str, notify=queueStateChanged)
    def activeJobSummary(self) -> str:  # noqa: N802
        return self._active_job_summary

    @Property("QVariantMap", notify=jobProgressChanged)
    def selectedJobProgress(self) -> dict[str, Any]:  # noqa: N802
        return self._selected_job_progress

    @Property(int, notify=monitorStateChanged)
    def dirtyBadgeCount(self) -> int:  # noqa: N802
        return self.subtitle_model.dirtyCount

    @Property(bool, notify=healthChanged)
    def healthLoading(self) -> bool:  # noqa: N802
        return self._health_loading

    @Property(bool, notify=monitorStateChanged)
    def projectsLoading(self) -> bool:  # noqa: N802
        return self._projects_loading

    @Property("QVariantMap", notify=healthChanged)
    def healthInfo(self) -> dict[str, Any]:  # noqa: N802
        return self._health_info

    @Property(str, notify=healthChanged)
    def engineSummary(self) -> str:  # noqa: N802
        return self._engine_summary

    @Property("QVariantList", notify=stagePreviewChanged)
    def stagePills(self) -> list[dict[str, Any]]:  # noqa: N802
        return self._stage_pills

    @Property(str, notify=stagePreviewChanged)
    def stageError(self) -> str:  # noqa: N802
        return self._stage_error

    @Property(str, notify=logsChanged)
    def selectedLogJobId(self) -> str:  # noqa: N802
        return self._selected_log_job_id

    @Property(str, notify=logsChanged)
    def logText(self) -> str:  # noqa: N802
        return self._log_text

    @Property(str, notify=monitorStateChanged)
    def currentProjectTitle(self) -> str:  # noqa: N802
        return str((self._current_project or {}).get("name") or "从左侧选择一个视频项目")

    @Property(str, notify=monitorStateChanged)
    def currentProjectPath(self) -> str:  # noqa: N802
        return str((self._current_project or {}).get("path") or "")

    @Property(str, notify=monitorStateChanged)
    def currentDocStatus(self) -> str:  # noqa: N802
        if not self._current_project:
            return "选择后即可编辑双语字幕、预览视频或查看词表与日志"
        if not self._current_doc:
            return "正在加载字幕或该项目暂无字幕文件"
        mode = "可编辑" if self._current_doc.get("editable") else "只读预览"
        src_l = self._current_doc.get("source_lang") or "en"
        tgt_l = self._current_doc.get("target_lang") or "zh"
        fname = Path(self._current_sub_file).name if self._current_sub_file else ""
        return f"{mode} · {src_l} → {tgt_l} · {fname}"

    @Property(bool, notify=monitorStateChanged)
    def hasCurrentProject(self) -> bool:  # noqa: N802
        return self._current_project is not None

    @Property(bool, notify=monitorStateChanged)
    def currentProjectHasVideo(self) -> bool:  # noqa: N802
        return bool((self._current_project or {}).get("primary_video"))

    @Property(bool, notify=monitorStateChanged)
    def currentProjectHasAss(self) -> bool:  # noqa: N802
        return bool(((self._current_project or {}).get("artifacts") or {}).get("ass_files"))

    @Property(bool, notify=monitorStateChanged)
    def currentProjectHasBeautified(self) -> bool:  # noqa: N802
        return bool((self._current_project or {}).get("primary_beautified"))

    @Property("QVariantList", notify=monitorStateChanged)
    def subFilesList(self) -> list[dict[str, str]]:  # noqa: N802
        return self._sub_files

    @Property(str, notify=monitorStateChanged)
    def currentSubFile(self) -> str:  # noqa: N802
        return self._current_sub_file

    @Property("QVariantList", notify=artifactStateChanged)
    def artifactsList(self) -> list[dict[str, Any]]:  # noqa: N802
        return self._artifacts

    @Property(str, notify=artifactStateChanged)
    def currentArtifactName(self) -> str:  # noqa: N802
        return self._current_artifact_name

    @Property(str, notify=artifactStateChanged)
    def currentArtifactPath(self) -> str:  # noqa: N802
        return str(self._current_artifact_path) if self._current_artifact_path else ""

    @Property(bool, notify=artifactStateChanged)
    def currentArtifactWritable(self) -> bool:  # noqa: N802
        return self._current_artifact_writable

    @Property(str, notify=artifactStateChanged)
    def currentArtifactContent(self) -> str:  # noqa: N802
        return self._current_artifact_content

    @Property(str, notify=artifactStateChanged)
    def currentArtifactKind(self) -> str:  # noqa: N802
        return artifact_preview_kind(self._current_artifact_name)

    @Property(bool, constant=True)
    def webPreviewAvailable(self) -> bool:  # noqa: N802
        return self._web_preview_available

    @Property(int, notify=assStateChanged)
    def assRevision(self) -> int:  # noqa: N802
        return self._ass_revision

    @Property("QVariantMap", notify=assStateChanged)
    def assState(self) -> dict[str, Any]:  # noqa: N802
        return self._build_ass_state_dict()

    @Property(str, notify=assStateChanged)
    def assRawText(self) -> str:  # noqa: N802
        if self._ass_doc is None:
            return ""
        try:
            return serialize_ass_template(self._ass_doc)
        except Exception:
            return ""

    @Property("QVariantList", constant=True)
    def assPresets(self) -> list[dict[str, str]]:  # noqa: N802
        return [{"id": p["id"], "name": p["name"], "desc": p["desc"]} for p in ASS_STYLE_PRESETS]

    @Property("QVariantList", notify=assStateChanged)
    def assFonts(self) -> list[str]:  # noqa: N802
        if not self._ass_fonts:
            preferred = [
                "MiSans",
                "Alibaba PuHuiTi 2.0",
                "Noto Sans SC",
                "WenYuan Sans SC C",
                "WenYuan Serif SC C",
                "Resource Han Rounded SC",
                "LXGW WenKai",
                "LXGW 975 Gothic SC",
                "Sarasa Ji Gothic SC",
                "江城圆体",
                "Noto Serif CJK SC",
                "Noto Sans CJK SC",
                "Source Han Sans SC",
                "Source Han Serif SC",
                "Microsoft YaHei UI",
                "Microsoft YaHei",
                "SimHei",
                "Arial",
                "Segoe UI",
            ]
            installed = _installed_font_set()
            ordered = [f for f in preferred if f in installed]
            rest = sorted(f for f in installed if f not in set(ordered) and not f.startswith("@"))[:120]
            self._ass_fonts = ordered + rest
        return self._ass_fonts

    @Property("QVariantList", notify=toolsStateChanged)
    def managedTools(self) -> list[dict[str, Any]]:  # noqa: N802
        return self._managed_tools

    @Property(bool, notify=toolsStateChanged)
    def toolsChecking(self) -> bool:  # noqa: N802
        return self._tools_checking

    @Property(str, notify=toolsStateChanged)
    def toolUpdatingId(self) -> str:  # noqa: N802
        return self._tool_updating_id

    @Property(int, notify=toolsStateChanged)
    def toolUpdateProgress(self) -> int:  # noqa: N802
        return self._tool_update_progress

    @Property(str, notify=toolsStateChanged)
    def toolUpdateStatus(self) -> str:  # noqa: N802
        return self._tool_update_status

    @Property(str, notify=toolsStateChanged)
    def toolUpdateLog(self) -> str:  # noqa: N802
        return self._tool_update_log

    @Property(int, notify=toolsStateChanged)
    def toolUpdatesCount(self) -> int:  # noqa: N802
        return sum(1 for t in self._managed_tools if t.get("updateAvailable"))

    @Property(str, notify=toolsStateChanged)
    def ytdlpChannel(self) -> str:  # noqa: N802
        return self._ytdlp_channel

    @Property(bool, notify=toolsStateChanged)
    def checkUpdatesOnStartup(self) -> bool:  # noqa: N802
        return self._check_updates_on_startup

    @Property(bool, notify=toolsStateChanged)
    def githubTokenSet(self) -> bool:  # noqa: N802
        return self._github_token_set

    @Property(bool, notify=proxyTestChanged)
    def proxyTesting(self) -> bool:  # noqa: N802
        return self._proxy_testing

    @Property("QVariantMap", notify=proxyTestChanged)
    def proxyTestResult(self) -> dict[str, Any]:  # noqa: N802
        return self._proxy_test_result

    def current_ass_document(self) -> AssTemplateDocument | None:
        return self._ass_doc

    # ── Controller Event Handlers ──
    def _on_subtitle_stats_changed(self) -> None:
        self.monitorStateChanged.emit()

    def _on_health_loading(self, loading: bool) -> None:
        self._health_loading = bool(loading)
        self.healthChanged.emit()

    def _on_health_data(self, health: dict[str, Any]) -> None:
        pk = health.get("parakeet") or {}
        mfa = health.get("mfa") or {}
        harness = health.get("harness") or {}
        gpu = health.get("gpu") or {}
        tools = health.get("tools") or {}
        cookies = health.get("cookies") or {}
        flags = health.get("flags") or {}
        models = health.get("active_models") or {}

        engine = str(flags.get("asr_engine") or pk.get("engine") or "parakeet")
        backend = str(pk.get("backend") or flags.get("parakeet_backend") or "onnx")
        if pk.get("probing"):
            pk_info = {"status": "探测中", "tone": "neutral", "dot": "neutral", "short": "Parakeet …", "detail": f"引擎 {engine} ({backend.upper()}) 正在后台探测…"}
        else:
            ok = bool(pk.get("ok"))
            pk_info = {
                "status": "就绪" if ok else "未就绪",
                "tone": "ok" if ok else "warn",
                "dot": "ok" if ok else "warn",
                "short": "Parakeet 就绪" if ok else "Parakeet 未就绪",
                "detail": f"引擎 {engine} ({backend.upper()}) · 模型路由 {pk.get('model_selection') or flags.get('parakeet_model', 'auto')} · 最大切窗 {pk.get('max_chunk_seconds', '-')}s",
            }

        if mfa.get("probing"):
            mfa_info = {"status": "探测中", "tone": "neutral", "dot": "neutral", "short": "MFA …", "detail": "正在检测 MFA 运行时…"}
        elif mfa.get("ready"):
            ver = str(mfa.get("version") or "OK")
            mfa_info = {
                "status": f"v{ver}",
                "tone": "ok",
                "dot": "ok",
                "short": f"MFA {ver}",
                "detail": f"模式 {mfa.get('mode') or mfa.get('backend')} · G2P {'已启用' if mfa.get('use_g2p') else '关闭'} · {mfa.get('num_jobs', 1)} 核并行",
            }
        elif not mfa.get("enabled"):
            mfa_info = {"status": "已关闭", "tone": "neutral", "dot": "neutral", "short": "MFA 关", "detail": "当前 MFA_ENABLED=0，使用 ASR 原生词轴"}
        else:
            mfa_info = {"status": "未就绪", "tone": "warn", "dot": "warn", "short": "MFA 未就绪", "detail": str(mfa.get("detail") or "未找到 MFA 运行时")}

        sem = str(harness.get("backend") or "api")
        prov = str(harness.get("provider") or "antigravity")
        if prov == "openai":
            prov = "codex"
        elif prov == "dsh":
            prov = "deepseek"
        cli = harness.get("active_cli") or {}
        tr_m = models.get("translate") or {}
        api_prov = str(tr_m.get("provider") or "")
        api_model = str(tr_m.get("model") or "")
        raw_api_providers = health.get("api_providers") if isinstance(health.get("api_providers"), list) else []
        api_provider_choices: list[dict[str, str]] = []
        active_api_configured = True
        for item in raw_api_providers:
            if not isinstance(item, dict):
                continue
            pname = str(item.get("provider") or "").strip()
            if not pname:
                continue
            pconf = bool(item.get("configured"))
            if pname == api_prov:
                active_api_configured = pconf
            lbl = _API_PROVIDER_LABELS.get(pname.lower(), pname)
            api_provider_choices.append({"value": pname, "label": lbl})
        if api_prov and all(c["value"] != api_prov for c in api_provider_choices):
            api_provider_choices.insert(0, {"value": api_prov, "label": _API_PROVIDER_LABELS.get(api_prov.lower(), api_prov)})
        engine_key = f"harness:{prov}" if sem == "harness" else "api"
        help_meta = _harness_help_meta(engine_key, cli_path=str(cli.get("path") or ""))

        if harness.get("probing"):
            h_info = {
                "status": "探测中",
                "tone": "neutral",
                "dot": "neutral",
                "short": "Harness …",
                "detail": f"模式：{sem} ({prov}) 正在检查 CLI…",
                "backend": sem,
                "provider": prov,
                "engineKey": engine_key,
                "cliOk": False,
                "needsHelp": False,
                "apiProvider": api_prov,
                "apiModel": api_model,
                "apiProviders": api_provider_choices,
                "help": help_meta,
            }
        else:
            cli_ok = bool(cli.get("ok"))
            if sem == "harness":
                h_status = f"{prov.upper()} OK" if cli_ok else "CLI 异常"
                h_tone = "ok" if cli_ok else "danger"
                h_short = f"{prov.upper()} 就绪" if cli_ok else f"{prov.upper()} 异常"
                h_detail = f"模式：harness ({prov}) · CLI {str(cli.get('version') or '可用') if cli_ok else '未安装或不可用'} · API 备选 {api_prov or '-'}/{api_model or '-'}"
                needs_help = not cli_ok
            else:
                h_status = f"{api_prov.upper()} API" if api_prov else "API 模式"
                h_tone = "ok" if (api_prov and active_api_configured) else "warn"
                h_short = f"API · {api_prov}" if api_prov else "API 模式"
                key_hint = "" if (not raw_api_providers or active_api_configured) else "（未检测到 API Key）"
                h_detail = f"模式：LLM API 直连 · 当前 {api_prov or '-'}/{api_model or '-'}{key_hint} · Harness 备选 {prov}"
                needs_help = bool(raw_api_providers and not active_api_configured)
            h_info = {
                "status": h_status,
                "tone": h_tone,
                "dot": h_tone,
                "short": h_short,
                "detail": h_detail,
                "backend": sem,
                "provider": prov,
                "engineKey": engine_key,
                "cliOk": cli_ok,
                "needsHelp": needs_help,
                "apiProvider": api_prov,
                "apiModel": api_model,
                "apiProviders": api_provider_choices,
                "help": help_meta,
            }

        gpu_name = _clean_gpu_name(gpu.get("version"))
        nvenc = "支持 HEVC NVENC" if gpu.get("hevc_nvenc") else "CPU 编码回退"
        if gpu.get("detail") == "探测中…":
            g_info = {"status": "探测中", "tone": "neutral", "dot": "neutral", "short": "GPU …", "detail": "正在检测 NVIDIA GPU 与 NVENC…"}
        else:
            g_info = {
                "status": "NVENC" if gpu.get("hevc_nvenc") else ("GPU OK" if gpu.get("ok") else "CPU"),
                "tone": "ok" if gpu.get("ok") else "warn",
                "dot": "ok" if gpu.get("ok") else "warn",
                "short": "NVENC" if gpu.get("hevc_nvenc") else ("GPU OK" if gpu.get("ok") else "CPU"),
                "detail": f"{gpu_name} · {nvenc}",
            }

        ff_info = tools.get("ffmpeg") or {}
        if ff_info.get("detail") == "探测中…":
            t_info = {"status": "探测中", "tone": "neutral", "dot": "neutral", "short": "工具 …", "detail": "正在检测外部命令行工具…"}
        else:
            ff = _clean_ffmpeg_ver(ff_info.get("version"))
            yt = str((tools.get("yt_dlp") or {}).get("version") or "未找到")
            mpv = "已安装" if (tools.get("mpv") or {}).get("ok") else "未安装"
            ck = f"cookies.txt ({cookies.get('entries', 0)} 条)" if cookies.get("exists") else "无 cookies"
            all_core = bool(ff_info.get("ok") and (tools.get("yt_dlp") or {}).get("ok"))
            t_info = {
                "status": "就绪" if all_core else "缺工具",
                "tone": "ok" if all_core else "warn",
                "dot": "ok" if all_core else "warn",
                "short": "工具就绪" if all_core else "缺工具",
                "detail": f"ffmpeg {ff} · yt-dlp {yt} · mpv {mpv} · {ck}",
            }

        self._health_info = {"parakeet": pk_info, "mfa": mfa_info, "harness": h_info, "gpu": g_info, "tools": t_info}
        burn_txt = "仅出字幕" if flags.get("skip_burn") else "自动硬压"
        sem_txt = prov.upper() if sem == "harness" else "API"
        self._engine_summary = f"引擎：{engine.upper()} {backend.upper()}  ·  {sem_txt}  ·  {mfa_info['short']}  ·  {burn_txt}"

        # Compute first-run onboarding guard only after probing completes
        still_probing = bool(pk.get("probing") or harness.get("probing") or ff_info.get("detail") == "探测中…")
        if not still_probing:
            missing_asr = (engine in {"parakeet", "auto"}) and not bool(pk.get("ok"))
            missing_tools = not bool(ff_info.get("ok"))
            missing_sem = (sem == "harness" and not bool(cli.get("ok"))) or (
                sem != "harness" and not bool(tr_m.get("configured", True))
            )
            missing_items: list[str] = []
            if missing_tools:
                missing_items.append("FFmpeg")
            if missing_asr:
                missing_items.append("语音识别引擎 (Parakeet)")
            if missing_sem:
                missing_items.append("翻译引擎" if sem != "harness" else f"AI Harness ({prov})")
            self._onboarding_status = {
                "needsSetup": len(missing_items) > 0,
                "missingAsr": missing_asr,
                "missingSemantic": missing_sem,
                "missingTools": missing_tools,
                "summary": "尚未完成初始化：" + " · ".join(missing_items) if missing_items else "",
            }
        self.healthChanged.emit()
        if (
            sem == "api"
            and api_prov
            and not harness.get("probing")
            and os.environ.get("QT_QPA_PLATFORM", "").strip().lower() != "offscreen"
            and self._api_models_provider != api_prov
            and not self._api_models_loading
        ):
            self.refreshProviderModels(api_prov, False)

    def _on_projects_loading(self, loading: bool) -> None:
        self._projects_loading = bool(loading)
        self.monitorStateChanged.emit()

    def _on_projects_updated(self, result: dict[str, Any]) -> None:
        projects = list(result.get("projects") or [])
        self.project_model.set_projects(projects)
        self.monitorStateChanged.emit()
        if self._pending_monitor_path:
            target = self._pending_monitor_path
            self._pending_monitor_path = None
            self.selectProject(target)
        elif self._current_project is None and projects:
            self.selectProject(str(projects[0].get("path") or ""))

    def _ordered_jobs(self) -> list[dict[str, Any]]:
        return [
            self.controller.jobs_by_id[jid]
            for jid in self.controller.job_order
            if jid in self.controller.jobs_by_id
        ]

    def _empty_job_progress(self) -> dict[str, Any]:
        return {
            "hasData": False,
            "jobId": "",
            "jobStatus": "",
            "jobSummary": "",
            "overallPercent": 0,
            "currentStage": "",
            "currentLabel": "",
            "currentPercent": 0,
            "currentDetail": "",
            "elapsedLabel": "",
            "completedStages": 0,
            "totalStages": 0,
            "stages": [],
        }

    def _job_elapsed_mmss(self, job: dict[str, Any]) -> str:
        started = str(job.get("started_at") or "")
        if not started:
            return ""
        try:
            t0 = datetime.fromisoformat(started)
            finished = str(job.get("finished_at") or "")
            t1 = datetime.fromisoformat(finished) if finished else datetime.now(t0.tzinfo)
            sec = max(0, int((t1 - t0).total_seconds()))
            h, rem = divmod(sec, 3600)
            m, s = divmod(rem, 60)
            return f"{h}:{m:02d}:{s:02d}" if h > 0 else f"{m:02d}:{s:02d}"
        except ValueError:
            return ""

    def _build_progress_view(self, job: dict[str, Any], prog: dict[str, Any]) -> dict[str, Any]:
        status = str(job.get("status") or "")
        stages_view: list[dict[str, Any]] = []
        for s in prog.get("stages") or []:
            el = s.get("elapsed_sec")
            stages_view.append({
                "key": str(s.get("key") or ""),
                "label": str(s.get("label") or stage_label(str(s.get("key") or ""))),
                "status": str(s.get("status") or "pending"),
                "percent": int(s.get("percent") or 0),
                "detail": str(s.get("detail") or ""),
                "elapsedLabel": str(s.get("elapsed_label") or format_duration_short(el)),
            })
        return {
            "hasData": len(stages_view) > 0,
            "jobId": str(job.get("id") or ""),
            "jobStatus": status,
            "jobSummary": str(job.get("summary") or job.get("id") or ""),
            "overallPercent": int(prog.get("overall_percent") or (100 if status == "succeeded" else 0)),
            "currentStage": str(prog.get("current_stage") or ""),
            "currentLabel": str(prog.get("current_label") or stage_label(str(job.get("stage") or status))),
            "currentPercent": int(prog.get("current_percent") or 0),
            "currentDetail": str(prog.get("current_detail") or ""),
            "elapsedLabel": self._job_elapsed_mmss(job),
            "completedStages": int(prog.get("completed_stages") or 0),
            "totalStages": int(prog.get("total_stages") or len(stages_view)),
            "stages": stages_view,
        }

    def _refresh_selected_job_progress(self, job_id: str | None = None) -> None:
        target_id = job_id or self._selected_log_job_id or self.controller.active_job_id or ""
        if not target_id or target_id not in self.controller.jobs_by_id:
            if self._selected_job_progress.get("hasData"):
                self._selected_job_progress = self._empty_job_progress()
                self.jobProgressChanged.emit()
            return
        job = self.controller.jobs_by_id[target_id]
        prog = job.get("progress")
        if isinstance(prog, dict) and prog.get("stages"):
            self._selected_job_progress = self._build_progress_view(job, prog)
            self.jobProgressChanged.emit()
            return

        # Reconstruct historical job progress from disk log in background without stalling UI
        self._progress_req_seq += 1
        seq = self._progress_req_seq

        def _done(rebuilt: dict[str, Any] | None) -> None:
            if seq != self._progress_req_seq or target_id != (self._selected_log_job_id or self.controller.active_job_id):
                return
            cur_job = self.controller.jobs_by_id.get(target_id)
            if rebuilt and cur_job is not None:
                cur_job["progress"] = rebuilt
                self._selected_job_progress = self._build_progress_view(cur_job, rebuilt)
            else:
                self._selected_job_progress = self._empty_job_progress()
            self.jobProgressChanged.emit()

        run_in_background(
            self,
            lambda: self.controller.job_manager.get_job_progress(target_id),
            on_success=_done,
            on_error=lambda _err: None,
        )

    def _on_jobs_snapshot(self, _snap: dict[str, Any]) -> None:
        self.job_model.set_jobs(self._ordered_jobs())
        self._update_active_job_label()
        self._refresh_selected_job_progress()
        self.queueStateChanged.emit()

    def _on_queue_updated(self, _payload: dict[str, Any]) -> None:
        self.job_model.set_jobs(self._ordered_jobs())
        if self.controller.active_job_id and not self._selected_log_job_id:
            self._selected_log_job_id = self.controller.active_job_id
        self._update_active_job_label()
        self._refresh_selected_job_progress()
        self.queueStateChanged.emit()

    def _on_job_updated(self, job: dict[str, Any]) -> None:
        self.job_model.upsert_job(job)
        st = str(job.get("status") or "")
        if st == "succeeded":
            self.controller.refresh_projects()
        elif st == "failed" and not self._window_active:
            self._last_failed_unseen = True
        jid = str(job.get("id") or "")
        if jid and (jid == self._selected_log_job_id or jid == self.controller.active_job_id):
            if jid == self.controller.active_job_id and not self._selected_log_job_id:
                self._selected_log_job_id = jid
            self._refresh_selected_job_progress(jid)
        self._update_active_job_label()
        self.queueStateChanged.emit()

    def _on_job_log(self, job_id: str, entry: dict[str, Any]) -> None:
        buf = self._log_entries_by_job.setdefault(job_id, [])
        buf.append(entry)
        if len(buf) > 4000:
            del buf[:-3500]
        if job_id == self._selected_log_job_id:
            self._pending_log_batch.append(entry)
            if not self._log_flush_timer.isActive():
                self._log_flush_timer.start()

    def _update_active_job_label(self) -> None:
        aid = self.controller.active_job_id
        if aid and aid in self.controller.jobs_by_id:
            self._last_failed_unseen = False
            if not self._active_timer.isActive():
                self._active_timer.start()
            self._tick_active_job()
        else:
            if self._active_timer.isActive():
                self._active_timer.stop()
            qlen = len(self.controller.queued_ids)
            self._active_job_summary = f"排队 {qlen} 个任务" if qlen else "空闲就绪"
            self._active_title_prefix = ""
            self._active_overall_percent = 0
            self._sync_taskbar()
            self.queueStateChanged.emit()

    def _tick_active_job(self) -> None:
        aid = self.controller.active_job_id
        job = self.controller.jobs_by_id.get(aid) if aid else None
        if not job:
            return
        mmss = self._job_elapsed_mmss(job)
        elapsed = f" · {mmss}" if mmss else ""
        live_prog = self.controller.job_manager.get_job_progress(aid)
        if isinstance(live_prog, dict) and live_prog.get("stages"):
            job["progress"] = live_prog
            cur_lbl = str(live_prog.get("current_label") or stage_label(str(job.get("stage") or "running")))
            cur_pct = int(live_prog.get("current_percent") or 0)
            overall = int(live_prog.get("overall_percent") or 0)
            pct_part = f" {cur_pct}%" if cur_pct > 0 else ""
            self._active_job_summary = f"运行中：{cur_lbl}{pct_part}（总 {overall}%）{elapsed}"
            self._active_overall_percent = overall
            self._active_title_prefix = f"[{overall}% · {cur_lbl}] " if overall > 0 else f"[{cur_lbl}] "
            if self._selected_log_job_id == aid:
                self._selected_job_progress = self._build_progress_view(job, live_prog)
                self.jobProgressChanged.emit()
        else:
            stage_lbl = stage_label(str(job.get("stage") or "running"))
            self._active_job_summary = f"运行中：{stage_lbl}{elapsed}"
            self._active_overall_percent = 0
            self._active_title_prefix = f"[{stage_lbl}] "
        self._sync_taskbar()
        self.queueStateChanged.emit()

    # ── Deck Slots ──
    def _build_deck_payload(
        self,
        mode: str,
        primary_input: str,
        batch_urls: str,
        batch_report: str,
        json_path: str,
        ass_path: str,
        src_lang: str,
        tgt_lang: str,
        overrides_json: str,
    ) -> tuple[str, dict[str, Any], dict[str, str]]:
        try:
            raw_ov = json.loads(overrides_json or "{}")
            overrides = {str(k): str(v) for k, v in raw_ov.items() if str(v).strip()}
        except ValueError:
            overrides = {}

        if mode == "batch":
            params: dict[str, Any] = {"urls": batch_urls.strip()}
            if batch_report.strip():
                params["report"] = batch_report.strip()
            if src_lang.strip():
                params["source_lang"] = src_lang.strip()
            if tgt_lang.strip():
                params["target_lang"] = tgt_lang.strip()
            return "batch", params, overrides

        params = {}
        raw = primary_input.strip().strip('"')
        if raw:
            if raw.lower().startswith(("http://", "https://")):
                params["url"] = raw
            else:
                p = Path(raw)
                ext = p.suffix.lower()
                if ext == ".json":
                    params["json"] = raw
                elif ext == ".ass":
                    params["existing_ass"] = raw
                elif ext in workspace_api.VIDEO_EXTS or p.exists():
                    params["video"] = raw
                else:
                    params["url"] = raw
        if json_path.strip():
            params["json"] = json_path.strip()
        if ass_path.strip():
            params["existing_ass"] = ass_path.strip()
        if src_lang.strip():
            params["source_lang"] = src_lang.strip()
        if tgt_lang.strip():
            params["target_lang"] = tgt_lang.strip()
        return "pipeline", params, overrides

    @Slot(str, str, str, str, str, str, str, str)
    def previewStages(
        self,
        mode: str,
        primary_input: str,
        batch_urls: str,
        json_path: str,
        ass_path: str,
        src_lang: str,
        tgt_lang: str,
        overrides_json: str,
    ) -> None:  # noqa: N802
        cmd, params, overrides = self._build_deck_payload(
            mode, primary_input, batch_urls, "", json_path, ass_path, src_lang, tgt_lang, overrides_json
        )
        if cmd == "batch" and not str(params.get("urls") or "").strip():
            params["urls"] = "https://example.com/demo"

        self._preview_seq += 1
        seq = self._preview_seq
        pdir = self.controller.project_dir
        wdir = self.controller.workspace_dir

        def _done(plan: dict[str, Any]) -> None:
            if seq != self._preview_seq:
                return
            stages = list(plan.get("stages") or [cmd])
            self._stage_pills = [
                {"key": st, "label": STAGE_LABELS.get(st, st), "primary": st in {"harness", "mfa", "burn"}}
                for st in stages
            ]
            errs = list(plan.get("errors") or [])
            self._stage_error = ("配置冲突：" + "；".join(errs)) if errs else ""
            self.stagePreviewChanged.emit()

        def _err(msg: str) -> None:
            if seq != self._preview_seq:
                return
            self._stage_error = msg
            self.stagePreviewChanged.emit()

        run_in_background(
            self,
            lambda: preview_stage_plan(pdir, wdir, cmd, params, overrides),
            on_success=_done,
            on_error=_err,
        )

    @Slot(str, str, str, str, str, str, str, str, str, result=bool)
    def submitDeckJob(
        self,
        mode: str,
        primary_input: str,
        batch_urls: str,
        batch_report: str,
        json_path: str,
        ass_path: str,
        src_lang: str,
        tgt_lang: str,
        overrides_json: str,
    ) -> bool:  # noqa: N802
        cmd, params, overrides = self._build_deck_payload(
            mode, primary_input, batch_urls, batch_report, json_path, ass_path, src_lang, tgt_lang, overrides_json
        )
        if cmd == "pipeline" and not any(params.get(k) for k in ("url", "video", "json", "existing_ass")):
            self.toastEmitted.emit("请先粘贴视频链接，或选择本地视频 / JSON / ASS 文件", "warn")
            return False
        if cmd == "batch" and not str(params.get("urls") or "").strip():
            self.toastEmitted.emit("请至少粘贴一行视频链接或文件路径", "warn")
            return False
        try:
            job = self.controller.submit_job(cmd, params, env_overrides=overrides, switch_to_deck=False)
            self.selectLogJob(str(job["id"]))
            return True
        except Exception as exc:  # noqa: BLE001
            self.toastEmitted.emit(f"提交任务失败：{exc}", "danger")
            return False

    @Slot("QVariantList")
    def handleDroppedPaths(self, raw_paths: list[Any]) -> None:  # noqa: N802
        files = []
        for item in raw_paths:
            s = str(item or "").strip()
            if s.startswith("file:///"):
                s = s[8:]
            elif s.startswith("file://"):
                s = s[7:]
            from urllib.parse import unquote

            p = Path(unquote(s))
            if p.is_file():
                files.append(p)
        if not files:
            return
        if len(files) > 1:
            media = [str(f) for f in files if f.suffix.lower() in workspace_api.VIDEO_EXTS]
            if len(media) > 1:
                self.dropHandled.emit("batch", "\n".join(media))
                self.toastEmitted.emit(f"已拖入 {len(media)} 个视频至批量队列", "ok")
                return
        f0 = files[0]
        ext = f0.suffix.lower()
        if ext == ".json":
            self.dropHandled.emit("json", str(f0))
            self.toastEmitted.emit(f"已填入听录 JSON：{f0.name}", "info")
        elif ext == ".ass":
            self.dropHandled.emit("ass", str(f0))
            self.toastEmitted.emit(f"已填入双语 ASS：{f0.name}", "info")
        else:
            self.dropHandled.emit("primary", str(f0))
            self.toastEmitted.emit(f"已拖入本地文件：{f0.name}", "info")

    @Slot(str)
    def selectLogJob(self, job_id: str) -> None:  # noqa: N802
        if not job_id:
            return
        self._selected_log_job_id = job_id
        self._load_logs_for_job(job_id)
        self._refresh_selected_job_progress(job_id)

    def _load_logs_for_job(self, job_id: str) -> None:
        self._pending_log_batch.clear()
        if job_id not in self._log_entries_by_job:
            try:
                data = self.controller.get_job_logs(job_id, offset=0, limit=2000)
                self._log_entries_by_job[job_id] = list(data.get("entries") or [])
            except Exception:
                self._log_entries_by_job[job_id] = []
        self._rebuild_log_text()

    @Slot(str, str)
    def setLogFilter(self, min_level: str, keyword: str) -> None:  # noqa: N802
        self._log_min_level = min_level or "ALL"
        self._log_keyword = (keyword or "").strip().lower()
        self._rebuild_log_text()

    def _entry_passes_filter(self, entry: dict[str, Any]) -> bool:
        if self._log_min_level != "ALL":
            min_ord = LOG_LEVEL_ORDER.get(self._log_min_level, 0)
            lv_ord = LOG_LEVEL_ORDER.get(str(entry.get("level") or "INFO").upper(), 20)
            if lv_ord < min_ord:
                return False
        if self._log_keyword:
            raw = str(entry.get("text") or entry.get("raw") or "").lower()
            if self._log_keyword not in raw:
                return False
        return True

    def _format_log_line(self, entry: dict[str, Any]) -> str:
        ts = str(entry.get("timestamp") or "")[-12:]
        lv = str(entry.get("level") or "INFO").upper()[:5]
        st = str(entry.get("stage") or "")
        txt = str(entry.get("text") or entry.get("raw") or "")
        prefix = f"[{ts}] {lv:<5s}" if ts else f"{lv:<5s}"
        if st:
            prefix += f" [{st}]"
        return f"{prefix} {txt}"

    def _rebuild_log_text(self) -> None:
        entries = self._log_entries_by_job.get(self._selected_log_job_id, [])
        lines = [self._format_log_line(e) for e in entries[-1500:] if self._entry_passes_filter(e)]
        self._log_text = "\n".join(lines)
        self.logsChanged.emit()

    def _flush_logs(self) -> None:
        if not self._pending_log_batch:
            self._log_flush_timer.stop()
            return
        batch = self._pending_log_batch[:]
        self._pending_log_batch.clear()
        added = [self._format_log_line(e) for e in batch if self._entry_passes_filter(e)]
        if added:
            self._log_text = (self._log_text + "\n" + "\n".join(added)) if self._log_text else "\n".join(added)
            if len(self._log_text) > 160_000:
                self._log_text = self._log_text[-120_000:]
            self.logsChanged.emit()

    @Slot(str, str)
    def stopJob(self, job_id: str, mode: str) -> None:  # noqa: N802
        if job_id:
            self.controller.stop_job(job_id, mode)

    @Slot(str)
    def retryJob(self, job_id: str) -> None:  # noqa: N802
        if job_id:
            job = self.controller.retry_job(job_id)
            if job:
                self.selectLogJob(str(job["id"]))

    @Slot(str)
    def deleteJob(self, job_id: str) -> None:  # noqa: N802
        if job_id:
            self.controller.delete_job(job_id)

    @Slot(str, int)
    def moveJob(self, job_id: str, delta: int) -> None:  # noqa: N802
        q = list(self.controller.queued_ids)
        if job_id not in q:
            return
        idx = q.index(job_id)
        nxt = max(0, min(len(q) - 1, idx + delta))
        if nxt != idx:
            q.pop(idx)
            q.insert(nxt, job_id)
            self.controller.reorder_queue(q)

    @Slot(str)
    def openJobDir(self, job_id: str) -> None:  # noqa: N802
        job = self.controller.jobs_by_id.get(job_id)
        if not job:
            return
        target = self._resolve_job_project_dir(job) or Path(str(job.get("workspace_dir") or self.controller.workspace_dir))
        try:
            workspace_api.open_in_file_manager(target)
        except Exception as exc:  # noqa: BLE001
            self.toastEmitted.emit(f"打开目录失败：{exc}", "danger")

    @Slot(str)
    def openJobInMonitor(self, job_id: str) -> None:  # noqa: N802
        job = self.controller.jobs_by_id.get(job_id)
        if not job:
            self.navigateRequested.emit(1)
            return
        target = self._resolve_job_project_dir(job)
        if target:
            self._pending_monitor_path = str(target)
            self.selectProject(str(target))
        self.navigateRequested.emit(1)

    def _resolve_job_project_dir(self, job: dict[str, Any]) -> Path | None:
        outputs = job.get("outputs") or {}
        for k in ("OUTPUT_JSON", "OUTPUT_ASS", "OUTPUT_VIDEO", "OUTPUT_GLOSSARY"):
            val = outputs.get(k)
            if val:
                p = Path(str(val))
                return p if p.is_dir() else p.parent
        return None

    # ── Modules Slots ──
    @Slot(str, str, str)
    def submitToolJob(self, command: str, params_json: str, overrides_json: str) -> None:  # noqa: N802
        try:
            params = {k: v for k, v in json.loads(params_json or "{}").items() if str(v).strip()}
            overrides = {str(k): str(v) for k, v in json.loads(overrides_json or "{}").items() if str(v).strip()}
            job = self.controller.submit_job(command, params, env_overrides=overrides, switch_to_deck=False)
            self.selectLogJob(str(job["id"]))
            self.navigateRequested.emit(0)
        except (OSError, ValueError, RuntimeError) as exc:
            self.toastEmitted.emit(f"提交失败：{exc}", "danger")

    # ── Native Pickers, Clipboard & Centered Window Placement ──
    @Slot(str, str, str, result=str)
    def pickFile(self, title: str, file_filter: str, start_dir: str) -> str:  # noqa: N802
        base = start_dir or str(self.controller.workspace_dir)
        chosen, _ = QFileDialog.getOpenFileName(None, title or "选择文件", base, file_filter or "所有文件 (*.*)")
        return chosen or ""

    @Slot(str, str, str, result=str)
    def pickSaveFile(self, title: str, file_filter: str, start_dir: str) -> str:  # noqa: N802
        base = start_dir or str(self.controller.workspace_dir)
        chosen, _ = QFileDialog.getSaveFileName(None, title or "保存路径", base, file_filter or "所有文件 (*.*)")
        return chosen or ""

    @Slot(str, str, result=str)
    def pickDirectory(self, title: str, start_dir: str) -> str:  # noqa: N802
        base = start_dir or str(self.controller.workspace_dir)
        chosen = QFileDialog.getExistingDirectory(None, title or "选择目录", base)
        return chosen or ""

    @Slot(str, result=str)
    def pickColorHex(self, initial_hex: str) -> str:  # noqa: N802
        init = QColor(initial_hex or "#ffffff")
        chosen = QColorDialog.getColor(init, None, "选择字幕颜色")
        return chosen.name() if chosen.isValid() else ""

    @Slot(str)
    def copyText(self, text: str) -> None:  # noqa: N802
        cb = QGuiApplication.clipboard()
        if cb is not None:
            cb.setText(text or "")
            self.toastEmitted.emit("已复制到剪贴板", "info")

    @Slot(result="QVariantMap")
    def initialWindowRect(self) -> dict[str, Any]:  # noqa: N802
        primary_screen = QGuiApplication.primaryScreen()
        if primary_screen is not None:
            pg = primary_screen.availableGeometry()
            primary_rect = (pg.x(), pg.y(), pg.width(), pg.height())
        else:
            primary_rect = (0, 0, 1440, 900)

        all_rects: list[tuple[int, int, int, int]] = []
        for scr in QGuiApplication.screens():
            ag = scr.availableGeometry()
            all_rects.append((ag.x(), ag.y(), ag.width(), ag.height()))
        if not all_rects:
            all_rects = [primary_rect]

        s = self.controller.settings
        target_rect = select_screen_rect(
            all_rects,
            primary_rect,
            s.window_x,
            s.window_y,
            s.window_width,
            s.window_height,
        )
        ax, ay, aw, ah = target_rect

        desired_w, desired_h = s.window_width, s.window_height
        # On true first launch with stock default size, adapt cleanly to compact / 4K monitors
        if (
            s.window_x is None
            and s.window_y is None
            and desired_w == DEFAULT_WINDOW_WIDTH
            and desired_h == DEFAULT_WINDOW_HEIGHT
        ):
            desired_w, desired_h = choose_default_window_size(aw, ah)

        x, y, w, h = compute_window_placement(ax, ay, aw, ah, desired_w, desired_h, s.window_x, s.window_y)
        return {"x": x, "y": y, "width": w, "height": h, "maximized": bool(s.window_maximized)}

    @Slot(int, int, int, int, bool)
    def saveWindowState(self, x: int, y: int, width: int, height: int, maximized: bool) -> None:  # noqa: N802
        s = self.controller.settings
        s.window_maximized = bool(maximized)
        if not maximized and width >= MIN_WINDOW_WIDTH and height >= MIN_WINDOW_HEIGHT:
            s.window_x = int(x)
            s.window_y = int(y)
            s.window_width = int(width)
            s.window_height = int(height)
        self.controller.save_prefs()

    @Slot()
    def openDesktopDataDir(self) -> None:  # noqa: N802
        target = desktop_config_dir()
        try:
            workspace_api.open_in_file_manager(target)
        except (OSError, ValueError, RuntimeError) as exc:
            self.toastEmitted.emit(f"打开桌面数据目录失败：{exc}", "danger")

    @Slot()
    def exportDiagnostics(self) -> None:  # noqa: N802
        project_dir = self.controller.project_dir
        workspace_dir = self.controller.workspace_dir

        def _done(bundle_path: Path) -> None:
            self.toastEmitted.emit(f"已导出脱敏诊断包：{bundle_path.name}", "ok")
            try:
                workspace_api.open_in_file_manager(bundle_path.parent)
            except (OSError, ValueError, RuntimeError) as exc:
                logger.debug("Open diagnostics directory skipped: %s", exc)

        def _err(msg: str) -> None:
            self.toastEmitted.emit(f"导出诊断包失败：{msg}", "danger")

        run_in_background(
            self,
            lambda: export_diagnostics_bundle(project_dir, workspace_dir),
            on_success=_done,
            on_error=_err,
        )

    @Slot()
    def resetWindowUi(self) -> None:  # noqa: N802
        try:
            fresh = reset_ui_settings(keep_workspace=True, reset_appearance=False)
        except OSError as exc:
            self.toastEmitted.emit(f"重置界面配置失败：{exc}", "danger")
            return
        cur = self.controller.settings
        cur.window_width = fresh.window_width
        cur.window_height = fresh.window_height
        cur.window_x = fresh.window_x
        cur.window_y = fresh.window_y
        cur.window_maximized = fresh.window_maximized
        cur.ui_zoom = fresh.ui_zoom
        cur.monitor_splitter = list(fresh.monitor_splitter)
        cur.rack_splitter = list(fresh.rack_splitter)
        self.prefsChanged.emit()
        self.windowResetRequested.emit(self.initialWindowRect())
        self.toastEmitted.emit("已重置窗口尺寸、位置与缩放比例 (100%)", "ok")

    @Slot()
    def reloadAllConfig(self) -> None:  # noqa: N802
        self.controller.refresh_health()
        self.controller.refresh_projects()
        self.refreshLocalTools()
        self.toastEmitted.emit("已触发环境、工作区与工具链全量刷新", "info")

    @Slot(result=bool)
    def hasRunningJob(self) -> bool:  # noqa: N802
        return self.controller.has_running_job()

    @Slot()
    def shutdownAndQuit(self) -> None:  # noqa: N802
        self._active_timer.stop()
        self._log_flush_timer.stop()
        self._taskbar.close()
        self.quitRequested.emit()
        self.controller.shutdown()
        app = QApplication.instance()
        if app is not None:
            app.quit()
