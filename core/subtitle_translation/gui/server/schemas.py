"""Pydantic v2 typed API contracts for the SubFlow Parakeet local FastAPI daemon.

These models drive both FastAPI response validation and deterministic OpenAPI ->
TypeScript codegen (`scripts/export_openapi.py` -> `apps/desktop/src/lib/api.generated.ts`).
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class _OpenModel(BaseModel):
    model_config = ConfigDict(extra="allow")


class HealthResponse(_OpenModel):
    ok: bool
    version: str
    pid: int


class LifecycleShutdownResponse(_OpenModel):
    ok: bool
    shutting_down: bool


class OkResponse(_OpenModel):
    ok: bool


class StageItemModel(_OpenModel):
    key: str
    label: str
    status: str
    percent: int = 0
    elapsed_sec: float | None = None
    elapsed_label: str = ""
    detail: str = ""


class JobProgressModel(_OpenModel):
    overall_percent: int = 0
    current_stage: str = ""
    current_label: str = ""
    current_percent: int = 0
    current_detail: str = ""
    current_elapsed_label: str = ""
    completed_stages: int = 0
    total_stages: int = 0
    stages: list[StageItemModel] = Field(default_factory=list)


class JobRecordModel(_OpenModel):
    id: str
    command: str
    status: str
    stage: str = ""
    summary: str = ""
    error: str | None = None
    progress: JobProgressModel | None = None
    created_at: str = ""
    started_at: str | None = None
    finished_at: str | None = None
    exit_code: int | None = None
    workspace_dir: str = ""
    project_dir: str = ""
    output_dir: str | None = None
    outputs: dict[str, str] = Field(default_factory=dict)
    params: dict[str, Any] = Field(default_factory=dict)


class JobListResponse(_OpenModel):
    jobs: list[JobRecordModel] = Field(default_factory=list)
    progress: dict[str, JobProgressModel] = Field(default_factory=dict)


class JobPreviewResponse(_OpenModel):
    command: str
    stages: list[str] = Field(default_factory=list)
    semantic_backend: str = "api"
    harness_provider: str = ""
    mfa_enabled: bool = False
    mfa_mode: str = "off"
    dry_run: bool = False
    proofread: bool = False
    split_enabled: bool = True
    skip_burn: bool = False
    limits: dict[str, Any] | None = None
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class JobSubmitResponse(_OpenModel):
    job: JobRecordModel
    progress: JobProgressModel | None = None


class JobActionResponse(_OpenModel):
    job: JobRecordModel


class DeleteJobResponse(_OpenModel):
    deleted: bool
    job_id: str


class LogLineModel(_OpenModel):
    index: int
    raw: str
    text: str
    level: str = "INFO"
    stage: str = ""
    project: str = ""
    message: str = ""
    timestamp: str = ""


class JobLogsResponse(_OpenModel):
    job_id: str
    total: int
    offset: int
    entries: list[LogLineModel] = Field(default_factory=list)
    lines: list[LogLineModel] = Field(default_factory=list)


class JobEventItemModel(_OpenModel):
    seq: int
    ts: str = ""
    kind: str
    stage: str = ""
    percent: int | None = None
    detail: str = ""
    elapsed_sec: float | None = None
    status: str = ""
    data: dict[str, Any] = Field(default_factory=dict)


class JobEventsResponse(_OpenModel):
    job_id: str
    total: int
    offset: int
    events: list[JobEventItemModel] = Field(default_factory=list)


class StageLlmMetricModel(_OpenModel):
    calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    latency_ms: float = 0.0


class JobMetricsResponse(_OpenModel):
    job_id: str
    llm_calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    cache_read_tokens: int = 0
    thinking_tokens: int = 0
    avg_latency_ms: float = 0.0
    total_latency_ms: float = 0.0
    estimated_cost_usd: float | None = None
    cache_savings_usd: float | None = None
    models: list[str] = Field(default_factory=list)
    llm_by_stage: dict[str, StageLlmMetricModel] = Field(default_factory=dict)
    stage_durations_sec: dict[str, float] = Field(default_factory=dict)


class TelemetrySummaryResponse(_OpenModel):
    total_jobs: int = 0
    status_counts: dict[str, int] = Field(default_factory=dict)
    success_rate: float = 100.0
    llm_calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    cache_read_tokens: int = 0
    thinking_tokens: int = 0
    avg_latency_ms: float = 0.0
    estimated_cost_usd: float | None = None
    cache_savings_usd: float | None = None
    models: list[str] = Field(default_factory=list)
    avg_stage_durations_sec: dict[str, float] = Field(default_factory=dict)


class ProjectVideoItemModel(_OpenModel):
    name: str
    path: str
    ext: str
    size: int
    role: str


class ProjectSummaryModel(_OpenModel):
    name: str
    path: str
    modified_at: str | None = None
    thumbnail: str | None = None
    is_standard: bool = True
    primary_beautified: str | None = None
    primary_video: str | None = None
    badges: dict[str, bool] = Field(default_factory=dict)
    artifacts: dict[str, Any] = Field(default_factory=dict)


class ProjectListResponse(_OpenModel):
    workspace_dir: str
    projects: list[ProjectSummaryModel] = Field(default_factory=list)


class CueQaFlagModel(_OpenModel):
    code: str
    severity: str
    label: str
    message: str = ""


class SplitEventItemModel(_OpenModel):
    id: str
    start: float
    end: float
    en: str = ""
    zh: str = ""
    display_en: str = ""
    has_display_en: bool = False
    coarse: bool = False
    timing_quality: str = ""
    qa_flags: list[CueQaFlagModel] = Field(default_factory=list)


class SubtitleSegmentModel(_OpenModel):
    id: int
    start: float
    end: float
    text: str = ""
    translation: str = ""
    split_events: list[SplitEventItemModel] = Field(default_factory=list)
    timing_quality: str = ""


class SubtitleDocumentModel(_OpenModel):
    path: str
    project_path: str = ""
    sha256: str
    editable: bool
    readonly_reason: str | None = None
    source_lang: str
    target_lang: str
    videos: list[ProjectVideoItemModel] = Field(default_factory=list)
    ass_path: str | None = None
    json_mtime: float | None = None
    ass_mtime: float | None = None
    ass_modified_externally: bool = False
    ass_sha256: str | None = None
    ass_conflict_reason: str | None = None
    ass_conflicting_paths: list[str] = Field(default_factory=list)
    saved_ass_path: str | None = None
    segments: list[SubtitleSegmentModel] = Field(default_factory=list)


class ArtifactDocumentModel(_OpenModel):
    path: str
    name: str
    content: str
    sha256: str
    writable: bool
    exists: bool = True


class FcpxmlTimelineModel(_OpenModel):
    fps_num: int
    fps_den: int
    fps_label: str
    width: int
    height: int
    start_tc: str
    start_tc_seconds: float
    source: str
    vfr_detected: bool = False
    note: str = ""


class ExportSubtitleResponse(_OpenModel):
    ok: bool = True
    format: str
    path: str
    filename: str
    cue_count: int
    bytes: int
    timeline: FcpxmlTimelineModel | None = None


class SceneCutsResponse(_OpenModel):
    path: str | None = None
    cuts: list[float] = Field(default_factory=list)
    count: int = 0


class MediaPeaksResponse(_OpenModel):
    path: str
    duration: float
    buckets: int
    peaks: list[float] = Field(default_factory=list)
    cached: bool = False


class LocalFontEntryModel(_OpenModel):
    family: str
    label: str
    short_label: str
    badge: str = ""
    is_mono: bool = False
    recommended: bool = False


class SystemFontsResponseModel(_OpenModel):
    installed: list[LocalFontEntryModel] = Field(default_factory=list)
    recommended_ui: list[LocalFontEntryModel] = Field(default_factory=list)
    recommended_mono: list[LocalFontEntryModel] = Field(default_factory=list)
    count: int = 0
    windows_accent: str | None = None


class DesktopSettingsModel(_OpenModel):
    workspace_dir: str
    project_dir: str
    theme: str = "auto"
    accent_preset: str = "google_blue"
    surface_material: str = "liquid"
    ui_font: str = "auto"
    mono_font: str = "auto"
    ui_zoom: float = 1.0
    nav_expanded: bool = True
    minimize_to_tray: bool = False
    auto_scroll_logs: bool = True
    aegisub_path: str = ""
    subtitle_edit_path: str = ""
    external_player_path: str = ""
    onboarding_completed: bool = False
    window_width: int = 1380
    window_height: int = 880
    window_x: int | None = None
    window_y: int | None = None
    window_maximized: bool = False
    windows_accent: str | None = None


class EnvHealthResponse(_OpenModel):
    loading: bool
    data: dict[str, Any] = Field(default_factory=dict)


class EnvHealthRefreshResponse(_OpenModel):
    started: bool
    loading: bool


class ProviderTestResponseModel(_OpenModel):
    ok: bool
    provider: str
    status: int = 0
    error_code: str = ""
    latency_ms: int = 0
    model_count: int = 0
    unsupported_models_endpoint: bool = False
    message: str = ""


class DiagnosticsExportResponse(_OpenModel):
    path: str


class EnvConfigResponse(_OpenModel):
    path: str = ""
    exists: bool = False
    groups: list[dict[str, Any]] = Field(default_factory=list)
    values: dict[str, str] = Field(default_factory=dict)
    file_values: dict[str, str] = Field(default_factory=dict)
    missing_keys: list[str] = Field(default_factory=list)
    raw_text: str = ""
    secret_sources: dict[str, Literal["keychain", "plaintext", "empty"]] = Field(default_factory=dict)
    plaintext_secret_keys: list[str] = Field(default_factory=list)
    keychain_available: bool = False
    keychain_backend: str = ""


class MigrateSecretsResponse(_OpenModel):
    ok: bool
    migrated_keys: list[str] = Field(default_factory=list)
    failed: dict[str, str] = Field(default_factory=dict)
    env: EnvConfigResponse


class CookiesTestResponseModel(_OpenModel):
    ok: bool
    mode: str = "auto"
    browser: str = ""
    cookie_count: int = 0
    youtube_cookie_count: int = 0
    error_code: str = ""
    summary: str = ""
    hint: str = ""
