import type {
  ArtifactDocument,
  AssStyleState,
  ConfigFileContent,
  ConfigFileEntry,
  DesktopSettings,
  EnvConfigResponse,
  HarnessAccountInfo,
  HarnessAuthSession,
  HarnessInstallGuide,
  HarnessInstallSession,
  JobProgress,
  JobRecord,
  LogLine,
  ProjectSummary,
  ProviderModelsResponse,
  SubtitleDocument,
  SystemFontsResponse,
  ToolInfo,
  WaveformPeaksResponse,
} from "./types";

export class ApiError extends Error {
  status: number;
  detail: unknown;
  constructor(status: number, message: string, detail?: unknown) {
    super(message);
    this.status = status;
    this.detail = detail;
  }
}

export class SubFlowApiClient {
  baseUrl: string;
  token: string;

  constructor(baseUrl: string, token: string) {
    this.baseUrl = baseUrl.replace(/\/+$/, "");
    this.token = token;
  }

  private async req<T>(path: string, init: RequestInit = {}): Promise<T> {
    const headers = new Headers(init.headers);
    if (this.token) headers.set("X-SubFlow-Token", this.token);
    if (init.body && !headers.has("Content-Type")) {
      headers.set("Content-Type", "application/json");
    }
    const res = await fetch(`${this.baseUrl}${path}`, { ...init, headers });
    const text = await res.text();
    let parsed: unknown = null;
    if (text) {
      try {
        parsed = JSON.parse(text);
      } catch {
        parsed = text;
      }
    }
    if (!res.ok) {
      const msg =
        typeof parsed === "object" && parsed && "detail" in parsed
          ? typeof (parsed as { detail: unknown }).detail === "string"
            ? (parsed as { detail: string }).detail
            : JSON.stringify((parsed as { detail: unknown }).detail)
          : `HTTP ${res.status}`;
      throw new ApiError(res.status, msg, parsed);
    }
    return parsed as T;
  }

  mediaStreamUrl(filePath: string, transcode = false, start = 0, nonce = 0): string {
    const qs = new URLSearchParams({ path: filePath, token: this.token });
    if (transcode) qs.set("transcode", "1");
    if (start > 0.05) qs.set("start", start.toFixed(3));
    if (transcode && nonce > 0) qs.set("_s", String(nonce));
    return `${this.baseUrl}/api/media/stream?${qs.toString()}`;
  }

  wsEventsUrl(): string {
    const wsBase = this.baseUrl.replace(/^http/i, "ws");
    const qs = new URLSearchParams({ token: this.token });
    return `${wsBase}/ws/events?${qs.toString()}`;
  }

  // Health & Settings
  getSettings(): Promise<DesktopSettings> {
    return this.req("/api/settings");
  }
  updateSettings(patch: Partial<DesktopSettings>): Promise<DesktopSettings> {
    return this.req("/api/settings", { method: "PUT", body: JSON.stringify({ patch }) });
  }
  resetUi(): Promise<DesktopSettings> {
    return this.req("/api/settings/reset-ui", { method: "POST" });
  }
  getEnvHealth(): Promise<{ loading: boolean; data: Record<string, unknown> }> {
    return this.req("/api/health/env");
  }
  refreshEnvHealth(): Promise<{ started: boolean; loading: boolean }> {
    return this.req("/api/health/env/refresh", { method: "POST" });
  }
  getSystemFonts(refresh = false): Promise<SystemFontsResponse> {
    return this.req(`/api/system/fonts?refresh=${refresh ? "true" : "false"}`);
  }
  getAppInfo(): Promise<Record<string, unknown>> {
    return this.req("/api/maintenance/info");
  }
  exportDiagnostics(): Promise<{ path: string }> {
    return this.req("/api/maintenance/diagnostics", { method: "POST" });
  }

  // Jobs
  listJobs(): Promise<{ jobs: JobRecord[]; progress: Record<string, JobProgress> }> {
    return this.req("/api/jobs");
  }
  previewStages(command: string, params: Record<string, unknown>, envOverrides: Record<string, unknown> = {}) {
    return this.req<{ stages?: string[]; errors?: string[]; warnings?: string[]; semantic_backend?: string }>(
      "/api/jobs/preview",
      {
        method: "POST",
        body: JSON.stringify({ command, params, env_overrides: envOverrides }),
      }
    );
  }
  submitJob(command: string, params: Record<string, unknown>, envOverrides: Record<string, unknown> = {}) {
    return this.req<{ job: JobRecord; progress?: JobProgress }>("/api/jobs", {
      method: "POST",
      body: JSON.stringify({ command, params, env_overrides: envOverrides }),
    });
  }
  stopJob(jobId: string, mode: "graceful" | "force" = "graceful") {
    return this.req<{ job: JobRecord }>(`/api/jobs/${encodeURIComponent(jobId)}/stop`, {
      method: "POST",
      body: JSON.stringify({ mode }),
    });
  }
  retryJob(jobId: string) {
    return this.req<{ job: JobRecord }>(`/api/jobs/${encodeURIComponent(jobId)}/retry`, { method: "POST" });
  }
  deleteJob(jobId: string) {
    return this.req<{ deleted: boolean }>(`/api/jobs/${encodeURIComponent(jobId)}`, { method: "DELETE" });
  }
  getJobLogs(jobId: string, offset = 0, limit = 1500, tail = true) {
    const qs = new URLSearchParams({
      offset: String(offset),
      limit: String(limit),
      ...(tail ? { tail: "true" } : {}),
    });
    return this.req<{ lines?: LogLine[]; entries?: LogLine[]; total: number; offset: number }>(
      `/api/jobs/${encodeURIComponent(jobId)}/logs?${qs.toString()}`
    );
  }

  // Workspace & Monitor
  listProjects(onlyStandard = true): Promise<{ projects: ProjectSummary[]; workspace_dir: string }> {
    return this.req(`/api/workspace/projects?only_standard=${onlyStandard ? "true" : "false"}`);
  }
  loadSubtitles(filePath: string): Promise<SubtitleDocument> {
    return this.req(`/api/workspace/subtitles?path=${encodeURIComponent(filePath)}`);
  }
  saveSubtitles(
    filePath: string,
    expectedSha256: string,
    segmentsPatch: Record<string, unknown>[],
    reexport = true
  ): Promise<SubtitleDocument & { saved: boolean; changed_events?: number; exported_files?: string[] }> {
    return this.req("/api/workspace/subtitles", {
      method: "PUT",
      body: JSON.stringify({
        path: filePath,
        expected_sha256: expectedSha256,
        segments_patch: segmentsPatch,
        reexport,
      }),
    });
  }
  readArtifact(filePath: string): Promise<ArtifactDocument> {
    return this.req(`/api/workspace/artifact?path=${encodeURIComponent(filePath)}`);
  }
  writeArtifact(filePath: string, content: string, expectedSha256?: string): Promise<ArtifactDocument> {
    return this.req("/api/workspace/artifact", {
      method: "PUT",
      body: JSON.stringify({ path: filePath, content, expected_sha256: expectedSha256 }),
    });
  }
  openPath(targetPath: string) {
    return this.req<{ ok: boolean }>("/api/workspace/open-path", {
      method: "POST",
      body: JSON.stringify({ path: targetPath }),
    });
  }

  // Media
  getWaveformPeaks(filePath: string, buckets = 0): Promise<WaveformPeaksResponse> {
    return this.req(`/api/media/peaks?path=${encodeURIComponent(filePath)}&buckets=${buckets}`);
  }
  openInMpv(mediaPath: string, subtitlePath = "", start = 0) {
    return this.req<{ ok: boolean }>("/api/media/open-mpv", {
      method: "POST",
      body: JSON.stringify({ media_path: mediaPath, subtitle_path: subtitlePath, start }),
    });
  }

  // Config & Models & Tools & ASS
  getEnvConfig(): Promise<EnvConfigResponse> {
    return this.req("/api/config/env");
  }
  saveEnvConfig(payload: { updates?: Record<string, string>; raw_text?: string }): Promise<EnvConfigResponse> {
    return this.req("/api/config/env", { method: "PUT", body: JSON.stringify(payload) });
  }
  syncMissingEnv(): Promise<EnvConfigResponse> {
    return this.req("/api/config/env/sync", { method: "POST" });
  }
  getProviders(): Promise<{
    path: string;
    exists: boolean;
    providers: Record<string, Record<string, unknown>>;
    example: Record<string, Record<string, unknown>>;
  }> {
    return this.req("/api/config/providers");
  }
  saveProviders(providers: Record<string, unknown>) {
    return this.req("/api/config/providers", { method: "PUT", body: JSON.stringify({ providers }) });
  }
  discoverModels(providerName: string, refresh = false): Promise<ProviderModelsResponse> {
    return this.req(
      `/api/config/providers/${encodeURIComponent(providerName)}/models?refresh=${refresh ? "true" : "false"}`
    );
  }
  listConfigFiles(): Promise<{ files: ConfigFileEntry[] }> {
    return this.req("/api/config/files");
  }
  readConfigFile(key: string): Promise<ConfigFileContent> {
    return this.req(`/api/config/files/${encodeURIComponent(key)}`);
  }
  writeConfigFile(key: string, content: string): Promise<ConfigFileContent> {
    return this.req(`/api/config/files/${encodeURIComponent(key)}`, {
      method: "PUT",
      body: JSON.stringify({ content }),
    });
  }
  resetConfigFile(key: string): Promise<ConfigFileContent> {
    return this.req(`/api/config/files/${encodeURIComponent(key)}/reset`, { method: "POST" });
  }
  getAssStyle(target = "__bilingual__"): Promise<AssStyleState> {
    return this.req(`/api/config/ass?target=${encodeURIComponent(target)}`);
  }
  saveAssStyle(target: string, changes: Record<string, unknown>): Promise<AssStyleState> {
    return this.req("/api/config/ass", { method: "PUT", body: JSON.stringify({ target, changes }) });
  }
  applyAssPreset(presetId: string): Promise<AssStyleState> {
    return this.req("/api/config/ass/preset", { method: "POST", body: JSON.stringify({ preset_id: presetId }) });
  }
  resetAssStyle(): Promise<AssStyleState> {
    return this.req("/api/config/ass/reset", { method: "POST" });
  }
  listTools(): Promise<{ tools: ToolInfo[] }> {
    return this.req("/api/tools");
  }
  checkToolUpdates(): Promise<{ tools: ToolInfo[] }> {
    return this.req("/api/tools/check-updates", { method: "POST" });
  }
  testProxy(proxyUrl: string, enabled = true) {
    return this.req<{ ok: boolean; latency_ms?: number; message?: string }>("/api/tools/proxy-test", {
      method: "POST",
      body: JSON.stringify({ proxy_url: proxyUrl, enabled }),
    });
  }
  updateTool(toolId: string, forceStandalone = false) {
    return this.req<{ started: boolean; tool_id: string }>(`/api/tools/${encodeURIComponent(toolId)}/update`, {
      method: "POST",
      body: JSON.stringify({ force_standalone: forceStandalone }),
    });
  }

  // Harness CLI Account & Quota Management
  getHarnessAccount(
    provider: string,
    opts: { includeModels?: boolean; refresh?: boolean } = {}
  ): Promise<HarnessAccountInfo> {
    const qs = new URLSearchParams();
    if (opts.includeModels) qs.set("include_models", "true");
    if (opts.refresh) qs.set("refresh", "true");
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return this.req(`/api/harness/${encodeURIComponent(provider)}/account${suffix}`);
  }
  triggerHarnessAuth(
    provider: string,
    action: "login" | "logout" | "switch",
    noBrowser = false
  ): Promise<{ ok: boolean; account?: HarnessAccountInfo; session?: HarnessAuthSession }> {
    return this.req(`/api/harness/${encodeURIComponent(provider)}/auth`, {
      method: "POST",
      body: JSON.stringify({ action, no_browser: noBrowser }),
    });
  }
  submitHarnessAuthCode(
    provider: string,
    code: string
  ): Promise<{ ok: boolean; session: HarnessAuthSession }> {
    return this.req(`/api/harness/${encodeURIComponent(provider)}/auth/code`, {
      method: "POST",
      body: JSON.stringify({ code }),
    });
  }
  cancelHarnessAuth(provider: string): Promise<{ ok: boolean; session: HarnessAuthSession | null }> {
    return this.req(`/api/harness/${encodeURIComponent(provider)}/auth/cancel`, {
      method: "POST",
    });
  }
  getHarnessInstallGuide(provider: string): Promise<HarnessInstallGuide> {
    return this.req(`/api/harness/${encodeURIComponent(provider)}/install-guide`);
  }
  startHarnessInstall(provider: string): Promise<{ ok: boolean; session: HarnessInstallSession }> {
    return this.req(`/api/harness/${encodeURIComponent(provider)}/install`, {
      method: "POST",
    });
  }
  cancelHarnessInstall(provider: string): Promise<{ ok: boolean; session: HarnessInstallSession | null }> {
    return this.req(`/api/harness/${encodeURIComponent(provider)}/install/cancel`, {
      method: "POST",
    });
  }
}
