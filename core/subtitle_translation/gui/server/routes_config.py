"""Environment health, .env, providers, live model discovery, ASS studio, tools, and settings routes."""

from __future__ import annotations

import logging
import subprocess
import threading
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from ... import __version__
from .. import config_api, harness_account, harness_installer, model_discovery, tool_updater
from ..ass_style_parser import (
    ASS_STYLE_PRESETS,
    apply_preset_to_document,
    ass_color_to_rgba,
    parse_ass_template,
    rgba_to_ass_color,
    serialize_ass_template,
)
from ..maintenance import collect_app_info, export_diagnostics_bundle, reset_ui_settings
from . import schemas
from .path_guard import validate_local_file
from .state import ServerState

router = APIRouter(tags=["config"])
logger = logging.getLogger(__name__)
_TOOL_UPDATE_LOCK = threading.Lock()
_ACTIVE_TOOL_UPDATES: set[str] = set()


class SaveEnvPayload(BaseModel):
    updates: dict[str, str] | None = None
    raw_text: str | None = None
    store_secrets_in_keychain: bool = False


class SaveProvidersPayload(BaseModel):
    providers: dict[str, Any]


class TestProviderPayload(BaseModel):
    api_key: str = ""


class SaveConfigFilePayload(BaseModel):
    content: str


class SaveAssStylePayload(BaseModel):
    target: str = "__bilingual__"
    changes: dict[str, Any] = Field(default_factory=dict)


class ApplyAssPresetPayload(BaseModel):
    preset_id: str


class ProxyTestPayload(BaseModel):
    proxy_url: str = ""
    enabled: bool = True


class CookiesTestPayload(BaseModel):
    mode: str = "auto"
    browser: str = "chrome"
    cookies_file: str = ""


class ToolUpdatePayload(BaseModel):
    force_standalone: bool = False


class UpdateSettingsPayload(BaseModel):
    patch: dict[str, Any] = Field(default_factory=dict)


class HarnessAuthPayload(BaseModel):
    action: Literal["login", "logout", "switch"]
    no_browser: bool = False


class HarnessAuthCodePayload(BaseModel):
    code: str


def _state(request: Request) -> ServerState:
    return request.app.state.server_state


def _rgba_to_hex(r: int, g: int, b: int) -> str:
    return f"#{r:02x}{g:02x}{b:02x}"


def _hex_to_rgb(raw: str) -> tuple[int, int, int]:
    clean = raw.strip().lstrip("#")
    if len(clean) == 3:
        clean = "".join(c * 2 for c in clean)
    if len(clean) != 6:
        return (255, 255, 255)
    try:
        return (int(clean[0:2], 16), int(clean[2:4], 16), int(clean[4:6], 16))
    except ValueError:
        return (255, 255, 255)


def _serialize_ass_state(raw_text: str, target: str = "__bilingual__") -> dict[str, Any]:
    doc = parse_ass_template(raw_text)
    styles = doc.styles
    targets = [{"key": "__bilingual__", "label": "双语主样式联动 (bi-zh + bi-en)"}]
    for name in styles:
        targets.append({"key": name, "label": f"单独样式：{name}"})
    zh_st = styles.get("bi-zh") or styles.get("zh") or next(iter(styles.values()))
    en_st = styles.get("bi-en") or styles.get("en") or zh_st
    cur = zh_st if target == "__bilingual__" else styles.get(target, zh_st)

    pr, pg, pb, _ = ass_color_to_rgba(cur.primary_colour)
    epr, epg, epb, _ = ass_color_to_rgba(en_st.primary_colour)
    or_, og, ob, _ = ass_color_to_rgba(cur.outline_colour)
    br, bg, bb, ba = ass_color_to_rgba(cur.back_colour)

    gap = max(0, int(zh_st.margin_v - en_st.margin_v)) if target == "__bilingual__" else 0
    bottom_v = int(en_st.margin_v) if target == "__bilingual__" else int(cur.margin_v)

    return {
        "loaded": True,
        "target": target,
        "targets": targets,
        "bilingual": target == "__bilingual__",
        "fontname": cur.fontname,
        "zhSize": int(round(zh_st.fontsize if target == "__bilingual__" else cur.fontsize)),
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
        "presets": [{"id": p["id"], "name": p["name"], "desc": p.get("desc", "")} for p in ASS_STYLE_PRESETS],
    }


# ── Environment Health ────────────────────────────────────────────────────────


@router.get("/api/health/env", response_model=schemas.EnvHealthResponse)
def get_env_health(request: Request) -> dict[str, Any]:
    st = _state(request)
    if not st.health_snapshot and not st.health_loading:
        st.trigger_health_refresh()
    return {"loading": st.health_loading, "data": st.health_snapshot}


@router.post("/api/health/env/refresh", response_model=schemas.EnvHealthRefreshResponse)
def refresh_env_health(request: Request) -> dict[str, Any]:
    st = _state(request)
    st.invalidate_caches("env_health")
    started = st.trigger_health_refresh(silent=False)
    return {"started": started, "loading": st.health_loading}


# ── .env Configuration ────────────────────────────────────────────────────────


@router.get("/api/config/env", response_model=schemas.EnvConfigResponse)
def get_env_config(request: Request) -> dict[str, Any]:
    st = _state(request)
    return config_api.load_env_schema_and_values(st.project_dir)


@router.put("/api/config/env", response_model=schemas.EnvConfigResponse)
def save_env_config(payload: SaveEnvPayload, request: Request) -> dict[str, Any]:
    st = _state(request)
    if payload.updates is not None:
        errors = config_api.validate_env_updates(payload.updates)
        if errors:
            raise HTTPException(status_code=422, detail={"errors": errors})
    try:
        res = config_api.save_env_values(
            st.project_dir,
            updates=payload.updates,
            raw_text=payload.raw_text,
            store_secrets_in_keychain=payload.store_secrets_in_keychain,
        )
        st.invalidate_caches("env_health", "local_tools")
        return res
    except (ValueError, OSError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except (RuntimeError, subprocess.SubprocessError) as exc:
        msg = str(exc)
        if isinstance(exc, RuntimeError) and "不支持系统密钥库" in msg:
            raise HTTPException(status_code=503, detail="当前环境不支持系统密钥库") from None
        if isinstance(exc, RuntimeError) and msg.startswith("写入系统密钥库失败"):
            raise HTTPException(status_code=500, detail=msg) from None
        raise HTTPException(status_code=500, detail=f"写入系统密钥库失败 ({type(exc).__name__})") from None


@router.post("/api/config/env/sync", response_model=schemas.EnvConfigResponse)
def sync_missing_env(request: Request) -> dict[str, Any]:
    st = _state(request)
    try:
        return config_api.sync_missing_env_keys(st.project_dir)
    except OSError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.post("/api/config/secrets/migrate", response_model=schemas.MigrateSecretsResponse)
def migrate_secrets_to_keychain(request: Request) -> dict[str, Any]:
    st = _state(request)
    try:
        res = config_api.migrate_plaintext_secrets_to_keychain(st.project_dir)
        st.invalidate_caches("env_health", "local_tools")
        return res
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"更新 .env 失败 ({type(exc).__name__})") from exc


# ── Providers & Live Model Discovery ──────────────────────────────────────────


@router.get("/api/config/providers")
def get_providers(request: Request) -> dict[str, Any]:
    st = _state(request)
    return config_api.load_providers(st.project_dir)


@router.put("/api/config/providers")
def put_providers(payload: SaveProvidersPayload, request: Request) -> dict[str, Any]:
    st = _state(request)
    try:
        config_api.validate_providers(payload.providers)
        return config_api.save_providers(st.project_dir, payload.providers)
    except (ValueError, OSError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/api/config/providers/{provider_name}/models")
def discover_provider_models(
    provider_name: str,
    request: Request,
    refresh: bool = Query(default=False),
) -> dict[str, Any]:
    st = _state(request)
    return model_discovery.fetch_provider_models(
        st.project_dir,
        provider_name,
        force_refresh=refresh,
    )


@router.post("/api/config/providers/{provider_name}/test", response_model=schemas.ProviderTestResponseModel)
def test_provider_connection(
    provider_name: str,
    payload: TestProviderPayload,
    request: Request,
) -> dict[str, Any]:
    st = _state(request)
    return model_discovery.test_provider_connection(
        st.project_dir,
        provider_name,
        api_key_override=payload.api_key,
    )


# ── Prompt & Config Files ─────────────────────────────────────────────────────


@router.get("/api/config/files")
def list_cfg_files(request: Request) -> dict[str, Any]:
    st = _state(request)
    return {"files": config_api.list_config_files(st.project_dir, st.workspace_dir)}


@router.get("/api/config/files/{key}")
def read_cfg_file(key: str, request: Request) -> dict[str, Any]:
    st = _state(request)
    try:
        return config_api.read_config_file(st.project_dir, st.workspace_dir, key)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"Unknown config file key: {key}") from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.put("/api/config/files/{key}")
def write_cfg_file(key: str, payload: SaveConfigFilePayload, request: Request) -> dict[str, Any]:
    st = _state(request)
    try:
        return config_api.write_config_file(st.project_dir, st.workspace_dir, key, payload.content)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"Unknown config file key: {key}") from exc
    except (ValueError, OSError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/api/config/files/{key}/reset")
def reset_cfg_file(key: str, request: Request) -> dict[str, Any]:
    st = _state(request)
    try:
        return config_api.reset_config_file(st.project_dir, st.workspace_dir, key)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"Unknown config file key: {key}") from exc
    except (ValueError, OSError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# ── ASS Style Studio ──────────────────────────────────────────────────────────


@router.get("/api/config/ass")
def get_ass_style(request: Request, target: str = Query(default="__bilingual__")) -> dict[str, Any]:
    st = _state(request)
    try:
        meta = config_api.read_config_file(st.project_dir, st.workspace_dir, "template_ass")
        raw = str(meta.get("content") or meta.get("example_content") or "")
        return _serialize_ass_state(raw, target=target)
    except (OSError, ValueError, KeyError) as exc:
        raise HTTPException(status_code=400, detail=f"解析 template.ass 失败: {exc}") from exc


@router.put("/api/config/ass")
def save_ass_style(payload: SaveAssStylePayload, request: Request) -> dict[str, Any]:
    st = _state(request)
    try:
        meta = config_api.read_config_file(st.project_dir, st.workspace_dir, "template_ass")
        raw = str(meta.get("content") or meta.get("example_content") or "")
        doc = parse_ass_template(raw)
        styles = doc.styles
        target = payload.target or "__bilingual__"
        chg = payload.changes

        if target == "__bilingual__":
            zh_targets = [styles[k] for k in ("bi-zh", "zh") if k in styles]
            en_targets = [styles[k] for k in ("bi-en", "en") if k in styles]
            all_targets = zh_targets + en_targets
        else:
            sel = styles.get(target)
            all_targets = [sel] if sel else []
            zh_targets = all_targets
            en_targets = []

        for item in all_targets:
            if "fontname" in chg and str(chg["fontname"]).strip():
                item.fontname = str(chg["fontname"]).strip()
            if "bold" in chg:
                item.bold = bool(chg["bold"])
            if "italic" in chg:
                item.italic = bool(chg["italic"])
            if "outline" in chg:
                item.outline = max(0.0, float(chg["outline"]))
            if "shadow" in chg:
                item.shadow = max(0.0, float(chg["shadow"]))
            if "borderStyle" in chg:
                item.border_style = int(chg["borderStyle"])
            if "alignment" in chg:
                item.alignment = int(chg["alignment"])
            if "outlineHex" in chg:
                _, _, _, oa = ass_color_to_rgba(item.outline_colour)
                r, g, b = _hex_to_rgb(str(chg["outlineHex"]))
                item.outline_colour = rgba_to_ass_color(r, g, b, oa)
            if "backHex" in chg or "backAlpha" in chg:
                br, bg, bb, ba = ass_color_to_rgba(item.back_colour)
                if "backHex" in chg:
                    br, bg, bb = _hex_to_rgb(str(chg["backHex"]))
                if "backAlpha" in chg:
                    ba = max(0, min(255, int(chg["backAlpha"])))
                item.back_colour = rgba_to_ass_color(br, bg, bb, ba)
            doc.mark_dirty(item.name)

        for item in zh_targets:
            if "zhSize" in chg:
                item.fontsize = max(12.0, float(chg["zhSize"]))
            if "primaryHex" in chg:
                _, _, _, pa = ass_color_to_rgba(item.primary_colour)
                r, g, b = _hex_to_rgb(str(chg["primaryHex"]))
                item.primary_colour = rgba_to_ass_color(r, g, b, pa)
            doc.mark_dirty(item.name)

        for item in en_targets:
            if "enSize" in chg:
                item.fontsize = max(10.0, float(chg["enSize"]))
            if "enPrimaryHex" in chg:
                _, _, _, epa = ass_color_to_rgba(item.primary_colour)
                r, g, b = _hex_to_rgb(str(chg["enPrimaryHex"]))
                item.primary_colour = rgba_to_ass_color(r, g, b, epa)
            doc.mark_dirty(item.name)

        if "marginV" in chg or "lineGap" in chg:
            if target == "__bilingual__" and zh_targets and en_targets:
                base_v = int(chg.get("marginV", en_targets[0].margin_v))
                gap = max(0, int(chg.get("lineGap", max(0, zh_targets[0].margin_v - en_targets[0].margin_v))))
                for item in en_targets:
                    item.margin_v = max(0, base_v)
                    doc.mark_dirty(item.name)
                for item in zh_targets:
                    item.margin_v = max(0, base_v + gap)
                    doc.mark_dirty(item.name)
            elif "marginV" in chg:
                for item in all_targets:
                    item.margin_v = max(0, int(chg["marginV"]))
                    doc.mark_dirty(item.name)

        serialized = serialize_ass_template(doc)
        config_api.write_config_file(st.project_dir, st.workspace_dir, "template_ass", serialized)
        return _serialize_ass_state(serialized, target=target)
    except (OSError, ValueError, KeyError) as exc:
        raise HTTPException(status_code=400, detail=f"保存 template.ass 失败: {exc}") from exc


@router.post("/api/config/ass/preset")
def apply_ass_preset(payload: ApplyAssPresetPayload, request: Request) -> dict[str, Any]:
    st = _state(request)
    preset = next((p for p in ASS_STYLE_PRESETS if p["id"] == payload.preset_id), None)
    if not preset:
        raise HTTPException(status_code=404, detail=f"未知样式预设: {payload.preset_id}")
    meta = config_api.read_config_file(st.project_dir, st.workspace_dir, "template_ass")
    raw = str(meta.get("content") or meta.get("example_content") or "")
    doc = parse_ass_template(raw)
    apply_preset_to_document(doc, preset)
    serialized = serialize_ass_template(doc)
    config_api.write_config_file(st.project_dir, st.workspace_dir, "template_ass", serialized)
    return _serialize_ass_state(serialized, target="__bilingual__")


@router.post("/api/config/ass/reset")
def reset_ass_style(request: Request) -> dict[str, Any]:
    st = _state(request)
    res = config_api.reset_config_file(st.project_dir, st.workspace_dir, "template_ass")
    return _serialize_ass_state(str(res.get("content") or ""), target="__bilingual__")


# ── Harness CLI Account & Quota Management ────────────────────────────────────


def _has_active_running_job(st: ServerState) -> bool:
    return any(str(job.get("status") or "").lower() in {"running", "stopping"} for job in st.job_manager.list_jobs())


@router.get("/api/harness/{provider}/account")
def get_harness_account(
    provider: str,
    request: Request,
    include_models: bool = Query(default=False),
    refresh: bool = Query(default=False),
) -> dict[str, Any]:
    st = _state(request)
    try:
        canonical = harness_account.normalize_harness_provider(provider)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="不支持的 Harness 提供商") from exc
    info = st.get_or_refresh_harness_account(
        canonical,
        include_models=include_models,
        force_refresh=refresh,
    )
    info["auth_session"] = st.harness_auth.get_session(canonical)
    return info


@router.post("/api/harness/{provider}/auth")
def trigger_harness_auth(provider: str, payload: HarnessAuthPayload, request: Request) -> dict[str, Any]:
    st = _state(request)
    try:
        canonical = harness_account.normalize_harness_provider(provider)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="不支持的 Harness 提供商") from exc

    if payload.action in {"logout", "switch"} and _has_active_running_job(st):
        raise HTTPException(
            status_code=409,
            detail="当前有运行中的任务，请等待任务完成或停止后再切换/退出 CLI 账号，以免中断当前翻译会话。",
        )

    if payload.action == "logout":
        try:
            account = st.harness_auth.logout(st.project_dir, st.workspace_dir, canonical)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="当前提供商不支持 CLI 退出或未检测到可执行文件") from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=500, detail="执行 CLI 退出登录失败，请稍后重试") from exc
        account["auth_session"] = st.harness_auth.get_session(canonical)
        st.invalidate_caches(f"harness_account:{canonical}", "env_health")
        st.broadcast({"type": "harness_account_updated", "provider": canonical, "account": account})
        st.trigger_health_refresh()
        return {"ok": True, "account": account}

    def _on_update(session_snap: dict[str, Any]) -> None:
        st.broadcast({"type": "harness_auth_session", "provider": canonical, "session": session_snap})

    def _on_complete(done_provider: str, session_snap: dict[str, Any]) -> None:
        st.invalidate_caches(f"harness_account:{done_provider}", "env_health")
        refreshed = st.get_or_refresh_harness_account(
            done_provider,
            include_models=True,
            force_refresh=True,
        )
        refreshed["auth_session"] = session_snap
        st.broadcast(
            {
                "type": "harness_account_updated",
                "provider": done_provider,
                "account": refreshed,
                "session": session_snap,
            }
        )
        st.trigger_health_refresh()

    try:
        session = st.harness_auth.start_login(
            st.project_dir,
            st.workspace_dir,
            canonical,
            switch=(payload.action == "switch"),
            no_browser=payload.no_browser,
            on_update=_on_update,
            on_complete=_on_complete,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="当前提供商不支持浏览器登录或未检测到 CLI 可执行文件") from exc
    return {"ok": True, "session": session}


@router.post("/api/harness/{provider}/auth/code")
def submit_harness_auth_code(provider: str, payload: HarnessAuthCodePayload, request: Request) -> dict[str, Any]:
    st = _state(request)
    try:
        canonical = harness_account.normalize_harness_provider(provider)
        session = st.harness_auth.submit_code(canonical, payload.code)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="无效的授权码或当前没有等待授权码的登录会话") from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=500, detail="提交授权码失败，登录进程可能已关闭") from exc
    st.broadcast({"type": "harness_auth_session", "provider": canonical, "session": session})
    return {"ok": True, "session": session}


@router.post("/api/harness/{provider}/auth/cancel")
def cancel_harness_auth(provider: str, request: Request) -> dict[str, Any]:
    st = _state(request)
    try:
        canonical = harness_account.normalize_harness_provider(provider)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="不支持的 Harness 提供商") from exc
    session = st.harness_auth.cancel(canonical)
    if session is not None:
        st.broadcast({"type": "harness_auth_session", "provider": canonical, "session": session})
    return {"ok": True, "session": session}


@router.get("/api/harness/{provider}/install-guide")
def get_harness_install_guide(provider: str, request: Request) -> dict[str, Any]:
    st = _state(request)
    try:
        canonical = harness_account.normalize_harness_provider(provider)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="不支持的 Harness 提供商") from exc
    guide = harness_installer.inspect_harness_install_guide(st.project_dir, st.workspace_dir, canonical)
    guide["install_session"] = st.harness_installer.get_session(canonical)
    return guide


@router.post("/api/harness/{provider}/install")
def trigger_harness_install(provider: str, request: Request) -> dict[str, Any]:
    st = _state(request)
    try:
        canonical = harness_account.normalize_harness_provider(provider)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="不支持的 Harness 提供商") from exc

    if st.harness_installer.is_running(canonical):
        raise HTTPException(status_code=409, detail="该 Harness CLI 正在安装中，请稍候或先取消当前安装")

    def _on_update(session_snap: dict[str, Any]) -> None:
        st.broadcast({"type": "harness_install_session", "provider": canonical, "session": session_snap})

    def _on_complete(done_provider: str, session_snap: dict[str, Any]) -> None:
        st.invalidate_caches(f"harness_account:{done_provider}", "env_health")
        refreshed = st.get_or_refresh_harness_account(
            done_provider,
            include_models=(done_provider == "antigravity"),
            force_refresh=True,
        )
        refreshed["auth_session"] = st.harness_auth.get_session(done_provider)
        st.broadcast(
            {
                "type": "harness_install_done",
                "provider": done_provider,
                "session": session_snap,
                "account": refreshed,
            }
        )
        st.trigger_health_refresh()

    try:
        session = st.harness_installer.start_install(
            st.project_dir,
            st.workspace_dir,
            canonical,
            on_update=_on_update,
            on_complete=_on_complete,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="缺少必要的前置运行时，请先安装前置依赖或参考手动命令") from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail="该 Harness CLI 正在安装中，请稍候") from exc
    return {"ok": True, "session": session}


@router.post("/api/harness/{provider}/install/cancel")
def cancel_harness_install(provider: str, request: Request) -> dict[str, Any]:
    st = _state(request)
    try:
        canonical = harness_account.normalize_harness_provider(provider)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="不支持的 Harness 提供商") from exc
    session = st.harness_installer.cancel(canonical)
    if session is not None:
        st.broadcast({"type": "harness_install_session", "provider": canonical, "session": session})
    return {"ok": True, "session": session}


# ── Tool Updater & Proxy Tester ───────────────────────────────────────────────


@router.get("/api/tools")
def list_local_tools(request: Request, refresh: bool = Query(default=False)) -> dict[str, Any]:
    st = _state(request)
    return {"tools": st.get_or_refresh_local_tools(force_refresh=refresh)}


@router.post("/api/tools/check-updates")
def check_tool_updates(request: Request) -> dict[str, Any]:
    st = _state(request)
    st.invalidate_caches("local_tools")
    return {"tools": tool_updater.check_all_tool_updates(st.project_dir, st.workspace_dir)}


@router.post("/api/tools/proxy-test")
def test_proxy(payload: ProxyTestPayload) -> dict[str, Any]:
    return tool_updater.test_proxy_connectivity(payload.proxy_url, enabled=payload.enabled)


@router.post("/api/tools/cookies-test", response_model=schemas.CookiesTestResponseModel)
def test_cookies(payload: CookiesTestPayload, request: Request) -> dict[str, Any]:
    st = _state(request)
    norm_mode = (payload.mode or "auto").strip().lower()
    resolved_cookies_path: Path | None = None
    if norm_mode == "file" and (payload.cookies_file or "").strip():
        try:
            resolved_cookies_path = validate_local_file(
                payload.cookies_file, allowed_exts={".txt", ".cookies"}
            )
        except ValueError as exc:
            logger.warning("Rejected invalid cookies file path: %s", exc)
            return {
                "ok": False,
                "mode": "file",
                "browser": "",
                "cookie_count": 0,
                "youtube_cookie_count": 0,
                "error_code": "invalid_path",
                "summary": "Cookies 文件路径无效，请选择本机有效的 .txt 格式 Netscape Cookies 文件。",
                "hint": "请选择本机有效的 .txt 格式 Netscape Cookies 文件。",
            }
    return tool_updater.test_ytdlp_cookies(
        st.project_dir,
        st.workspace_dir,
        mode=norm_mode,
        browser=payload.browser,
        cookies_file="",
        resolved_cookies_path=resolved_cookies_path,
    )


@router.post("/api/tools/{tool_id}/update")
def trigger_tool_update(tool_id: str, payload: ToolUpdatePayload, request: Request) -> dict[str, Any]:
    st = _state(request)
    with _TOOL_UPDATE_LOCK:
        if tool_id in _ACTIVE_TOOL_UPDATES:
            raise HTTPException(status_code=409, detail=f"{tool_id} 正在更新中，请稍候")
        _ACTIVE_TOOL_UPDATES.add(tool_id)

    def _worker() -> None:
        st.broadcast({"type": "tool_update_progress", "tool_id": tool_id, "percent": 5, "message": f"开始更新 {tool_id}..."})

        def _on_prog(pct: int, msg: str) -> None:
            st.broadcast({"type": "tool_update_progress", "tool_id": tool_id, "percent": pct, "message": msg})

        try:
            result = tool_updater.update_or_install_tool(
                tool_id,
                st.project_dir,
                st.workspace_dir,
                force_standalone=payload.force_standalone,
                on_progress=_on_prog,
            )
            st.invalidate_caches("local_tools", "env_health")
            st.broadcast({"type": "tool_update_done", "tool_id": tool_id, "ok": True, "result": result})
        except (OSError, ValueError, RuntimeError) as exc:
            st.broadcast({"type": "tool_update_done", "tool_id": tool_id, "ok": False, "error": str(exc)})
        finally:
            with _TOOL_UPDATE_LOCK:
                _ACTIVE_TOOL_UPDATES.discard(tool_id)

    threading.Thread(target=_worker, name=f"v4-tool-update-{tool_id}", daemon=True).start()
    return {"started": True, "tool_id": tool_id}


# ── Desktop Settings & Maintenance ────────────────────────────────────────────


@router.get("/api/settings", response_model=schemas.DesktopSettingsModel)
def get_settings(request: Request) -> dict[str, Any]:
    return _state(request).settings_dict()


@router.put("/api/settings", response_model=schemas.DesktopSettingsModel)
def put_settings(payload: UpdateSettingsPayload, request: Request) -> dict[str, Any]:
    st = _state(request)
    try:
        return st.update_settings(payload.patch)
    except (ValueError, OSError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/api/settings/reset-ui", response_model=schemas.DesktopSettingsModel)
def reset_ui(request: Request) -> dict[str, Any]:
    st = _state(request)
    fresh = reset_ui_settings(keep_workspace=True, reset_appearance=True)
    return st.update_settings(
        {
            "theme": fresh.theme,
            "accent_preset": fresh.accent_preset,
            "surface_material": fresh.surface_material,
            "ui_font": fresh.ui_font,
            "mono_font": fresh.mono_font,
            "ui_zoom": fresh.ui_zoom,
            "nav_expanded": fresh.nav_expanded,
        }
    )


@router.get("/api/maintenance/info")
def get_app_info(request: Request) -> dict[str, Any]:
    st = _state(request)
    info = collect_app_info(st.project_dir, st.workspace_dir)
    commit = info.get("git_commit", "unknown")
    dirty = "*" if info.get("git_dirty") else ""
    commit_suffix = f" ({commit}{dirty})" if commit and commit != "unknown" else ""
    info["build_summary"] = (
        f"v{info.get('version', __version__)}{commit_suffix} · FastAPI · Python {info.get('python_version', '')}"
    )
    return info


@router.post("/api/maintenance/diagnostics", response_model=schemas.DiagnosticsExportResponse)
def export_diagnostics(request: Request) -> dict[str, Any]:
    st = _state(request)
    out = export_diagnostics_bundle(st.project_dir, st.workspace_dir)
    return {"path": str(out)}
