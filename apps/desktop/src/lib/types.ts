export type {
  ExportSubtitleResponse,
  JobEventItemModel as JobEventItem,
  JobEventsResponse,
  JobMetricsResponse,
  MediaPeaksResponse,
  SceneCutsResponse,
  StageLlmMetricModel,
  TelemetrySummaryResponse,
} from "./api.generated";

export type NavTab = "deck" | "monitor" | "modules" | "settings";
export type SettingsSection =
  | "env"
  | "download"
  | "common"
  | "styles"
  | "appearance"
  | "env_all"
  | "config_files"
  | "advanced";

export interface DesktopSettings {
  workspace_dir: string;
  project_dir: string;
  theme: "auto" | "light" | "dark";
  accent_preset: string;
  surface_material?: "liquid" | "frosted" | "solid";
  ui_font: string;
  mono_font: string;
  ui_zoom: number;
  nav_expanded?: boolean;
  minimize_to_tray: boolean;
  auto_scroll_logs: boolean;
  aegisub_path?: string;
  subtitle_edit_path?: string;
  external_player_path?: string;
  onboarding_completed?: boolean;
  window_width: number;
  window_height: number;
  window_x: number | null;
  window_y: number | null;
  window_maximized: boolean;
  windows_accent?: string | null;
}

export interface ExternalToolStatus {
  id: "aegisub" | "subtitle_edit" | "player" | string;
  name: string;
  installed: boolean;
  executable?: string | null;
  detectedLabel: string;
  source: "configured" | "detected" | "system_default" | "missing" | string;
  supportsSeek: boolean;
  downloadUrl: string;
}

export interface LaunchToolResult {
  ok: boolean;
  toolLabel: string;
  sought: boolean;
  message: string;
}

export interface LocalFontEntry {
  family: string;
  label: string;
  short_label: string;
  badge: string;
  is_mono: boolean;
  recommended: boolean;
}

export interface SystemFontsResponse {
  installed: LocalFontEntry[];
  recommended_ui: LocalFontEntry[];
  recommended_mono: LocalFontEntry[];
  count: number;
  windows_accent: string | null;
}

export interface StageItem {
  key: string;
  label: string;
  status: "pending" | "running" | "done" | "failed" | "skipped" | "cancelled";
  percent: number;
  elapsed_sec?: number | null;
  elapsed_label?: string;
  detail?: string;
}

export interface JobProgress {
  overall_percent?: number;
  current_stage?: string;
  current_label?: string;
  current_percent?: number;
  current_detail?: string;
  current_elapsed_label?: string;
  completed_stages?: number;
  total_stages?: number;
  stages?: StageItem[];
}

export interface JobRecord {
  id: string;
  command: string;
  status: "queued" | "running" | "stopping" | "succeeded" | "failed" | "stopped" | "cancelled";
  stage?: string;
  summary?: string;
  error?: string | null;
  progress?: JobProgress | null;
  created_at?: string;
  started_at?: string;
  finished_at?: string;
  exit_code?: number | null;
  workspace_dir?: string;
  project_dir?: string;
  output_dir?: string;
  params?: Record<string, unknown>;
}

export interface LogLine {
  index: number;
  raw: string;
  text: string;
  level?: string;
  stage?: string;
  project?: string;
  message?: string;
  timestamp?: string;
}

export interface ProjectVideoItem {
  name: string;
  path: string;
  ext: string;
  size: number;
  role: string;
}

export interface ProjectSummary {
  name: string;
  path: string;
  modified_at?: string | null;
  thumbnail?: string | null;
  is_standard?: boolean;
  primary_beautified?: string | null;
  primary_video?: string | null;
  badges?: {
    has_video?: boolean;
    has_asr?: boolean;
    has_glossary?: boolean;
    has_beautified?: boolean;
    has_ass?: boolean;
    has_scenes?: boolean;
    has_harness_trace?: boolean;
  };
  artifacts?: {
    beautified_jsons?: string[];
    asr_jsons?: string[];
    videos?: ProjectVideoItem[];
    ass_files?: string[];
    srt_files?: string[];
    descriptions?: string[];
    glossary?: string | null;
    source_review?: string | null;
    scenes?: string | null;
    web_evidence?: string | null;
    log?: string | null;
    harness_traces?: string[];
  };
}

export interface CueQaFlag {
  code: string;
  severity: "warn" | "danger" | string;
  label: string;
  message?: string;
}

export interface SplitEventItem {
  id: string;
  start: number;
  end: number;
  en: string;
  zh: string;
  display_en?: string;
  has_display_en?: boolean;
  coarse?: boolean;
  timing_quality?: string;
  qa_flags?: CueQaFlag[];
}

export interface SubtitleSegment {
  id: number;
  start: number;
  end: number;
  text: string;
  translation: string;
  split_events: SplitEventItem[];
  timing_quality?: string;
  segment_timing?: { quality?: string };
}

export interface SubtitleDocument {
  path: string;
  project_path?: string;
  sha256: string;
  editable: boolean;
  readonly_reason?: string | null;
  source_lang: string;
  target_lang: string;
  videos?: ProjectVideoItem[];
  ass_path?: string | null;
  json_mtime?: number | null;
  ass_mtime?: number | null;
  ass_modified_externally?: boolean;
  ass_sha256?: string | null;
  ass_conflict_reason?: string | null;
  ass_conflicting_paths?: string[];
  saved_ass_path?: string | null;
  segments: SubtitleSegment[];
  ass_styles?: { styles?: Record<string, Record<string, unknown>> };
}

export interface ArtifactDocument {
  path: string;
  name: string;
  content: string;
  sha256: string;
  writable: boolean;
  exists?: boolean;
}

export interface EnvFieldSchema {
  key: string;
  label?: string;
  description?: string;
  type?: "text" | "number" | "integer" | "float" | "boolean" | "select" | "secret" | "path" | "json_array";
  default?: string;
  secret?: boolean;
  options?: (string | { value: string; label: string })[] | null;
}

export interface EnvGroupSchema {
  id?: string;
  title: string;
  fields: EnvFieldSchema[];
}

export interface EnvConfigResponse {
  groups: EnvGroupSchema[];
  values: Record<string, string>;
  raw_text: string;
  missing_keys?: string[];
  secret_sources?: Record<string, "keychain" | "plaintext" | "empty">;
  plaintext_secret_keys?: string[];
  keychain_available?: boolean;
  keychain_backend?: string;
}

export interface MigrateSecretsResponse {
  ok: boolean;
  migrated_keys: string[];
  failed: Record<string, string>;
  env: EnvConfigResponse;
}

export interface ConfigFileEntry {
  key: string;
  filename: string;
  label: string;
  path: string;
  exists: boolean;
  can_reset?: boolean;
}

export interface ConfigFileContent extends ConfigFileEntry {
  content: string;
  example_content?: string;
}

export interface AssStyleState {
  loaded: boolean;
  target: string;
  targets: { key: string; label: string }[];
  bilingual: boolean;
  fontname: string;
  zhSize: number;
  enSize: number;
  bold: boolean;
  italic: boolean;
  outline: number;
  shadow: number;
  borderStyle: number;
  alignment: number;
  marginV: number;
  lineGap: number;
  primaryHex: string;
  enPrimaryHex: string;
  outlineHex: string;
  backHex: string;
  backAlpha: number;
  presets: { id: string; name: string; desc: string }[];
}

export interface ToolInfo {
  id: string;
  name: string;
  description?: string;
  installed: boolean;
  currentVersion?: string;
  latestVersion?: string;
  updateAvailable?: boolean;
  path?: string;
  origin?: string;
  originLabel?: string;
  channel?: string;
  checkError?: string;
  releaseUrl?: string;
}

export interface ModelOption {
  id: string;
  value?: string;
  label?: string;
  context_length?: number;
}

export interface ProviderModelsResponse {
  ok?: boolean;
  provider: string;
  source: string;
  source_label?: string;
  detail?: string;
  models: ModelOption[];
  current_model?: string;
  default_model?: string;
}

export interface ProviderTestResponse {
  ok: boolean;
  provider: string;
  status: number;
  error_code: string;
  latency_ms: number;
  model_count: number;
  unsupported_models_endpoint: boolean;
  message: string;
}

export interface HarnessUsageBucket {
  id: string;
  name: string;
  window: string;
  remaining_percent: number;
  remaining_fraction: number;
  reset_time?: string | null;
  description?: string;
}

export interface HarnessUsageGroup {
  name: string;
  description?: string;
  buckets: HarnessUsageBucket[];
}

export interface HarnessAuthSession {
  id: string;
  provider: string;
  action: "login" | "switch";
  status: "running" | "waiting_code" | "succeeded" | "failed" | "cancelled";
  no_browser: boolean;
  auth_url?: string | null;
  message?: string;
  started_at?: string;
  finished_at?: string | null;
}

export interface HarnessAccountInfo {
  provider: string;
  display_name: string;
  installed: boolean;
  executable?: string | null;
  version?: string | null;
  authenticated: boolean;
  account?: string | null;
  auth_method?: string | null;
  status_text?: string | null;
  supports_browser_login: boolean;
  supports_no_browser_login: boolean;
  supports_logout: boolean;
  usage: {
    available: boolean;
    description?: string;
    groups: HarnessUsageGroup[];
  };
  models: ModelOption[];
  model_hint?: string;
  effort_options?: { value: string; label: string }[];
  effort_hint?: string;
  model_env_key?: string;
  effort_env_key?: string;
  current_model?: string;
  current_effort?: string;
  auth_session?: HarnessAuthSession | null;
}

export interface HarnessPrereqItem {
  id: string;
  label: string;
  ok: boolean;
  warn?: boolean;
  version?: string | null;
  detail: string;
  download_url?: string;
  install_hint?: string;
}

export interface HarnessManualCommand {
  label: string;
  command: string;
}

export interface HarnessInstallSession {
  id: string;
  provider: string;
  status: "running" | "succeeded" | "failed" | "cancelled";
  message: string;
  logs: string[];
  started_at?: string;
  finished_at?: string | null;
}

export interface HarnessInstallGuide {
  provider: string;
  display_name: string;
  tagline: string;
  package_name?: string | null;
  docs_url: string;
  path_env_key: string;
  configured_path?: string;
  auto_detected_path?: string | null;
  platform: "windows" | "macos" | "linux";
  installed: boolean;
  executable?: string | null;
  version?: string | null;
  authenticated: boolean;
  account?: string | null;
  prereqs: HarnessPrereqItem[];
  can_auto_install: boolean;
  auto_install_label: string;
  auto_install_command_display: string;
  auto_install_blocked_reason?: string;
  manual_commands: HarnessManualCommand[];
  auth_step: {
    mode: "oauth" | "oauth_or_key" | "api_key";
    title: string;
    description: string;
    env_key?: string | null;
    env_key_configured: boolean;
    portal_url: string;
    portal_label: string;
  };
  proxy_active: boolean;
  proxy_url?: string | null;
  install_session?: HarnessInstallSession | null;
}
