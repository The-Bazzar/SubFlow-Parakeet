"""Media tool updater, proxy connectivity & download/burn config mixin for WorkbenchBridge."""

from __future__ import annotations

import json
import threading
from typing import Any

from PySide6.QtCore import QObject, Signal, Slot

from ..gui import config_api, tool_updater
from .widgets import run_in_background


class _ToolWorkerSignals(QObject):
    progress = Signal(int, str)
    log_line = Signal(str)
    finished = Signal(dict)
    failed = Signal(str)


class ToolsAndProxyMixin:
    """Managed tool update checks, standalone downloads, proxy tester & download/burn env slots."""

    def _sync_tool_prefs_from_env(self) -> None:
        try:
            vals = config_api.load_env_schema_and_values(self.controller.project_dir).get("values") or {}
        except (OSError, ValueError):
            vals = {}
        ch = (str(vals.get("YTDLP_UPDATE_CHANNEL") or "stable")).strip().lower()
        self._ytdlp_channel = ch if ch in tool_updater.YTDLP_CHANNELS else "stable"
        self._check_updates_on_startup = str(vals.get("CHECK_TOOL_UPDATES_ON_STARTUP") or "0").strip().lower() in {
            "1",
            "true",
            "yes",
            "on",
        }
        self._github_token_set = bool(str(vals.get("GITHUB_TOKEN") or "").strip())

    @Slot()
    def refreshLocalTools(self) -> None:  # noqa: N802
        self._sync_tool_prefs_from_env()
        pdir = self.controller.project_dir
        wdir = self.controller.workspace_dir

        def _done(items: list[dict[str, Any]]) -> None:
            prev_by_id = {it["id"]: it for it in self._managed_tools}
            merged: list[dict[str, Any]] = []
            for it in items:
                prev = prev_by_id.get(it["id"])
                if prev and prev.get("latestVersion") and prev.get("channel") == it.get("channel"):
                    it["latestVersion"] = prev["latestVersion"]
                    it["downloadUrl"] = prev.get("downloadUrl", "")
                    it["releaseUrl"] = prev.get("releaseUrl", "")
                    it["updateAvailable"] = bool(
                        it["installed"] and tool_updater.is_update_available(it["id"], it["currentVersion"], it["latestVersion"])
                    )
                merged.append(it)
            self._managed_tools = merged
            self.toolsStateChanged.emit()

        run_in_background(
            self,
            lambda: tool_updater.inspect_local_tools(pdir, wdir),
            on_success=_done,
            on_error=lambda err: self.toastEmitted.emit(f"探测媒体工具失败：{err}", "warn"),
        )

    @Slot()
    def checkToolUpdates(self) -> None:  # noqa: N802
        self._run_check_tool_updates(silent=False)

    def _run_check_tool_updates(self, *, silent: bool) -> None:
        if self._tools_checking:
            return
        self._sync_tool_prefs_from_env()
        self._tools_checking = True
        self.toolsStateChanged.emit()
        pdir = self.controller.project_dir
        wdir = self.controller.workspace_dir

        def _done(items: list[dict[str, Any]]) -> None:
            self._tools_checking = False
            self._managed_tools = items
            self.toolsStateChanged.emit()
            avail = [it["name"] for it in items if it.get("updateAvailable")]
            errs = [it for it in items if it.get("checkError")]
            if avail:
                self.toastEmitted.emit(f"发现 {len(avail)} 个工具可更新：" + "、".join(avail), "info")
            elif not silent:
                if errs:
                    self.toastEmitted.emit("部分工具网络检查失败（如直连 GitHub 超时，请先在「下载与压制」开启代理）", "warn")
                else:
                    self.toastEmitted.emit("所有已安装媒体工具均为最新版本", "ok")

        def _err(msg: str) -> None:
            self._tools_checking = False
            self.toolsStateChanged.emit()
            if not silent:
                self.toastEmitted.emit(f"检查工具更新失败：{msg}", "danger")

        run_in_background(
            self,
            lambda: tool_updater.check_all_tool_updates(pdir, wdir),
            on_success=_done,
            on_error=_err,
        )

    @Slot(str, bool)
    def updateTool(self, tool_id: str, force_standalone: bool = False) -> None:  # noqa: N802
        if self._tool_updating_id:
            self.toastEmitted.emit("当前已有工具正在安装或更新，请稍候…", "warn")
            return
        self._tool_updating_id = tool_id
        self._tool_update_progress = 2
        self._tool_update_status = "正在准备…"
        self._tool_update_log = ""
        self.toolsStateChanged.emit()

        pdir = self.controller.project_dir
        wdir = self.controller.workspace_dir
        sig = _ToolWorkerSignals(self)

        def _on_prog(pct: int, msg: str) -> None:
            self._tool_update_progress = pct
            self._tool_update_status = msg
            self.toolsStateChanged.emit()

        def _on_log(line: str) -> None:
            self._tool_update_log = (self._tool_update_log + "\n" + line) if self._tool_update_log else line
            if len(self._tool_update_log) > 40_000:
                self._tool_update_log = self._tool_update_log[-30_000:]
            self.toolsStateChanged.emit()

        def _on_done(res: dict[str, Any]) -> None:
            self._tool_updating_id = ""
            self._tool_update_progress = 100
            self._tool_update_status = str(res.get("message") or "已完成")
            if res.get("switchedStandalone") and res.get("envKey") and res.get("path"):
                try:
                    config_api.save_env_values(pdir, updates={str(res["envKey"]): str(res["path"])})
                except (OSError, ValueError):
                    pass
            self.toolsStateChanged.emit()
            self.toastEmitted.emit(self._tool_update_status, "ok")
            self.refreshLocalTools()
            self.controller.refresh_health()
            sig.deleteLater()

        def _on_fail(err: str) -> None:
            self._tool_updating_id = ""
            self._tool_update_progress = 0
            self._tool_update_status = f"失败：{err}"
            self._tool_update_log = (self._tool_update_log + "\nERROR: " + err) if self._tool_update_log else ("ERROR: " + err)
            self.toolsStateChanged.emit()
            self.toastEmitted.emit(f"工具更新失败：{err}", "danger")
            sig.deleteLater()

        sig.progress.connect(_on_prog)
        sig.log_line.connect(_on_log)
        sig.finished.connect(_on_done)
        sig.failed.connect(_on_fail)

        def _worker() -> None:
            try:
                res = tool_updater.update_or_install_tool(
                    tool_id,
                    pdir,
                    wdir,
                    force_standalone=bool(force_standalone),
                    on_progress=lambda p, m: sig.progress.emit(p, m),
                    on_log=lambda ln: sig.log_line.emit(ln),
                )
                sig.finished.emit(res)
            except Exception as exc:  # noqa: BLE001
                sig.failed.emit(str(exc).strip() or type(exc).__name__)

        threading.Thread(target=_worker, daemon=True, name=f"tool-update-{tool_id}").start()

    @Slot(str, str)
    def setToolCustomPath(self, tool_id: str, path_str: str) -> None:  # noqa: N802
        if tool_id not in tool_updater.TOOL_SPECS:
            return
        env_key = tool_updater.env_key_for_tool(tool_id)
        try:
            config_api.save_env_values(self.controller.project_dir, updates={env_key: (path_str or "").strip()})
            msg = (
                f"已更新 {tool_updater.TOOL_SPECS[tool_id]['name']} 路径"
                if path_str.strip()
                else f"已恢复 {tool_updater.TOOL_SPECS[tool_id]['name']} 自动探测（跟随系统 PATH）"
            )
            self.toastEmitted.emit(msg, "ok")
            self.refreshLocalTools()
            self.controller.refresh_health()
        except (OSError, ValueError) as exc:
            self.toastEmitted.emit(f"保存路径失败：{exc}", "danger")

    @Slot(str)
    def setYtdlpChannel(self, channel: str) -> None:  # noqa: N802
        clean = (channel or "stable").strip().lower()
        if clean not in tool_updater.YTDLP_CHANNELS or clean == self._ytdlp_channel:
            return
        try:
            config_api.save_env_values(self.controller.project_dir, updates={"YTDLP_UPDATE_CHANNEL": clean})
            self._ytdlp_channel = clean
            for it in self._managed_tools:
                if it.get("id") == "ytdlp":
                    it["channel"] = clean
                    it["latestVersion"] = ""
                    it["updateAvailable"] = False
            self.toolsStateChanged.emit()
            self.toastEmitted.emit(f"已切换 yt-dlp 更新通道为 {clean}（点击「检查更新」获取该通道最新版）", "info")
        except (OSError, ValueError) as exc:
            self.toastEmitted.emit(f"保存更新通道失败：{exc}", "danger")

    @Slot(bool)
    def setCheckUpdatesOnStartup(self, enabled: bool) -> None:  # noqa: N802
        try:
            config_api.save_env_values(
                self.controller.project_dir,
                updates={"CHECK_TOOL_UPDATES_ON_STARTUP": "1" if enabled else "0"},
            )
            self._check_updates_on_startup = bool(enabled)
            self.toolsStateChanged.emit()
            self.toastEmitted.emit("已开启启动时静默检查更新" if enabled else "已关闭启动时自动检查更新", "info")
        except (OSError, ValueError) as exc:
            self.toastEmitted.emit(f"保存失败：{exc}", "danger")

    @Slot(str)
    def setGithubToken(self, token: str) -> None:  # noqa: N802
        clean = (token or "").strip()
        try:
            config_api.save_env_values(self.controller.project_dir, updates={"GITHUB_TOKEN": clean})
            self._github_token_set = bool(clean)
            self.toolsStateChanged.emit()
            self.toastEmitted.emit("已保存 GitHub Token" if clean else "已清除 GitHub Token", "ok")
        except (OSError, ValueError) as exc:
            self.toastEmitted.emit(f"保存 GitHub Token 失败：{exc}", "danger")

    @Slot()
    def clearToolUpdateLog(self) -> None:  # noqa: N802
        self._tool_update_log = ""
        self._tool_update_status = ""
        self._tool_update_progress = 0
        self.toolsStateChanged.emit()

    @Slot(str, bool)
    def testProxy(self, proxy_url: str, enabled: bool) -> None:  # noqa: N802
        if self._proxy_testing:
            return
        self._proxy_testing = True
        self._proxy_test_result = {"ok": False, "partial": False, "summary": "正在测试 YouTube 与 GitHub 连通性…", "targets": []}
        self.proxyTestChanged.emit()

        def _done(res: dict[str, Any]) -> None:
            self._proxy_testing = False
            self._proxy_test_result = res
            self.proxyTestChanged.emit()
            tone = "ok" if res.get("ok") else ("warn" if res.get("partial") else "danger")
            self.toastEmitted.emit(str(res.get("summary") or "测通完成"), tone)

        def _err(msg: str) -> None:
            self._proxy_testing = False
            self._proxy_test_result = {"ok": False, "partial": False, "summary": f"测试出错：{msg}", "targets": []}
            self.proxyTestChanged.emit()
            self.toastEmitted.emit(f"测通失败：{msg}", "danger")

        run_in_background(
            self,
            lambda: tool_updater.test_proxy_connectivity(proxy_url, enabled=bool(enabled)),
            on_success=_done,
            on_error=_err,
        )

    @Slot(result="QVariantMap")
    def loadDownloadBurnEnv(self) -> dict[str, Any]:  # noqa: N802
        try:
            data = config_api.load_env_schema_and_values(self.controller.project_dir)
            vals = dict(data.get("values") or {})
            defaults = {
                "YTDLP_PROXY_ENABLED": "0",
                "YTDLP_PROXY": "",
                "YTDLP_COOKIES_MODE": "auto",
                "YTDLP_COOKIES_FILE": "",
                "YTDLP_COOKIES_BROWSER": "chrome",
                "YTDLP_CONCURRENT_FRAGMENTS": "",
                "YTDLP_MAX_RESOLUTION": "",
                "YTDLP_PREFERRED_VCODEC": "",
                "YTDLP_JS_RUNTIME": "auto",
                "YTDLP_SPONSORBLOCK_MODE": "remove",
                "YTDLP_SPONSORBLOCK_CATEGORIES": "sponsor,selfpromo",
                "YTDLP_RATE_LIMIT": "",
                "YTDLP_EXTRA_ARGS_JSON": "[]",
                "BURN_BACKEND": "ffmpeg",
                "BURN_OVC": "hevc_nvenc",
                "BURN_OVCOPTS": "source-bitrate",
                "BURN_OAC": "aac",
                "BURN_RES": "",
                "BURN_EXTRA_ARGS_JSON": "[]",
                "PREPARE_VIDEO_ENCODER": "auto",
                "PREPARE_VIDEO_CQ": "12",
                "PREPARE_AUDIO_CODEC": "flac",
            }
            for k, d in defaults.items():
                if not str(vals.get(k) or "").strip():
                    vals[k] = d
            return vals
        except (OSError, ValueError) as exc:
            self.toastEmitted.emit(f"加载下载与压制配置失败：{exc}", "danger")
            return {}

    @Slot(str, result=bool)
    def saveDownloadBurnEnv(self, updates_json: str) -> bool:  # noqa: N802
        try:
            updates = {str(k): str(v) for k, v in json.loads(updates_json or "{}").items()}
            errs = config_api.validate_env_updates(updates)
            if errs:
                self.toastEmitted.emit("校验失败：" + "；".join(f"{e['key']}: {e['message']}" for e in errs[:4]), "danger")
                return False
            config_api.save_env_values(self.controller.project_dir, updates=updates)
            self._sync_tool_prefs_from_env()
            self.toolsStateChanged.emit()
            self.toastEmitted.emit("已保存下载与压制设置", "ok")
            self.controller.refresh_health()
            return True
        except (OSError, ValueError, KeyError) as exc:
            self.toastEmitted.emit(f"保存失败：{exc}", "danger")
            return False
