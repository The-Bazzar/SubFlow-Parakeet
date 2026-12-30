import type { SettingsSection } from "./types";

export interface SettingsSearchEntry {
  id: string;
  section: Exclude<SettingsSection, "advanced">;
  sectionLabel: string;
  title: string;
  description: string;
  keywords: string[];
  envSearch?: string;
  cfgKey?: string;
}

export const SETTINGS_SEARCH_INDEX: SettingsSearchEntry[] = [
  {
    id: "workspace-dirs",
    section: "env",
    sectionLabel: "环境与更新",
    title: "输出工作区与配置根目录",
    description: "切换视频输出文件夹与 --project-dir 配置目录",
    keywords: ["工作区", "目录", "workspace", "project", "路径", "文件夹"],
  },
  {
    id: "asr-mfa-gpu",
    section: "env",
    sectionLabel: "环境与更新",
    title: "ASR 语音识别 / MFA 对轴 / GPU 硬件探测",
    description: "安装修复 Parakeet、Qwen3-ASR、MFA 与查看 NVENC 状态",
    keywords: ["asr", "parakeet", "qwen", "mfa", "gpu", "nvenc", "cuda", "onnx", "语音识别", "对轴"],
  },
  {
    id: "ai-engine-models",
    section: "env",
    sectionLabel: "环境与更新",
    title: "AI 翻译引擎、CLI 安装向导、账号切换与配额",
    description: "一键引导安装 Antigravity / Codex / DeepSeek CLI，管理登录账号与配额，或直连 LLM API",
    keywords: ["ai", "llm", "api", "harness", "agy", "antigravity", "codex", "deepseek", "dsh", "gemini", "openai", "模型", "翻译", "账号", "切换账号", "登录", "退出", "配额", "quota", "oauth", "安装", "向导", "wizard", "npm", "node"],
  },
  {
    id: "external-tools",
    section: "env",
    sectionLabel: "环境与更新",
    title: "外部专业工具（Aegisub / Subtitle Edit / 外部播放器）",
    description: "自动探测或手动配置 Aegisub、Subtitle Edit 与 mpv/PotPlayer/VLC 路径",
    keywords: ["aegisub", "subtitle edit", "potplayer", "vlc", "mpv", "播放器", "打轴", "外部工具", "精校"],
  },
  {
    id: "media-tools-update",
    section: "env",
    sectionLabel: "环境与更新",
    title: "yt-dlp / FFmpeg / mpv / Deno 版本检查与更新",
    description: "一键检测并更新本地媒体工具",
    keywords: ["yt-dlp", "ffmpeg", "mpv", "deno", "更新", "工具", "版本"],
  },
  {
    id: "proxy-ytdlp",
    section: "download",
    sectionLabel: "下载与压制",
    title: "下载代理、连通测速与 yt-dlp 更新通道",
    description: "配置 HTTP/SOCKS 代理、Nightly 通道与 SponsorBlock 广告跳过",
    keywords: ["代理", "proxy", "ytdlp", "yt-dlp", "sponsorblock", "广告", "下载", "测速"],
  },
  {
    id: "burn-encoder",
    section: "download",
    sectionLabel: "下载与压制",
    title: "硬压编码器 (NVENC / x264) 与稳轴画质系数 CQ",
    description: "选择 FFmpeg/mpv 硬压后端与 HEVC/H.264 编码器",
    keywords: ["硬压", "burn", "nvenc", "hevc", "h264", "x264", "cq", "转码", "编码器", "画质"],
  },
  {
    id: "common-workflow",
    section: "common",
    sectionLabel: "常用设置",
    title: "ASR 路由、切窗时长、仅出字幕与标点清洗",
    description: "控制 Parakeet v2/v3 路由、跳过硬压、独立校对与中文标点规范化",
    keywords: ["切窗", "仅出字幕", "跳过硬压", "校对", "proofread", "标点", "清洗", "parakeet", "mfa"],
  },
  {
    id: "ass-styles",
    section: "styles",
    sectionLabel: "字幕样式",
    title: "双语 ASS 字幕样式工作室 (template.ass)",
    description: "16:9 实时预览字号、字体、描边、阴影、磨砂黑底护眼条与成片预设",
    keywords: ["字幕", "ass", "样式", "字号", "描边", "阴影", "底框", "护眼", "template", "配色"],
  },
  {
    id: "appearance-theme",
    section: "appearance",
    sectionLabel: "外观与材质",
    title: "浅色/深色主题、液态玻璃材质、强调色与系统缩放",
    description: "切换跟随系统/浅色/深色、液态玻璃/柔和磨砂/纯净极简材质、强调色盘与 80%–150% 清晰矢量缩放",
    keywords: ["主题", "深色", "浅色", "dark", "light", "强调色", "accent", "缩放", "zoom", "液态玻璃", "玻璃", "材质", "磨砂", "glass", "liquid", "material"],
  },
  {
    id: "appearance-fonts",
    section: "appearance",
    sectionLabel: "外观与材质",
    title: "双源字体系统（内置预设 + 本机已装字体）",
    description: "选择界面无衬线字体与等宽字体，支持实时预览",
    keywords: ["字体", "font", "排版", "霞鹜", "思源", "等宽", "mono", "清晰"],
  },
  {
    id: "appearance-tray-diag",
    section: "appearance",
    sectionLabel: "外观与材质",
    title: "最小化到系统托盘与脱敏诊断包导出",
    description: "配置窗口关闭行为、日志滚屏与一键导出脱敏诊断信息",
    keywords: ["托盘", "tray", "诊断", "导出", "日志", "重置"],
  },
  {
    id: "cfg-providers",
    section: "config_files",
    sectionLabel: "提示词与配置文件",
    title: "providers.json（LLM 接口与默认模型）",
    description: "编辑各家 API Base URL、上下文上限与默认模型列表",
    keywords: ["providers", "json", "接口", "base_url", "模型"],
    cfgKey: "providers",
  },
  {
    id: "cfg-cookies",
    section: "config_files",
    sectionLabel: "提示词与配置文件",
    title: "cookies.txt（下载站点登录凭据）",
    description: "用于 YouTube 会员 / 年龄限制 / 防风控下载",
    keywords: ["cookies", "cookie", "凭据", "登录", "风控", "会员"],
    cfgKey: "cookies",
  },
  {
    id: "cfg-prompts",
    section: "config_files",
    sectionLabel: "提示词与配置文件",
    title: "翻译 / 词表 / 校对 / 断句提示词模板",
    description: "自定义 glossary_prompt / translate_prompt / proofread_prompt / split_prompt",
    keywords: ["prompt", "提示词", "词表", "翻译提示词", "断句", "校对", "markdown"],
    cfgKey: "translate_prompt",
  },
];
