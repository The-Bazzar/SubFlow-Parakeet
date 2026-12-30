//! Native GitHub Releases update checker with SemVer comparison and proxy support.

use serde::{Deserialize, Serialize};
use std::process::{Command, Stdio};

#[cfg(windows)]
use std::os::windows::process::CommandExt;

#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;

const DEFAULT_RELEASES_API: &str =
    "https://api.github.com/repos/The-Bazzar/SubFlow-Parakeet/releases/latest";

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct AppUpdateAsset {
    pub name: String,
    pub size: u64,
    pub download_url: String,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct AppUpdateInfo {
    pub current_version: String,
    pub latest_version: String,
    pub update_available: bool,
    pub release_url: String,
    pub release_notes: String,
    pub published_at: String,
    pub assets: Vec<AppUpdateAsset>,
}

#[derive(Debug, Deserialize)]
struct GithubAsset {
    name: Option<String>,
    size: Option<u64>,
    browser_download_url: Option<String>,
}

#[derive(Debug, Deserialize)]
struct GithubRelease {
    tag_name: Option<String>,
    html_url: Option<String>,
    body: Option<String>,
    published_at: Option<String>,
    assets: Option<Vec<GithubAsset>>,
}

pub fn parse_semver_tuple(raw: &str) -> Option<(u64, u64, u64)> {
    let trimmed = raw.trim().trim_start_matches(['v', 'V']);
    let main_part = trimmed.split(['-', '+']).next()?;
    let mut parts = main_part.split('.');
    let major = parts.next()?.parse::<u64>().ok()?;
    let minor = parts.next().unwrap_or("0").parse::<u64>().ok()?;
    let patch = parts.next().unwrap_or("0").parse::<u64>().ok()?;
    Some((major, minor, patch))
}

pub fn is_newer_version(current: &str, latest: &str) -> bool {
    match (parse_semver_tuple(current), parse_semver_tuple(latest)) {
        (Some(cur), Some(lat)) => lat > cur,
        _ => false,
    }
}

pub fn parse_github_release_json(current_version: &str, raw_json: &str) -> Result<AppUpdateInfo, String> {
    let parsed: GithubRelease =
        serde_json::from_str(raw_json).map_err(|e| format!("解析 GitHub Release JSON 失败: {}", e))?;
    let tag = parsed.tag_name.unwrap_or_default().trim().to_string();
    let latest_clean = tag.trim_start_matches(['v', 'V']).to_string();
    let assets = parsed
        .assets
        .unwrap_or_default()
        .into_iter()
        .filter_map(|a| {
            let name = a.name?;
            let download_url = a.browser_download_url?;
            Some(AppUpdateAsset {
                name,
                size: a.size.unwrap_or(0),
                download_url,
            })
        })
        .collect();

    Ok(AppUpdateInfo {
        current_version: current_version.to_string(),
        latest_version: latest_clean.clone(),
        update_available: is_newer_version(current_version, &latest_clean),
        release_url: parsed
            .html_url
            .unwrap_or_else(|| "https://github.com/The-Bazzar/SubFlow-Parakeet/releases".to_string()),
        release_notes: parsed.body.unwrap_or_default().chars().take(1500).collect(),
        published_at: parsed.published_at.unwrap_or_default(),
        assets,
    })
}

pub fn check_latest_release(proxy_url: Option<&str>) -> Result<AppUpdateInfo, String> {
    let current = env!("CARGO_PKG_VERSION");
    let effective_proxy = proxy_url
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .map(str::to_string)
        .or_else(|| {
            std::env::var("HTTPS_PROXY")
                .or_else(|_| std::env::var("HTTP_PROXY"))
                .ok()
                .map(|s| s.trim().to_string())
                .filter(|s| !s.is_empty())
        });

    #[cfg(windows)]
    let curl_bin = "curl.exe";
    #[cfg(not(windows))]
    let curl_bin = "curl";

    let mut cmd = Command::new(curl_bin);
    cmd.args([
        "-fsSL",
        "--connect-timeout",
        "6",
        "--max-time",
        "12",
        "-H",
        "Accept: application/vnd.github+json",
        "-H",
        &format!("User-Agent: SubFlow-Parakeet/{}", current),
    ]);
    if let Some(p_url) = effective_proxy {
        cmd.args(["-x", &p_url]);
    }
    cmd.arg(DEFAULT_RELEASES_API)
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());

    #[cfg(windows)]
    cmd.creation_flags(CREATE_NO_WINDOW);

    let out = cmd
        .output()
        .map_err(|e| format!("无法调用 curl 检查更新: {}", e))?;
    if !out.status.success() {
        let err_tail = String::from_utf8_lossy(&out.stderr).trim().to_string();
        return Err(format!("检查更新失败: {}", err_tail));
    }
    let body = String::from_utf8(out.stdout)
        .map_err(|_| "更新接口返回了无效的 UTF-8 响应".to_string())?;
    parse_github_release_json(current, &body)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn semver_comparison_handles_v_prefix_and_prerelease() {
        assert_eq!(parse_semver_tuple("v4.2.2"), Some((4, 2, 2)));
        assert_eq!(parse_semver_tuple("5.0.0-beta.1"), Some((5, 0, 0)));
        assert!(is_newer_version("4.2.2", "v4.3.0"));
        assert!(is_newer_version("4.2.2", "5.0.0"));
        assert!(!is_newer_version("4.2.2", "v4.2.2"));
        assert!(!is_newer_version("5.0.0", "v4.9.9"));
    }

    #[test]
    fn parse_github_release_extracts_version_and_assets() {
        let sample = r#"{
            "tag_name": "v5.0.0",
            "html_url": "https://github.com/The-Bazzar/SubFlow-Parakeet/releases/tag/v5.0.0",
            "body": "Major v5 release",
            "published_at": "2026-12-28T08:00:00Z",
            "assets": [
                {
                    "name": "SubFlow-Parakeet-5.0.0-x64-setup.exe",
                    "size": 12345678,
                    "browser_download_url": "https://example.com/setup.exe"
                }
            ]
        }"#;
        let info = parse_github_release_json("4.2.2", sample).expect("parse release");
        assert_eq!(info.latest_version, "5.0.0");
        assert!(info.update_available);
        assert_eq!(info.assets.len(), 1);
        assert_eq!(info.assets[0].name, "SubFlow-Parakeet-5.0.0-x64-setup.exe");
    }
}
