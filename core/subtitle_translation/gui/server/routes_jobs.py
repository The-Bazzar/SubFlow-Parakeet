"""Job queue, stage plan preview, and log retrieval routes."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from .. import jobs as jobs_api
from . import schemas
from .state import ServerState

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/jobs", tags=["jobs"])


class SubmitJobPayload(BaseModel):
    command: str = "pipeline"
    params: dict[str, Any] = Field(default_factory=dict)
    env_overrides: dict[str, Any] = Field(default_factory=dict)


class PreviewStagePayload(BaseModel):
    command: str = "pipeline"
    params: dict[str, Any] = Field(default_factory=dict)
    env_overrides: dict[str, Any] = Field(default_factory=dict)


class StopJobPayload(BaseModel):
    mode: str = "graceful"


def _state(request: Request) -> ServerState:
    return request.app.state.server_state


@router.get("", response_model=schemas.JobListResponse)
def list_jobs(request: Request) -> dict[str, Any]:
    st = _state(request)
    items = st.job_manager.list_jobs()
    progress: dict[str, Any] = {}
    for item in items:
        jid = str(item.get("id") or "")
        if jid:
            p = st.job_manager.get_job_progress(jid)
            if p is not None:
                progress[jid] = p
    return {"jobs": items, "progress": progress}


@router.get("/telemetry", response_model=schemas.TelemetrySummaryResponse)
def get_telemetry(
    request: Request,
    limit: int = Query(default=100, ge=1, le=500),
) -> dict[str, Any]:
    st = _state(request)
    return st.job_manager.get_telemetry_summary(limit_jobs=limit)


@router.post("/preview", response_model=schemas.JobPreviewResponse)
def preview_stages(payload: PreviewStagePayload, request: Request) -> dict[str, Any]:
    st = _state(request)
    try:
        return jobs_api.preview_stage_plan(
            st.project_dir,
            st.workspace_dir,
            payload.command,
            payload.params,
            payload.env_overrides,
        )
    except (ValueError, KeyError) as exc:
        logger.warning("Invalid stage preview request: %s", exc)
        raise HTTPException(status_code=400, detail="任务阶段预览参数无效") from exc


@router.post("", response_model=schemas.JobSubmitResponse)
def submit_job(payload: SubmitJobPayload, request: Request) -> dict[str, Any]:
    st = _state(request)
    from ..config_api import validate_env_updates

    if payload.env_overrides:
        env_errors = validate_env_updates({str(k): str(v) for k, v in payload.env_overrides.items() if v is not None})
        if env_errors:
            summary = "；".join(
                f"{item.get('key', '')}: {item.get('message', '')}" for item in env_errors[:3]
            )
            raise HTTPException(status_code=422, detail=f"覆盖参数无效：{summary}")
    try:
        job = st.job_manager.submit(
            payload.command,
            payload.params,
            project_dir=st.project_dir,
            workspace_dir=st.workspace_dir,
            env_overrides=payload.env_overrides,
        )
        return {"job": job, "progress": st.job_manager.get_job_progress(str(job.get("id") or ""))}
    except (ValueError, KeyError, OSError) as exc:
        logger.warning("Invalid job submission: %s", exc)
        raise HTTPException(status_code=400, detail="提交任务失败，请检查输入链接、文件路径或命令参数") from exc


@router.get("/{job_id}/progress", response_model=schemas.JobSubmitResponse)
def get_job_progress(job_id: str, request: Request) -> dict[str, Any]:
    st = _state(request)
    job = st.job_manager.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return {"job": job, "progress": st.job_manager.get_job_progress(job_id)}


@router.get("/{job_id}/events", response_model=schemas.JobEventsResponse)
def get_job_events(
    job_id: str,
    request: Request,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=500, ge=1, le=2000),
) -> dict[str, Any]:
    st = _state(request)
    try:
        return st.job_manager.get_job_events(job_id, offset=offset, limit=limit)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Job not found") from exc


@router.get("/{job_id}/metrics", response_model=schemas.JobMetricsResponse)
def get_job_metrics(job_id: str, request: Request) -> dict[str, Any]:
    st = _state(request)
    try:
        return st.job_manager.get_job_metrics(job_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Job not found") from exc


@router.get("/{job_id}/logs", response_model=schemas.JobLogsResponse)
def get_job_logs(
    job_id: str,
    request: Request,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=500, ge=1, le=2000),
    tail: bool = Query(default=False),
) -> dict[str, Any]:
    st = _state(request)
    if st.job_manager.get_job(job_id) is None:
        raise HTTPException(status_code=404, detail="Job not found")
    res = st.job_manager.get_logs(job_id, offset=offset, limit=limit, tail=tail)
    entries = list(res.get("entries") or [])
    return {
        **res,
        "entries": entries,
        "lines": entries,
    }


@router.post("/{job_id}/stop", response_model=schemas.JobActionResponse)
def stop_job(job_id: str, payload: StopJobPayload, request: Request) -> dict[str, Any]:
    st = _state(request)
    try:
        return {"job": st.job_manager.stop(job_id, payload.mode)}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Job not found") from exc


@router.post("/{job_id}/retry", response_model=schemas.JobActionResponse)
def retry_job(job_id: str, request: Request) -> dict[str, Any]:
    st = _state(request)
    try:
        return {"job": st.job_manager.retry(job_id)}
    except (KeyError, ValueError) as exc:
        logger.warning("Failed to retry job (%s)", type(exc).__name__)
        raise HTTPException(status_code=404, detail="任务不存在或无法重试") from exc


@router.delete("/{job_id}", response_model=schemas.DeleteJobResponse)
def delete_job(job_id: str, request: Request) -> dict[str, Any]:
    st = _state(request)
    try:
        ok = st.job_manager.delete(job_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail="任务正在运行或停止中，请先停止后再移除") from exc
    if not ok:
        raise HTTPException(status_code=404, detail="任务不存在或已被移除")
    return {"deleted": True, "job_id": job_id}
