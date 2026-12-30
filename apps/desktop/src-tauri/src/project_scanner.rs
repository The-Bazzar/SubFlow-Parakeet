//! Native Rust workspace project scanner mirroring `gui/project_scanner.py`.
//!
//! Scans the configured video workspace directly via `std::fs` so the Tauri desktop
//! workbench can hydrate the project list in <2ms without waiting for Python HTTP I/O.

use serde::Serialize;
use std::fs;
use std::path::{Path, PathBuf};
use std::time::UNIX_EPOCH;

const VIDEO_EXTS: &[&str] = &[".mp4", ".mkv", ".webm", ".mov", ".avi", ".flv", ".m4v"];
const IMAGE_EXTS: &[&str] = &[".png", ".jpg", ".jpeg", ".webp"];
const SKIP_SCAN_DIRS: &[&str] = &[
    ".git",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    ".asr_work",
    "chroma_db",
];
const IGNORED_NON_ASR_JSONS: &[&str] = &[
    "providers.json",
    "tavily_domains.json",
    "asr_runtime.json",
    "batch-result.json",
    "package.json",
    "package-lock.json",
    "tsconfig.json",
];

#[derive(Debug, Clone, Serialize)]
pub struct ProjectVideoItem {
    pub name: String,
    pub path: String,
    pub ext: String,
    pub size: u64,
    pub role: String,
}

#[derive(Debug, Clone, Serialize)]
pub struct ProjectBadges {
    pub has_video: bool,
    pub has_asr: bool,
    pub has_glossary: bool,
    pub has_beautified: bool,
    pub has_ass: bool,
    pub has_scenes: bool,
    pub has_harness_trace: bool,
}

#[derive(Debug, Clone, Serialize)]
pub struct ProjectArtifacts {
    pub beautified_jsons: Vec<String>,
    pub asr_jsons: Vec<String>,
    pub videos: Vec<ProjectVideoItem>,
    pub ass_files: Vec<String>,
    pub srt_files: Vec<String>,
    pub descriptions: Vec<String>,
    pub glossary: Option<String>,
    pub source_review: Option<String>,
    pub scenes: Option<String>,
    pub web_evidence: Option<String>,
    pub log: Option<String>,
    pub harness_traces: Vec<String>,
}

#[derive(Debug, Clone, Serialize)]
pub struct ProjectSummary {
    pub name: String,
    pub path: String,
    pub modified_at: Option<String>,
    pub thumbnail: Option<String>,
    pub is_standard: bool,
    pub primary_beautified: Option<String>,
    pub primary_video: Option<String>,
    pub artifacts: ProjectArtifacts,
    pub badges: ProjectBadges,
}

#[derive(Debug, Clone, Serialize)]
pub struct ProjectScanResponse {
    pub workspace_dir: String,
    pub projects: Vec<ProjectSummary>,
    pub batch_report_path: Option<String>,
    pub batch_log_path: Option<String>,
}

/// Format UNIX epoch seconds as UTC ISO-8601 (`YYYY-MM-DDTHH:MM:SSZ`) using Hinnant's algorithm.
fn unix_secs_to_iso8601_utc(secs: u64) -> String {
    let days = (secs / 86_400) as i64;
    let rem = secs % 86_400;
    let hour = rem / 3600;
    let minute = (rem % 3600) / 60;
    let second = rem % 60;

    let z = days + 719_468;
    let era = if z >= 0 { z } else { z - 146_096 } / 146_097;
    let doe = (z - era * 146_097) as u64;
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let y = (yoe as i64) + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    let year = if m <= 2 { y + 1 } else { y };
    format!(
        "{:04}-{:02}-{:02}T{:02}:{:02}:{:02}Z",
        year, m, d, hour, minute, second
    )
}

fn mtime_secs(meta: &fs::Metadata) -> u64 {
    meta.modified()
        .ok()
        .and_then(|t| t.duration_since(UNIX_EPOCH).ok())
        .map(|d| d.as_secs())
        .unwrap_or(0)
}

fn normalized_display_path(path: &Path) -> String {
    let raw = path.to_string_lossy().to_string();
    #[cfg(windows)]
    {
        if let Some(stripped) = raw.strip_prefix(r"\\?\") {
            return stripped.to_string();
        }
    }
    raw
}

fn canonical_path_string(path: &Path) -> String {
    match fs::canonicalize(path) {
        Ok(c) => normalized_display_path(&c),
        Err(_) => normalized_display_path(path),
    }
}

fn collect_harness_traces(dir: &Path) -> Vec<String> {
    let jobs_root = dir.join(".asr_work").join("harness_jobs");
    if !jobs_root.is_dir() {
        return Vec::new();
    }
    let mut hits: Vec<(u64, String)> = Vec::new();
    let Ok(job_iter) = fs::read_dir(&jobs_root) else {
        return Vec::new();
    };
    for job_entry in job_iter.flatten() {
        let job_path = job_entry.path();
        if !job_path.is_dir() {
            continue;
        }
        let Ok(run_iter) = fs::read_dir(&job_path) else {
            continue;
        };
        for run_entry in run_iter.flatten() {
            let run_path = run_entry.path();
            if !run_path.is_dir() {
                continue;
            }
            let Ok(file_iter) = fs::read_dir(&run_path) else {
                continue;
            };
            for file_entry in file_iter.flatten() {
                let fpath = file_entry.path();
                let fname = file_entry.file_name().to_string_lossy().to_string();
                if fname.starts_with("trace_") && fname.ends_with(".md") && fpath.is_file() {
                    let ts = file_entry.metadata().map(|m| mtime_secs(&m)).unwrap_or(0);
                    hits.push((ts, normalized_display_path(&fpath)));
                }
            }
        }
    }
    hits.sort_by_key(|a| std::cmp::Reverse(a.0));
    hits.into_iter().take(10).map(|(_, p)| p).collect()
}

fn classify_project_dir(
    directory: &Path,
    is_workspace_root: bool,
    only_standard: bool,
) -> Option<ProjectSummary> {
    if !directory.is_dir() {
        return None;
    }
    let resolved_dir = PathBuf::from(canonical_path_string(directory));
    let mut entries: Vec<fs::DirEntry> = fs::read_dir(&resolved_dir).ok()?.flatten().collect();
    entries.sort_by(|a, b| {
        a.file_name()
            .to_string_lossy()
            .to_ascii_lowercase()
            .cmp(&b.file_name().to_string_lossy().to_ascii_lowercase())
    });

    let mut beautified_jsons = Vec::new();
    let mut asr_jsons = Vec::new();
    let mut videos: Vec<ProjectVideoItem> = Vec::new();
    let mut ass_files = Vec::new();
    let mut srt_files = Vec::new();
    let mut descriptions = Vec::new();
    let mut glossary: Option<String> = None;
    let mut source_review: Option<String> = None;
    let mut scenes: Option<String> = None;
    let mut web_evidence: Option<String> = None;
    let mut log_file: Option<String> = None;
    let mut thumbnail: Option<String> = None;
    let mut has_info_json = false;
    let mut has_stage_cache_json = false;
    let mut has_asr_work = false;
    let mut latest_mtime: u64 = 0;

    for entry in entries {
        let name = entry.file_name().to_string_lossy().to_string();
        let entry_path = entry.path();
        if name == ".asr_work" {
            has_asr_work = entry_path.is_dir();
            continue;
        }
        let Ok(meta) = entry.metadata() else {
            continue;
        };
        if !meta.is_file() {
            continue;
        }
        latest_mtime = latest_mtime.max(mtime_secs(&meta));
        let lower = name.to_ascii_lowercase();
        let full_str = normalized_display_path(&entry_path);

        if lower == "glossary.md" {
            glossary = Some(full_str);
        } else if lower == "subtitle-translation.log" {
            log_file = Some(full_str);
        } else if lower.ends_with(".beautified.json") {
            beautified_jsons.push(full_str);
        } else if lower.ends_with(".source_review.json") {
            source_review = Some(full_str);
        } else if lower.ends_with(".scenes.json") {
            scenes = Some(full_str);
        } else if lower.ends_with(".web_evidence.json") {
            web_evidence = Some(full_str);
        } else if lower.ends_with(".info.json") {
            has_info_json = true;
        } else if lower.ends_with(".prepare.json") || lower.ends_with(".asr.json") {
            has_stage_cache_json = true;
        } else if lower.ends_with(".json") {
            if !IGNORED_NON_ASR_JSONS.contains(&lower.as_str()) {
                asr_jsons.push(full_str);
            }
        } else if lower.ends_with(".ass") {
            if lower != "template.ass" {
                ass_files.push(full_str);
            }
        } else if lower.ends_with(".srt") {
            srt_files.push(full_str);
        } else if lower.ends_with(".description") {
            descriptions.push(full_str);
        } else if let Some(ext_os) = entry_path.extension() {
            let ext = format!(".{}", ext_os.to_string_lossy().to_ascii_lowercase());
            if VIDEO_EXTS.contains(&ext.as_str()) {
                let role = if lower.contains(".original.") {
                    "original"
                } else if lower.contains("burned") {
                    "burned"
                } else {
                    "edit"
                };
                videos.push(ProjectVideoItem {
                    name,
                    path: full_str,
                    ext,
                    size: meta.len(),
                    role: role.to_string(),
                });
            } else if IMAGE_EXTS.contains(&ext.as_str()) && thumbnail.is_none() {
                thumbnail = Some(full_str);
            }
        }
    }

    let harness_traces = if has_asr_work {
        collect_harness_traces(&resolved_dir)
    } else {
        Vec::new()
    };

    let has_core_pipeline_artifact = !beautified_jsons.is_empty()
        || !asr_jsons.is_empty()
        || glossary.is_some()
        || source_review.is_some()
        || scenes.is_some()
        || web_evidence.is_some()
        || log_file.is_some()
        || !harness_traces.is_empty()
        || has_asr_work
        || has_stage_cache_json;

    let has_downloaded_project =
        !is_workspace_root && !videos.is_empty() && (has_info_json || !descriptions.is_empty());
    let is_standard = has_core_pipeline_artifact || has_downloaded_project;

    if only_standard {
        if !is_standard {
            return None;
        }
    } else if beautified_jsons.is_empty()
        && asr_jsons.is_empty()
        && videos.is_empty()
        && ass_files.is_empty()
        && glossary.is_none()
        && descriptions.is_empty()
    {
        return None;
    }

    videos.sort_by(|a, b| {
        let score = |v: &ProjectVideoItem| -> (u8, String) {
            let ext_s = if v.ext == ".mp4" || v.ext == ".webm" { 0 } else { 1 };
            let role_s = match v.role.as_str() {
                "edit" => 0,
                "original" => 1,
                "burned" => 2,
                _ => 3,
            };
            (role_s * 2 + ext_s, v.name.to_ascii_lowercase())
        };
        score(a).cmp(&score(b))
    });

    let primary_beautified = beautified_jsons.first().cloned();
    let primary_video = videos.first().map(|v| v.path.clone());
    let badges = ProjectBadges {
        has_video: !videos.is_empty(),
        has_asr: !asr_jsons.is_empty(),
        has_glossary: glossary.is_some(),
        has_beautified: !beautified_jsons.is_empty(),
        has_ass: !ass_files.is_empty(),
        has_scenes: scenes.is_some(),
        has_harness_trace: !harness_traces.is_empty(),
    };
    let artifacts = ProjectArtifacts {
        beautified_jsons,
        asr_jsons,
        videos,
        ass_files,
        srt_files,
        descriptions,
        glossary,
        source_review,
        scenes,
        web_evidence,
        log: log_file,
        harness_traces,
    };

    let dir_name = resolved_dir
        .file_name()
        .map(|s| s.to_string_lossy().to_string())
        .unwrap_or_else(|| normalized_display_path(&resolved_dir));

    let modified_at = if latest_mtime > 0 {
        Some(unix_secs_to_iso8601_utc(latest_mtime))
    } else {
        None
    };

    Some(ProjectSummary {
        name: dir_name,
        path: normalized_display_path(&resolved_dir),
        modified_at,
        thumbnail,
        is_standard,
        primary_beautified,
        primary_video,
        artifacts,
        badges,
    })
}

pub fn scan_projects(workspace_dir: &Path, only_standard: bool) -> Result<ProjectScanResponse, String> {
    if !workspace_dir.is_dir() {
        return Err(format!("工作区目录不存在: {}", workspace_dir.display()));
    }
    let root = PathBuf::from(canonical_path_string(workspace_dir));
    let mut projects: Vec<ProjectSummary> = Vec::new();

    if let Some(root_proj) = classify_project_dir(&root, true, only_standard) {
        projects.push(root_proj);
    }

    if let Ok(read_iter) = fs::read_dir(&root) {
        let mut subdirs: Vec<PathBuf> = read_iter
            .flatten()
            .filter_map(|e| {
                let p = e.path();
                let name = e.file_name().to_string_lossy().to_string();
                if p.is_dir() && !name.starts_with('.') && !SKIP_SCAN_DIRS.contains(&name.as_str()) {
                    Some(p)
                } else {
                    None
                }
            })
            .collect();
        subdirs.sort_by(|a, b| {
            a.file_name()
                .unwrap_or_default()
                .to_string_lossy()
                .to_ascii_lowercase()
                .cmp(
                    &b.file_name()
                        .unwrap_or_default()
                        .to_string_lossy()
                        .to_ascii_lowercase(),
                )
        });
        for sub in subdirs {
            if let Some(proj) = classify_project_dir(&sub, false, only_standard) {
                projects.push(proj);
            }
        }
    }

    projects.sort_by(|a, b| {
        let ka = a.modified_at.as_deref().unwrap_or("");
        let kb = b.modified_at.as_deref().unwrap_or("");
        kb.cmp(ka)
    });

    let batch_report = root.join("batch-result.json");
    let batch_log = root.join("batch-result.log");

    Ok(ProjectScanResponse {
        workspace_dir: normalized_display_path(&root),
        projects,
        batch_report_path: batch_report
            .is_file()
            .then(|| normalized_display_path(&batch_report)),
        batch_log_path: batch_log
            .is_file()
            .then(|| normalized_display_path(&batch_log)),
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::time::SystemTime;

    fn make_temp_workspace(prefix: &str) -> PathBuf {
        let nanos = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map(|d| d.as_nanos())
            .unwrap_or(0);
        let dir = std::env::temp_dir().join(format!("{}_{}_{}", prefix, std::process::id(), nanos));
        fs::create_dir_all(&dir).expect("create temp workspace");
        dir
    }

    #[test]
    fn unix_secs_formats_known_epochs() {
        assert_eq!(unix_secs_to_iso8601_utc(0), "1970-01-01T00:00:00Z");
        assert_eq!(unix_secs_to_iso8601_utc(1_700_000_000), "2023-11-14T22:13:20Z");
    }

    #[test]
    fn scan_projects_classifies_standard_and_skips_non_project_dirs() {
        let ws = make_temp_workspace("subflow_rust_scanner");
        let p1 = ws.join("Episode_01");
        fs::create_dir_all(&p1).unwrap();
        fs::write(p1.join("ep01.beautified.json"), "{}").unwrap();
        fs::write(p1.join("ep01.original.mkv"), b"vid").unwrap();
        fs::write(p1.join("ep01.mp4"), b"edit").unwrap();
        fs::write(p1.join("glossary.md"), "# terms").unwrap();
        fs::write(p1.join("ep01.scenes.json"), "{}").unwrap();

        let empty_dir = ws.join("Random_Empty");
        fs::create_dir_all(&empty_dir).unwrap();
        fs::write(empty_dir.join("notes.txt"), "hello").unwrap();

        let res = scan_projects(&ws, true).expect("scan projects");
        assert_eq!(res.projects.len(), 1);
        let proj = &res.projects[0];
        assert_eq!(proj.name, "Episode_01");
        assert!(proj.badges.has_beautified);
        assert!(proj.badges.has_glossary);
        assert!(proj.badges.has_scenes);
        assert!(proj.badges.has_video);
        assert!(proj.primary_video.as_deref().unwrap_or("").ends_with("ep01.mp4"));

        let _ = fs::remove_dir_all(&ws);
    }
}
