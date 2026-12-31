"""Workspace project scan, subtitle document CRUD, and artifact read/write routes."""

from __future__ import annotations

import logging
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from ...ass_baseline import AssConflictError
from .. import subtitle_exporter, workspace_api
from ..workspace_api import ConflictError
from . import schemas
from .path_guard import resolve_scoped_existing_path, resolve_scoped_writable_file
from .state import ServerState

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/workspace", tags=["workspace"])
_JSON_EXTS = frozenset({".json"})


class SaveSubtitlePayload(BaseModel):
    path: str
    expected_sha256: str
    segments_patch: list[dict[str, Any]] = Field(default_factory=list)
    reexport: bool = True
    ass_policy: Literal["protect", "overwrite", "save_new"] = "protect"
    overwrite_ass_sha256: str | None = None


class WriteArtifactPayload(BaseModel):
    path: str
    content: str
    expected_sha256: str | None = None


class OpenPathPayload(BaseModel):
    path: str


class ExportSubtitlePayload(BaseModel):
    path: str
    format: str = "vtt"
    bilingual: bool = True
    fps: str | None = None
    width: int | None = Field(default=None, gt=0, le=16384)
    height: int | None = Field(default=None, gt=0, le=16384)
    start_tc: str | None = None


def _state(request: Request) -> ServerState:
    return request.app.state.server_state


@router.get("/projects", response_model=schemas.ProjectListResponse)
def list_projects(
    request: Request,
    only_standard: bool = Query(default=True),
) -> dict[str, Any]:
    st = _state(request)
    try:
        return workspace_api.scan_projects(st.workspace_dir, only_standard=only_standard)
    except OSError as exc:
        logger.warning("Failed to scan workspace projects: %s", exc)
        raise HTTPException(status_code=500, detail="扫描工作区项目失败") from exc


@router.get("/subtitles", response_model=schemas.SubtitleDocumentModel)
def load_subtitles(request: Request, path: str = Query(...)) -> dict[str, Any]:
    st = _state(request)
    try:
        scoped = resolve_scoped_existing_path(
            path,
            (st.workspace_dir, st.project_dir),
            want_file=True,
            allowed_exts=_JSON_EXTS,
        )
        return workspace_api.load_subtitle_document(scoped, st.project_dir)
    except PermissionError as exc:
        logger.warning("Blocked out-of-scope subtitle load: %s", exc)
        raise HTTPException(status_code=403, detail="字幕文件路径不在工作区允许范围内") from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="字幕文件不存在") from exc
    except (ValueError, OSError) as exc:
        logger.warning("Failed to load subtitle document: %s", exc)
        raise HTTPException(status_code=400, detail="无法解析该字幕文件") from exc


@router.put("/subtitles", response_model=schemas.SubtitleDocumentModel)
def save_subtitles(payload: SaveSubtitlePayload, request: Request) -> Any:
    st = _state(request)
    patch_errors = workspace_api.validate_subtitle_patches(payload.segments_patch)
    if patch_errors:
        raise HTTPException(status_code=422, detail="；".join(patch_errors))
    try:
        scoped = resolve_scoped_existing_path(
            payload.path,
            (st.workspace_dir, st.project_dir),
            want_file=True,
            allowed_exts=_JSON_EXTS,
        )
        return workspace_api.save_subtitle_document(
            scoped,
            st.project_dir,
            payload.expected_sha256,
            payload.segments_patch,
            reexport=payload.reexport,
            ass_policy=payload.ass_policy,
            overwrite_ass_sha256=payload.overwrite_ass_sha256,
        )
    except PermissionError as exc:
        logger.warning("Blocked out-of-scope subtitle save: %s", exc)
        raise HTTPException(status_code=403, detail="字幕文件路径不在工作区允许范围内") from exc
    except AssConflictError as exc:
        return JSONResponse(
            status_code=409,
            content={
                "detail": exc.detail,
                "code": "ass_external_conflict",
                "ass_path": exc.ass_path,
                "ass_sha256": exc.ass_sha256,
                "conflicting_paths": exc.conflicting_paths,
                "reason": exc.reason,
            },
        )
    except ConflictError as exc:
        raise HTTPException(status_code=409, detail="字幕文件在编辑期间已被外部修改，请刷新后重试") from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="字幕文件不存在") from exc
    except (ValueError, OSError) as exc:
        logger.warning("Failed to save subtitle document: %s", exc)
        raise HTTPException(status_code=400, detail="保存字幕修改失败，请检查内容或时间轴格式") from exc


@router.post("/subtitles/export", response_model=schemas.ExportSubtitleResponse)
def export_subtitles(payload: ExportSubtitlePayload, request: Request) -> dict[str, Any]:
    st = _state(request)
    try:
        scoped = resolve_scoped_existing_path(
            payload.path,
            (st.workspace_dir, st.project_dir),
            want_file=True,
            allowed_exts=_JSON_EXTS,
        )
        from ...config import ProjectConfig

        cfg = ProjectConfig.load(st.project_dir, st.workspace_dir)
        return subtitle_exporter.export_subtitle_format(
            scoped,
            payload.format,
            bilingual=payload.bilingual,
            env=cfg.values,
            fps=payload.fps,
            width=payload.width,
            height=payload.height,
            start_tc=payload.start_tc,
        )
    except PermissionError as exc:
        logger.warning("Blocked out-of-scope subtitle export: %s", exc)
        raise HTTPException(status_code=403, detail="字幕文件路径不在工作区允许范围内") from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="字幕文件不存在") from exc
    except (ValueError, OSError) as exc:
        logger.warning("Failed to export subtitle format: %s", exc)
        raise HTTPException(status_code=400, detail=f"导出字幕失败: {exc}") from exc


@router.get("/scenes", response_model=schemas.SceneCutsResponse)
def get_scene_cuts(request: Request, path: str = Query(...)) -> dict[str, Any]:
    st = _state(request)
    try:
        scoped = resolve_scoped_existing_path(path, (st.workspace_dir, st.project_dir))
        return subtitle_exporter.load_scene_cuts_for_project(scoped)
    except PermissionError as exc:
        logger.warning("Blocked out-of-scope scene cuts lookup: %s", exc)
        raise HTTPException(status_code=403, detail="项目路径不在工作区允许范围内") from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="路径不存在") from exc


@router.get("/artifact", response_model=schemas.ArtifactDocumentModel)
def get_artifact(request: Request, path: str = Query(...)) -> dict[str, Any]:
    st = _state(request)
    try:
        scoped = resolve_scoped_existing_path(path, (st.workspace_dir, st.project_dir), want_file=True)
        return workspace_api.read_artifact(scoped)
    except PermissionError as exc:
        logger.warning("Blocked artifact read: %s", exc)
        raise HTTPException(status_code=403, detail="不允许访问该文件或路径超出工作区范围") from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="文件不存在") from exc
    except (ValueError, OSError) as exc:
        logger.warning("Failed to read artifact: %s", exc)
        raise HTTPException(status_code=400, detail="读取附属文件失败") from exc


@router.put("/artifact", response_model=schemas.ArtifactDocumentModel)
def put_artifact(payload: WriteArtifactPayload, request: Request) -> dict[str, Any]:
    st = _state(request)
    try:
        scoped = resolve_scoped_writable_file(payload.path, (st.workspace_dir, st.project_dir))
        return workspace_api.write_artifact(
            scoped,
            payload.content,
            expected_sha256=payload.expected_sha256,
        )
    except PermissionError as exc:
        logger.warning("Blocked artifact write: %s", exc)
        raise HTTPException(status_code=403, detail="该产物为只读或路径超出工作区范围") from exc
    except ConflictError as exc:
        raise HTTPException(status_code=409, detail="文件在编辑期间已被外部修改，请重新加载后再保存") from exc
    except (ValueError, OSError) as exc:
        logger.warning("Failed to write artifact: %s", exc)
        raise HTTPException(status_code=400, detail="保存附属文件失败") from exc


@router.post("/open-path", response_model=schemas.OkResponse)
def open_in_explorer(payload: OpenPathPayload, request: Request) -> dict[str, Any]:
    st = _state(request)
    try:
        target = resolve_scoped_existing_path(payload.path, (st.workspace_dir, st.project_dir))
    except PermissionError as exc:
        logger.warning("Blocked out-of-scope open-path request: %s", exc)
        raise HTTPException(status_code=404, detail="路径不存在或超出工作区允许范围") from exc
    try:
        workspace_api.open_in_file_manager(target)
        return {"ok": True}
    except OSError as exc:
        logger.warning("Failed to open path in file manager: %s", exc)
        raise HTTPException(status_code=500, detail="无法打开文件管理器") from exc
