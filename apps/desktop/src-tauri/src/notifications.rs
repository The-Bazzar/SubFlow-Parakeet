//! Native cross-platform desktop notifications (Windows WinRT Toast, macOS osascript, Linux notify-send).

use std::process::{Command, Stdio};

#[cfg(windows)]
use std::os::windows::process::CommandExt;

#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;

fn sanitize_single_line(raw: &str, max_chars: usize) -> String {
    raw.chars()
        .map(|c| if c.is_control() { ' ' } else { c })
        .take(max_chars)
        .collect::<String>()
        .trim()
        .to_string()
}

#[cfg(windows)]
fn escape_xml(input: &str) -> String {
    input
        .replace('&', "&amp;")
        .replace('<', "&lt;")
        .replace('>', "&gt;")
        .replace('"', "&quot;")
        .replace('\'', "&apos;")
}

#[cfg(windows)]
fn build_windows_toast_script(title: &str, body: &str) -> String {
    let xml_title = escape_xml(title).replace('\'', "''");
    let xml_body = escape_xml(body).replace('\'', "''");
    format!(
        "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null; \
         [Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] > $null; \
         $xml = New-Object Windows.Data.Xml.Dom.XmlDocument; \
         $xml.LoadXml('<toast><visual><binding template=\"ToastGeneric\"><text>{}</text><text>{}</text></binding></visual></toast>'); \
         $toast = [Windows.UI.Notifications.ToastNotification]::new($xml); \
         [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('SubFlow Parakeet').Show($toast);",
        xml_title, xml_body
    )
}

pub fn send_notification(title: &str, body: &str) -> Result<bool, String> {
    let clean_title = sanitize_single_line(title, 120);
    let clean_body = sanitize_single_line(body, 280);
    if clean_title.is_empty() && clean_body.is_empty() {
        return Ok(false);
    }

    #[cfg(windows)]
    {
        let script = build_windows_toast_script(&clean_title, &clean_body);
        let shell = if std::process::Command::new("pwsh")
            .arg("-Version")
            .creation_flags(CREATE_NO_WINDOW)
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .status()
            .map(|s| s.success())
            .unwrap_or(false)
        {
            "pwsh"
        } else {
            "powershell"
        };
        let spawned = Command::new(shell)
            .args(["-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-Command", &script])
            .creation_flags(CREATE_NO_WINDOW)
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .spawn();
        Ok(spawned.is_ok())
    }

    #[cfg(target_os = "macos")]
    {
        let esc = |s: &str| s.replace('\\', "\\\\").replace('"', "\\\"");
        let script = format!(
            "display notification \"{}\" with title \"{}\"",
            esc(&clean_body),
            esc(&clean_title)
        );
        let spawned = Command::new("/usr/bin/osascript")
            .args(["-e", &script])
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .spawn();
        Ok(spawned.is_ok())
    }

    #[cfg(all(unix, not(target_os = "macos")))]
    {
        let spawned = Command::new("notify-send")
            .args(["-a", "SubFlow Parakeet", &clean_title, &clean_body])
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .spawn();
        Ok(spawned.is_ok())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn sanitize_strips_control_chars_and_bounds_length() {
        assert_eq!(sanitize_single_line("Hello\n\r\tWorld", 50), "Hello   World");
        assert_eq!(sanitize_single_line("abcdef", 3), "abc");
    }

    #[cfg(windows)]
    #[test]
    fn windows_toast_script_escapes_xml_and_quotes() {
        let script = build_windows_toast_script("A & <B>", "Done 'ok'");
        assert!(script.contains("A &amp; &lt;B&gt;"));
        assert!(script.contains("&apos;"));
    }
}
