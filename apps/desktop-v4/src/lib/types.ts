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
  ui_font: string;
  mono_font: string;
  ui_zoom: number;
  minimize_to_tray: boolean;
  auto_scroll_logs: boolean;
  window_width: number;
  window_height: number;
  window_x: number | null;
  window_y: number | null;
  window_maximized: boolean;
  windows_accent?: string | null;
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

export interface SplitEventItem {
  id: string;
  start: number;
  end: number;
  en: string;
  zh: string;
  display_en?: string;
  coarse?: boolean;
  timing_quality?: string;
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

export interface WaveformPeaksResponse {
  path: string;
  duration: number;
  buckets: number;
  peaks: number[];
  cached: boolean;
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
