import type { LogLine } from "@/lib/types";

export type DiagnosisCategory = "youtube_auth" | "api_auth" | "disk_space" | "network_proxy";

export type DiagnosisActionKind =
  | "open_download_cookies"
  | "open_env_tools"
  | "open_download_proxy"
  | "open_env_api"
  | "pick_workspace";

export interface DiagnosisAction {
  id: DiagnosisActionKind;
  label: string;
  primary?: boolean;
}

export interface FailureDiagnosis {
  category: DiagnosisCategory;
  title: string;
  summary: string;
  hint?: string;
  actions: DiagnosisAction[];
}

const YOUTUBE_AUTH_RE =
  /sign in to confirm|not a bot|http error 403|403:\s*forbidden|age-restricted|confirm your age|cookies(?:\.txt)?\s*(?:required|expired|invalid)|login required|members-only|video unavailable.*sign in|unable to extract.*player/i;

const API_AUTH_RE =
  /incorrect api key|invalid[_ -]?api[_ -]?key|authenticationerror|unauthorized|http\s*401|status\s*(?:code)?\s*401|insufficient_quota|quota exceeded|api_key.*(?:missing|not set|empty)|未配置.*api|missing.*(?:deepseek|openai|gemini|openrouter)_api_key/i;

const DISK_SPACE_RE =
  /no space left on device|enospc|winerror\s*112|not enough space on the disk|磁盘空间不足|there is not enough space/i;

const NETWORK_PROXY_RE =
  /timed out|readtimeout|connecttimeout|connectionerror|connection refused|connection reset|proxyerror|unable to connect to proxy|failed to establish a new connection|temporary failure in name resolution|getaddrinfo failed|max retries exceeded|huggingface\.co|hf_hub|sslerror|eof occurred in violation of protocol|network is unreachable/i;

function buildDiagnosticCorpus(errorText?: string | null, logLines?: LogLine[]): string {
  const chunks: string[] = [];
  if (errorText && errorText.trim()) {
    chunks.push(errorText.trim());
  }
  if (Array.isArray(logLines) && logLines.length > 0) {
    const tail = logLines.slice(-80);
    for (const line of tail) {
      const lvl = String(line.level || "").toUpperCase();
      const text = (line.text || line.message || line.raw || "").trim();
      if (!text) continue;
      if (lvl === "ERROR" || lvl === "CRITICAL" || lvl === "WARNING" || tail.length <= 20) {
        chunks.push(text);
      }
    }
    if (chunks.length <= 1) {
      for (const line of tail.slice(-20)) {
        const text = (line.text || line.message || line.raw || "").trim();
        if (text) chunks.push(text);
      }
    }
  }
  return chunks.join("\n");
}

/**
 * Inspect job failure summary and recent error logs to surface actionable Chinese recovery guidance.
 * Returns null when the failure does not match a known high-frequency environment issue.
 */
export function diagnoseJobFailure(
  errorText?: string | null,
  logLines?: LogLine[]
): FailureDiagnosis | null {
  const corpus = buildDiagnosticCorpus(errorText, logLines);
  if (!corpus) return null;

  if (YOUTUBE_AUTH_RE.test(corpus)) {
    return {
      category: "youtube_auth",
      title: "YouTube 下载被风控拦截或需要登录（403 / Cookies）",
      summary: "YouTube 经常要求校验登录态或新版解析规则，开启浏览器 Cookies 并更新 yt-dlp 到 Nightly 通道通常可立即解决。",
      actions: [
        { id: "open_download_cookies", label: "去配置浏览器 Cookies", primary: true },
        { id: "open_env_tools", label: "更新 yt-dlp 到 Nightly" },
      ],
    };
  }

  if (API_AUTH_RE.test(corpus)) {
    return {
      category: "api_auth",
      title: "AI 翻译 API Key 无效、未填写或额度不足",
      summary: "当前模型提供商返回了认证或额度错误，请核对已选厂商对应的 API Key 并使用「测试连接」验证。",
      actions: [{ id: "open_env_api", label: "去填写 / 测试 API Key", primary: true }],
    };
  }

  if (DISK_SPACE_RE.test(corpus)) {
    return {
      category: "disk_space",
      title: "磁盘剩余空间不足",
      summary: "视频下载、转码或语音模型缓存可能占满了当前盘符，建议将输出工作区改到空间充裕的硬盘。",
      hint: "提示：若需迁移语音识别模型缓存（避免占满 C 盘），可在系统环境变量中设置 HF_HOME（如 D:\\HF_Cache）。",
      actions: [{ id: "pick_workspace", label: "更改输出工作区目录", primary: true }],
    };
  }

  if (NETWORK_PROXY_RE.test(corpus)) {
    return {
      category: "network_proxy",
      title: "网络连接超时或代理未通（HuggingFace / 视频源 / API）",
      summary: "国内直连 HuggingFace、YouTube 或海外 API 容易超时，建议开启本地代理并测速，或检查代理端口是否正确。",
      hint: "提示：常见代理端口如 http://127.0.0.1:7890；若仅模型下载慢，也可在安装/环境变量中配置 HF_ENDPOINT=https://hf-mirror.com。",
      actions: [{ id: "open_download_proxy", label: "去配置并测试网络代理", primary: true }],
    };
  }

  return null;
}
