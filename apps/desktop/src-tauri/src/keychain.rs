//! Native OS keychain secret vault (Windows Credential Manager, macOS Keychain, Linux secret-tool).
//!
//! Restricts keys to strict uppercase env-style secret identifiers (`^[A-Z][A-Z0-9_]{1,63}$`)
//! so the WebView cannot probe arbitrary OS credentials outside the `SubFlowParakeet/` namespace.

use serde::Serialize;

const SERVICE_PREFIX: &str = "SubFlowParakeet";

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct KeychainStatus {
    pub available: bool,
    pub backend_label: String,
    pub platform: String,
}

pub fn validate_secret_key(raw: &str) -> Result<String, String> {
    let key = raw.trim();
    if key.len() < 2 || key.len() > 64 {
        return Err("密钥名长度必须在 2~64 个字符之间".to_string());
    }
    let bytes = key.as_bytes();
    if !bytes[0].is_ascii_uppercase() {
        return Err("密钥名必须以大写英文字母开头".to_string());
    }
    if !bytes
        .iter()
        .all(|b| b.is_ascii_uppercase() || b.is_ascii_digit() || *b == b'_')
    {
        return Err("密钥名仅允许大写字母、数字与下划线".to_string());
    }
    Ok(key.to_string())
}

#[cfg(not(target_os = "macos"))]
fn target_name_for(key: &str) -> String {
    format!("{}/{}", SERVICE_PREFIX, key)
}

#[cfg(windows)]
mod platform_impl {
    use super::{target_name_for, KeychainStatus};
    use std::ffi::c_void;
    use std::ptr;

    const CRED_TYPE_GENERIC: u32 = 1;
    const CRED_PERSIST_LOCAL_MACHINE: u32 = 2;
    const ERROR_NOT_FOUND: u32 = 1168;

    #[repr(C)]
    struct FileTime {
        dw_low_date_time: u32,
        dw_high_date_time: u32,
    }

    #[repr(C)]
    struct CredentialW {
        flags: u32,
        cred_type: u32,
        target_name: *mut u16,
        comment: *mut u16,
        last_written: FileTime,
        credential_blob_size: u32,
        credential_blob: *mut u8,
        persist: u32,
        attribute_count: u32,
        attributes: *mut c_void,
        target_alias: *mut u16,
        user_name: *mut u16,
    }

    #[link(name = "advapi32")]
    extern "system" {
        fn CredWriteW(credential: *const CredentialW, flags: u32) -> i32;
        fn CredReadW(
            target_name: *const u16,
            cred_type: u32,
            flags: u32,
            credential: *mut *mut CredentialW,
        ) -> i32;
        fn CredDeleteW(target_name: *const u16, cred_type: u32, flags: u32) -> i32;
        fn CredFree(buffer: *mut c_void);
    }

    #[link(name = "kernel32")]
    extern "system" {
        fn GetLastError() -> u32;
    }

    fn to_wide_null(s: &str) -> Vec<u16> {
        s.encode_utf16().chain(std::iter::once(0)).collect()
    }

    pub fn status() -> KeychainStatus {
        KeychainStatus {
            available: true,
            backend_label: "Windows 凭据管理器 (DPAPI)".to_string(),
            platform: "windows".to_string(),
        }
    }

    pub fn set_secret(key: &str, value: &str) -> Result<(), String> {
        let mut target_w = to_wide_null(&target_name_for(key));
        let mut user_w = to_wide_null(key);
        let mut blob = value.as_bytes().to_vec();
        if blob.len() > 2560 {
            return Err("密钥长度超过 Windows 凭据管理器限制".to_string());
        }
        let cred = CredentialW {
            flags: 0,
            cred_type: CRED_TYPE_GENERIC,
            target_name: target_w.as_mut_ptr(),
            comment: ptr::null_mut(),
            last_written: FileTime {
                dw_low_date_time: 0,
                dw_high_date_time: 0,
            },
            credential_blob_size: blob.len() as u32,
            credential_blob: if blob.is_empty() {
                ptr::null_mut()
            } else {
                blob.as_mut_ptr()
            },
            persist: CRED_PERSIST_LOCAL_MACHINE,
            attribute_count: 0,
            attributes: ptr::null_mut(),
            target_alias: ptr::null_mut(),
            user_name: user_w.as_mut_ptr(),
        };
        let ok = unsafe { CredWriteW(&cred, 0) };
        if ok == 0 {
            let err = unsafe { GetLastError() };
            return Err(format!("写入 Windows 凭据管理器失败 (code {})", err));
        }
        Ok(())
    }

    pub fn get_secret(key: &str) -> Result<Option<String>, String> {
        let target_w = to_wide_null(&target_name_for(key));
        let mut cred_ptr: *mut CredentialW = ptr::null_mut();
        let ok = unsafe { CredReadW(target_w.as_ptr(), CRED_TYPE_GENERIC, 0, &mut cred_ptr) };
        if ok == 0 {
            let err = unsafe { GetLastError() };
            if err == ERROR_NOT_FOUND {
                return Ok(None);
            }
            return Err(format!("读取 Windows 凭据管理器失败 (code {})", err));
        }
        let result = unsafe {
            let cred = &*cred_ptr;
            if cred.credential_blob.is_null() || cred.credential_blob_size == 0 {
                Ok(Some(String::new()))
            } else {
                let slice =
                    std::slice::from_raw_parts(cred.credential_blob, cred.credential_blob_size as usize);
                String::from_utf8(slice.to_vec())
                    .map(Some)
                    .map_err(|_| "凭据内容不是有效的 UTF-8 文本".to_string())
            }
        };
        unsafe {
            CredFree(cred_ptr as *mut c_void);
        }
        result
    }

    pub fn delete_secret(key: &str) -> Result<bool, String> {
        let target_w = to_wide_null(&target_name_for(key));
        let ok = unsafe { CredDeleteW(target_w.as_ptr(), CRED_TYPE_GENERIC, 0) };
        if ok == 0 {
            let err = unsafe { GetLastError() };
            if err == ERROR_NOT_FOUND {
                return Ok(false);
            }
            return Err(format!("删除 Windows 凭据失败 (code {})", err));
        }
        Ok(true)
    }
}

#[cfg(target_os = "macos")]
mod platform_impl {
    use super::{KeychainStatus, SERVICE_PREFIX};
    use std::process::Command;

    pub fn status() -> KeychainStatus {
        KeychainStatus {
            available: std::path::Path::new("/usr/bin/security").is_file(),
            backend_label: "macOS Keychain".to_string(),
            platform: "macos".to_string(),
        }
    }

    pub fn set_secret(key: &str, value: &str) -> Result<(), String> {
        let out = Command::new("/usr/bin/security")
            .args([
                "add-generic-password",
                "-U",
                "-s",
                SERVICE_PREFIX,
                "-a",
                key,
                "-w",
                value,
            ])
            .output()
            .map_err(|e| format!("调用 macOS Keychain 失败: {}", e))?;
        if !out.status.success() {
            return Err(String::from_utf8_lossy(&out.stderr).trim().to_string());
        }
        Ok(())
    }

    pub fn get_secret(key: &str) -> Result<Option<String>, String> {
        let out = Command::new("/usr/bin/security")
            .args(["find-generic-password", "-s", SERVICE_PREFIX, "-a", key, "-w"])
            .output()
            .map_err(|e| format!("读取 macOS Keychain 失败: {}", e))?;
        if !out.status.success() {
            return Ok(None);
        }
        Ok(Some(
            String::from_utf8_lossy(&out.stdout)
                .trim_end_matches(&['\r', '\n'][..])
                .to_string(),
        ))
    }

    pub fn delete_secret(key: &str) -> Result<bool, String> {
        let out = Command::new("/usr/bin/security")
            .args(["delete-generic-password", "-s", SERVICE_PREFIX, "-a", key])
            .output()
            .map_err(|e| format!("删除 macOS Keychain 失败: {}", e))?;
        Ok(out.status.success())
    }
}

#[cfg(all(unix, not(target_os = "macos")))]
mod platform_impl {
    use super::{target_name_for, KeychainStatus, SERVICE_PREFIX};
    use std::io::Write;
    use std::process::{Command, Stdio};

    fn has_secret_tool() -> bool {
        Command::new("secret-tool")
            .arg("--version")
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .status()
            .map(|s| s.success())
            .unwrap_or(false)
    }

    pub fn status() -> KeychainStatus {
        KeychainStatus {
            available: has_secret_tool(),
            backend_label: "Linux Secret Service (secret-tool)".to_string(),
            platform: "linux".to_string(),
        }
    }

    pub fn set_secret(key: &str, value: &str) -> Result<(), String> {
        let mut child = Command::new("secret-tool")
            .args([
                "store",
                "--label",
                &target_name_for(key),
                "service",
                SERVICE_PREFIX,
                "account",
                key,
            ])
            .stdin(Stdio::piped())
            .stdout(Stdio::null())
            .stderr(Stdio::piped())
            .spawn()
            .map_err(|e| format!("调用 secret-tool 失败: {}", e))?;
        if let Some(mut stdin) = child.stdin.take() {
            let _ = stdin.write_all(value.as_bytes());
        }
        let out = child
            .wait_with_output()
            .map_err(|e| format!("等待 secret-tool 失败: {}", e))?;
        if !out.status.success() {
            return Err(String::from_utf8_lossy(&out.stderr).trim().to_string());
        }
        Ok(())
    }

    pub fn get_secret(key: &str) -> Result<Option<String>, String> {
        let out = Command::new("secret-tool")
            .args(["lookup", "service", SERVICE_PREFIX, "account", key])
            .output()
            .map_err(|e| format!("读取 secret-tool 失败: {}", e))?;
        if !out.status.success() {
            return Ok(None);
        }
        Ok(Some(
            String::from_utf8_lossy(&out.stdout)
                .trim_end_matches(&['\r', '\n'][..])
                .to_string(),
        ))
    }

    pub fn delete_secret(key: &str) -> Result<bool, String> {
        let out = Command::new("secret-tool")
            .args(["clear", "service", SERVICE_PREFIX, "account", key])
            .output()
            .map_err(|e| format!("删除 secret-tool 失败: {}", e))?;
        Ok(out.status.success())
    }
}

pub fn status() -> KeychainStatus {
    platform_impl::status()
}

pub fn set_secret(key: &str, value: &str) -> Result<(), String> {
    let valid = validate_secret_key(key)?;
    platform_impl::set_secret(&valid, value)
}

pub fn get_secret(key: &str) -> Result<Option<String>, String> {
    let valid = validate_secret_key(key)?;
    platform_impl::get_secret(&valid)
}

pub fn delete_secret(key: &str) -> Result<bool, String> {
    let valid = validate_secret_key(key)?;
    platform_impl::delete_secret(&valid)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn validate_secret_key_accepts_env_keys_and_rejects_injection() {
        assert_eq!(validate_secret_key("OPENAI_API_KEY").unwrap(), "OPENAI_API_KEY");
        assert_eq!(validate_secret_key("DEEPSEEK_API_KEY_2").unwrap(), "DEEPSEEK_API_KEY_2");
        assert!(validate_secret_key("").is_err());
        assert!(validate_secret_key("a").is_err());
        assert!(validate_secret_key("lowercase_key").is_err());
        assert!(validate_secret_key("BAD/PATH").is_err());
        assert!(validate_secret_key("BAD;CMD").is_err());
    }

    #[cfg(windows)]
    #[test]
    fn windows_credential_manager_round_trip() {
        let probe_key = "SUBFLOW_RUST_UNITTEST_KEYCHAIN_PROBE";
        let _ = delete_secret(probe_key);
        assert_eq!(get_secret(probe_key).unwrap(), None);

        set_secret(probe_key, "demo-vault-roundtrip-value").expect("write credential");
        assert_eq!(
            get_secret(probe_key).expect("read credential").as_deref(),
            Some("demo-vault-roundtrip-value")
        );
        assert!(delete_secret(probe_key).expect("delete credential"));
        assert_eq!(get_secret(probe_key).expect("read after delete"), None);
    }
}
