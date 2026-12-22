"""Semantic engine switching, live API model selection & .env/config files mixin."""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from PySide6.QtCore import QUrl, Slot
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFileDialog

from ..gui import config_api, workspace_api
from ..model_context import persist_limit
from .widgets import run_in_background

logger = logging.getLogger(__name__)

_API_PROVIDER_LABELS: dict[str, str] = {
    "gemini": "Google Gemini",
    "deepseek": "DeepSeek",
    "openai": "OpenAI",
    "openrouter": "OpenRouter",
    "llama": "Ollama (本地)",
}


def _harness_help_meta(engine_key: str, *, cli_path: str = "") -> dict[str, Any]:
    """Return install / login / docs guidance metadata for the selected translation engine."""
    key = (engine_key or "harness:antigravity").strip().lower()
    if key == "harness:codex":
        return {
            "provider": "codex",
            "title": "OpenAI Codex CLI (codex)",
            "installCmd": "npm install -g @openai/codex",
            "loginCmd": "codex login",
            "docsUrl": "https://github.com/openai/codex",
            "docsLabel": "GitHub 官方页",
            "canOneClickInstall": True,
            "envKey": "CODEX_PATH",
            "cliPath": cli_path,
            "hint": "基于 Node.js (npm) 全局安装；装完后在终端执行 codex login 登录，或在 .env 填写 OPENAI_API_KEY。",
        }
    if key == "harness:deepseek":
        return {
            "provider": "deepseek",
            "title": "DeepSeek Harness CLI (dsh)",
            "installCmd": "npm install -g @deepseek-ai/dsh",
            "loginCmd": "",
            "docsUrl": "https://www.npmjs.com/package/@deepseek-ai/dsh",
            "docsLabel": "npm 官网页",
            "canOneClickInstall": True,
            "envKey": "DSH_PATH",
            "cliPath": cli_path,
            "hint": "基于 Node.js (npm) 全局安装；装完后在「高级配置 → 全部 .env」中配置 DEEPSEEK_API_KEY 即可使用。",
        }
    if key == "api":
        return {
            "provider": "api",
            "title": "LLM API 直连（Gemini / DeepSeek / OpenAI 兼容）",
            "installCmd": "",
            "loginCmd": "",
            "docsUrl": "",
            "docsLabel": "",
            "canOneClickInstall": False,
            "envKey": "TRANSLATE_PROVIDER",
            "cliPath": "",
            "hint": "无需安装任何外部 CLI。在 providers.json 配置接口地址与默认模型，并在 .env 填入对应 *_API_KEY 即可直接翻译。",
        }
    return {
        "provider": "antigravity",
        "title": "Google Antigravity CLI (agy)",
        "installCmd": "",
        "loginCmd": "agy login",
        "docsUrl": "https://antigravity.google",
        "docsLabel": "打开官网下载",
        "canOneClickInstall": False,
        "envKey": "AGY_PATH",
        "cliPath": cli_path,
        "hint": "安装 Antigravity 客户端后会自动提供 agy 命令并共享登录态；若未加入 PATH，可在 .env 中手动设置 AGY_PATH。",
    }


class ConfigAndEngineMixin:
    """Engine switcher, CLI installer, live API model picker, .env & prompt/config editor slots."""

    @Slot()
    def refreshHealth(self) -> None:  # noqa: N802
        self.controller.refresh_health()
        self.refreshLocalTools()

    @Slot(bool)
    def setMinimizeToTray(self, enabled: bool) -> None:  # noqa: N802
        self.controller.settings.minimize_to_tray = bool(enabled)
        self.controller.save_prefs()
        self.prefsChanged.emit()
        self.toastEmitted.emit("已更新系统托盘最小化偏好", "info")

    @Slot(bool)
    def setAutoScrollLogs(self, enabled: bool) -> None:  # noqa: N802
        self.controller.settings.auto_scroll_logs = bool(enabled)
        self.controller.save_prefs()
        self.prefsChanged.emit()

    @Slot()
    def pickWorkspaceDir(self) -> None:  # noqa: N802
        chosen = QFileDialog.getExistingDirectory(None, "选择输出工作区目录", str(self.controller.workspace_dir))
        if chosen:
            try:
                self.controller.set_directories(workspace_dir=Path(chosen))
                self.toastEmitted.emit(f"已切换工作区：{chosen}", "ok")
            except ValueError as err:
                self.toastEmitted.emit(str(err), "danger")

    @Slot()
    def pickProjectDir(self) -> None:  # noqa: N802
        chosen = QFileDialog.getExistingDirectory(None, "选择配置根目录 (--project-dir)", str(self.controller.project_dir))
        if chosen:
            try:
                self.controller.set_directories(project_dir=Path(chosen))
                self.toastEmitted.emit(f"已切换配置目录：{chosen}", "ok")
            except ValueError as err:
                self.toastEmitted.emit(str(err), "danger")

    @Slot(str, result=bool)
    def switchSemanticEngine(self, engine_key: str) -> bool:  # noqa: N802
        key = (engine_key or "").strip().lower()
        labels = {
            "harness:antigravity": "Antigravity (agy)",
            "harness:codex": "OpenAI Codex",
            "harness:deepseek": "DeepSeek (dsh)",
            "api": "LLM API 直连",
        }
        if key not in labels:
            self.toastEmitted.emit(f"未知翻译引擎选项：{engine_key}", "danger")
            return False
        if key == "api":
            updates = {"SEMANTIC_BACKEND": "api"}
            next_backend = "api"
            next_provider = str((self._health_info.get("harness") or {}).get("provider") or "antigravity")
        else:
            next_backend = "harness"
            next_provider = key.split(":", 1)[1]
            updates = {"SEMANTIC_BACKEND": "harness", "HARNESS_PROVIDER": next_provider}
        try:
            errs = config_api.validate_env_updates(updates)
            if errs:
                self.toastEmitted.emit("切换失败：" + "；".join(f"{e['key']}: {e['message']}" for e in errs[:3]), "danger")
                return False
            config_api.save_env_values(self.controller.project_dir, updates=updates)
        except (OSError, ValueError, KeyError) as exc:
            self.toastEmitted.emit(f"切换翻译引擎失败：{exc}", "danger")
            return False

        cur_h = dict(self._health_info.get("harness") or {})
        cur_h.update({
            "backend": next_backend,
            "provider": next_provider,
            "engineKey": key,
            "status": "探测中",
            "tone": "neutral",
            "dot": "neutral",
            "detail": f"已切换到 {labels[key]}，正在重新探测环境…",
            "help": _harness_help_meta(key),
        })
        self._health_info = {**self._health_info, "harness": cur_h}
        self.healthChanged.emit()
        self.toastEmitted.emit(f"已切换翻译引擎：{labels[key]}", "ok")
        if next_backend == "api":
            self._api_models_provider = ""
            target_prov = str(cur_h.get("apiProvider") or "").strip()
            if target_prov and os.environ.get("QT_QPA_PLATFORM", "").strip().lower() != "offscreen":
                self.refreshProviderModels(target_prov, False)
        self.controller.refresh_health()
        return True

    @Slot(str)
    def openExternalUrl(self, url: str) -> None:  # noqa: N802
        clean = (url or "").strip()
        if not clean.startswith(("https://", "http://")):
            return
        QDesktopServices.openUrl(QUrl(clean))

    @Slot(str)
    def installHarnessCli(self, provider: str) -> None:  # noqa: N802
        prov = (provider or "").strip().lower()
        pkg_map = {
            "codex": ("@openai/codex", "OpenAI Codex CLI"),
            "deepseek": ("@deepseek-ai/dsh", "DeepSeek Harness CLI"),
        }
        if prov not in pkg_map:
            self.toastEmitted.emit("该 CLI 需从官方页面下载安装，请点击「打开官网下载」", "info")
            return
        if self._cli_installing:
            self.toastEmitted.emit("正在安装 CLI，请稍候…", "info")
            return
        npm_bin = shutil.which("npm.cmd" if os.name == "nt" else "npm") or shutil.which("npm")
        if not npm_bin:
            self.toastEmitted.emit("未检测到 npm（Node.js），请先安装 Node.js 或点击「打开官网」查看步骤", "warn")
            return
        pkg, label = pkg_map[prov]
        self._cli_installing = True
        self._cli_install_status = f"正在通过 npm 安装 {pkg}…"
        self.cliInstallChanged.emit()
        self.toastEmitted.emit(f"开始安装 {label}（{pkg}）…", "info")

        def _install_worker() -> tuple[bool, str]:
            kwargs: dict[str, Any] = {}
            if os.name == "nt":
                kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
            res = subprocess.run(
                [npm_bin, "install", "-g", pkg],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=240.0,
                check=False,
                **kwargs,
            )
            if res.returncode == 0:
                return True, f"{label} 安装成功"
            tail = (res.stderr or res.stdout or "").strip().splitlines()
            err_line = tail[-1][:140] if tail else f"退出码 {res.returncode}"
            return False, f"安装失败：{err_line}"

        def _done(result: tuple[bool, str]) -> None:
            ok, msg = result
            self._cli_installing = False
            self._cli_install_status = msg
            self.cliInstallChanged.emit()
            self.toastEmitted.emit(msg, "ok" if ok else "danger")
            if ok:
                self.controller.refresh_health()

        def _err(err_msg: str) -> None:
            self._cli_installing = False
            self._cli_install_status = f"安装异常：{err_msg}"
            self.cliInstallChanged.emit()
            self.toastEmitted.emit(f"安装异常：{err_msg}", "danger")

        run_in_background(self, _install_worker, on_success=_done, on_error=_err)

    @Slot(str, result=bool)
    def switchApiProvider(self, provider_name: str) -> bool:  # noqa: N802
        provider = (provider_name or "").strip()
        if not provider:
            self.toastEmitted.emit("请选择有效的 API 厂商", "danger")
            return False
        updates = {"TRANSLATE_PROVIDER": provider, "TRANSLATE_MODEL": ""}
        try:
            errs = config_api.validate_env_updates(updates)
            if errs:
                self.toastEmitted.emit("切换失败：" + "；".join(f"{e['key']}: {e['message']}" for e in errs[:3]), "danger")
                return False
            config_api.save_env_values(self.controller.project_dir, updates=updates)
        except (OSError, ValueError, KeyError) as exc:
            self.toastEmitted.emit(f"切换 API 厂商失败：{exc}", "danger")
            return False

        cur_h = dict(self._health_info.get("harness") or {})
        cur_h.update({
            "apiProvider": provider,
            "status": "探测中",
            "tone": "neutral",
            "dot": "neutral",
        })
        self._health_info = {**self._health_info, "harness": cur_h}
        self.healthChanged.emit()
        self._api_models_provider = ""
        self._api_models_list = []
        self._api_models_source = ""
        self._api_models_source_label = ""
        self._api_models_detail = f"正在从 {provider} 读取最新模型列表…"
        self.apiModelsChanged.emit()
        self.toastEmitted.emit(f"已切换直连 API 厂商：{provider}", "ok")
        if os.environ.get("QT_QPA_PLATFORM", "").strip().lower() != "offscreen":
            self.refreshProviderModels(provider, False)
        self.controller.refresh_health()
        return True

    @Slot(str, bool)
    def refreshProviderModels(self, provider_name: str = "", force_refresh: bool = False) -> None:  # noqa: N802
        target = (provider_name or str((self._health_info.get("harness") or {}).get("apiProvider") or "")).strip()
        if not target:
            return
        self._api_models_seq += 1
        seq = self._api_models_seq
        self._api_models_loading = True
        self._api_models_provider = target
        self._api_models_detail = f"正在从 {target} 读取最新模型列表…"
        self.apiModelsChanged.emit()
        pdir = self.controller.project_dir

        def _done(res: dict[str, Any]) -> None:
            if seq != self._api_models_seq:
                return
            self._api_models_loading = False
            self._api_models_provider = str(res.get("provider") or target)
            self._api_models_list = list(res.get("models") or [])
            self._api_models_source = str(res.get("source") or "local")
            self._api_models_source_label = str(res.get("source_label") or "本地配置")
            self._api_models_detail = str(res.get("detail") or "")
            self.apiModelsChanged.emit()
            if force_refresh:
                tone = "ok" if res.get("ok") else "warn"
                self.toastEmitted.emit(
                    f"{self._api_models_provider} 已更新 {len(self._api_models_list)} 个模型（{self._api_models_source_label}）",
                    tone,
                )

        def _err(err_msg: str) -> None:
            if seq != self._api_models_seq:
                return
            self._api_models_loading = False
            self._api_models_source = "local"
            self._api_models_source_label = "本地配置"
            self._api_models_detail = f"模型列表拉取失败：{err_msg}"
            self.apiModelsChanged.emit()
            if force_refresh:
                self.toastEmitted.emit(f"刷新模型列表失败：{err_msg}", "warn")

        run_in_background(
            self,
            lambda: config_api.fetch_provider_models(pdir, target, force_refresh=bool(force_refresh)),
            on_success=_done,
            on_error=_err,
        )

    @Slot(str, str, int, result=bool)
    def switchApiModel(self, provider_name: str, model_id: str, context_length: int = 0) -> bool:  # noqa: N802
        model = (model_id or "").strip()
        if not model:
            self.toastEmitted.emit("请输入或选择有效的模型名称", "danger")
            return False
        provider = (provider_name or str((self._health_info.get("harness") or {}).get("apiProvider") or "")).strip()
        updates: dict[str, str] = {"TRANSLATE_MODEL": model}
        if provider:
            updates["TRANSLATE_PROVIDER"] = provider
        try:
            errs = config_api.validate_env_updates(updates)
            if errs:
                self.toastEmitted.emit("切换失败：" + "；".join(f"{e['key']}: {e['message']}" for e in errs[:3]), "danger")
                return False
            config_api.save_env_values(self.controller.project_dir, updates=updates)
        except (OSError, ValueError, KeyError) as exc:
            self.toastEmitted.emit(f"切换模型失败：{exc}", "danger")
            return False

        if context_length > 0 and provider:
            providers_path = self.controller.project_dir / "providers.json"
            if providers_path.is_file():
                try:
                    bundle = config_api.load_providers(self.controller.project_dir)
                    user_provs = bundle.get("providers") if isinstance(bundle.get("providers"), dict) else {}
                    example_provs = bundle.get("example") if isinstance(bundle.get("example"), dict) else {}
                    pcfg = user_provs.get(provider)
                    if isinstance(pcfg, dict):
                        persist_limit(providers_path, provider, pcfg, example_provs.get(provider), model, int(context_length))
                except (OSError, ValueError, KeyError, TimeoutError) as exc:
                    logger.debug("Skipping context length cache for %s/%s: %s", provider, model, exc)

        if all(str(item.get("value") or "") != model for item in self._api_models_list):
            self._api_models_list = [
                *self._api_models_list,
                {"id": model, "value": model, "label": f"{model} · 自定义", "context_length": int(context_length) if context_length > 0 else 0},
            ]
            self.apiModelsChanged.emit()

        cur_h = dict(self._health_info.get("harness") or {})
        cur_h["apiModel"] = model
        if provider:
            cur_h["apiProvider"] = provider
        prov_label = f"{provider}/{model}" if provider else model
        cur_h["detail"] = f"模式：LLM API 直连 · 当前 {prov_label} · Harness 备选 {cur_h.get('provider') or 'antigravity'}"
        self._health_info = {**self._health_info, "harness": cur_h}
        self.healthChanged.emit()
        self.toastEmitted.emit(f"已切换翻译模型：{prov_label}", "ok")
        self.controller.refresh_health()
        return True

    @Slot(result="QVariantMap")
    def loadCommonEnv(self) -> dict[str, Any]:  # noqa: N802
        try:
            data = config_api.load_env_schema_and_values(self.controller.project_dir)
            return dict(data.get("values") or {})
        except (OSError, ValueError) as exc:
            self.toastEmitted.emit(f"加载 .env 失败：{exc}", "danger")
            return {}

    @Slot(str, result=bool)
    def saveCommonEnv(self, updates_json: str) -> bool:  # noqa: N802
        try:
            updates = {str(k): str(v) for k, v in json.loads(updates_json or "{}").items()}
            errs = config_api.validate_env_updates(updates)
            if errs:
                self.toastEmitted.emit("校验失败：" + "；".join(f"{e['key']}: {e['message']}" for e in errs[:4]), "danger")
                return False
            config_api.save_env_values(self.controller.project_dir, updates=updates)
            self.toastEmitted.emit("已保存常用设置并刷新引擎状态", "ok")
            self.controller.refresh_health()
            return True
        except (OSError, ValueError, KeyError) as exc:
            self.toastEmitted.emit(f"保存失败：{exc}", "danger")
            return False

    @Slot(result="QVariantMap")
    def loadFullEnv(self) -> dict[str, Any]:  # noqa: N802
        try:
            data = config_api.load_env_schema_and_values(self.controller.project_dir)
            return {
                "groups": data.get("groups") or [],
                "values": data.get("values") or {},
                "raw_text": str(data.get("raw_text") or ""),
            }
        except (OSError, ValueError) as exc:
            self.toastEmitted.emit(f"加载 .env 失败：{exc}", "danger")
            return {"groups": [], "values": {}, "raw_text": ""}

    @Slot(str, result=bool)
    def saveFullEnv(self, updates_json: str) -> bool:  # noqa: N802
        try:
            updates = {str(k): str(v) for k, v in json.loads(updates_json or "{}").items()}
            errs = config_api.validate_env_updates(updates)
            if errs:
                self.toastEmitted.emit("校验失败：" + "；".join(f"{e['key']}: {e['message']}" for e in errs[:4]), "danger")
                return False
            config_api.save_env_values(self.controller.project_dir, updates=updates)
            self._api_models_provider = ""
            self.toastEmitted.emit("已保存 .env 并刷新环境探测", "ok")
            self.controller.refresh_health()
            return True
        except (OSError, ValueError, KeyError) as exc:
            self.toastEmitted.emit(f"保存 .env 失败：{exc}", "danger")
            return False

    @Slot(str, result=bool)
    def saveRawEnv(self, raw_text: str) -> bool:  # noqa: N802
        try:
            config_api.save_env_values(self.controller.project_dir, raw_text=raw_text)
            self._api_models_provider = ""
            self.toastEmitted.emit("已保存原始 .env 并刷新环境探测", "ok")
            self.controller.refresh_health()
            return True
        except (OSError, ValueError) as exc:
            self.toastEmitted.emit(f"保存失败：{exc}", "danger")
            return False

    @Slot(result=bool)
    def syncMissingEnv(self) -> bool:  # noqa: N802
        try:
            config_api.sync_missing_env_keys(self.controller.project_dir)
            self.toastEmitted.emit("已补齐缺失的默认 .env 键", "ok")
            return True
        except (OSError, ValueError) as exc:
            self.toastEmitted.emit(f"补齐失败：{exc}", "danger")
            return False

    @Slot(result="QVariantList")
    def listConfigFiles(self) -> list[dict[str, Any]]:  # noqa: N802
        return config_api.list_config_files(self.controller.project_dir, self.controller.workspace_dir)

    @Slot(str, result="QVariantMap")
    def readConfigFile(self, key: str) -> dict[str, Any]:  # noqa: N802
        try:
            return config_api.read_config_file(self.controller.project_dir, self.controller.workspace_dir, key)
        except (OSError, ValueError, KeyError) as exc:
            self.toastEmitted.emit(f"读取失败：{exc}", "danger")
            return {}

    @Slot(str, str, result=bool)
    def saveConfigFile(self, key: str, content: str) -> bool:  # noqa: N802
        try:
            res = config_api.write_config_file(self.controller.project_dir, self.controller.workspace_dir, key, content)
            self.toastEmitted.emit(f"已保存 {res['filename']}", "ok")
            if key == "template_ass":
                self.loadAssTemplate()
            if key in {"providers", "cookies"}:
                if key == "providers":
                    self._api_models_provider = ""
                self.controller.refresh_health()
            return True
        except (OSError, ValueError, KeyError) as exc:
            self.toastEmitted.emit(f"保存失败：{exc}", "danger")
            return False

    @Slot(str, result="QVariantMap")
    def resetConfigFile(self, key: str) -> dict[str, Any]:  # noqa: N802
        try:
            res = config_api.reset_config_file(self.controller.project_dir, self.controller.workspace_dir, key)
            self.toastEmitted.emit(f"已恢复 {res['filename']} 默认模板", "info")
            if key == "template_ass":
                self.loadAssTemplate()
            return res
        except (OSError, ValueError, KeyError) as exc:
            self.toastEmitted.emit(f"重置失败：{exc}", "danger")
            return {}

    @Slot(str)
    def openPathInExplorer(self, raw_path: str) -> None:  # noqa: N802
        if not raw_path:
            return
        p = Path(raw_path)
        target = p if p.is_dir() else p.parent
        try:
            workspace_api.open_in_file_manager(target)
        except (OSError, ValueError, RuntimeError) as exc:
            self.toastEmitted.emit(f"打开目录失败：{exc}", "danger")
