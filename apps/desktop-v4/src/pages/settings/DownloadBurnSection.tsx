import * as React from "react";
import { AlertTriangle, CheckCircle2, Cookie, FolderOpen, Globe, Loader2, Save, ShieldCheck, Wifi } from "lucide-react";
import { toast } from "sonner";
import { FloatingSaveBar } from "@/components/settings/FloatingSaveBar";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectGroup, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { COOKIE_BROWSERS, formatBrowserSpec, parseBrowserSpec } from "@/lib/cookies";
import { getPlatform } from "@/lib/platform";
import { registerSettingsSaver } from "@/lib/settingsSaveBus";
import { useWorkbenchStore } from "@/stores/useWorkbenchStore";

const DL_KEYS = [
  "YTDLP_PROXY",
  "YTDLP_PROXY_ENABLED",
  "YTDLP_UPDATE_CHANNEL",
  "YTDLP_SPONSORBLOCK_MODE",
  "YTDLP_COOKIES_MODE",
  "YTDLP_COOKIES_BROWSER",
  "YTDLP_COOKIES_FILE",
  "BURN_BACKEND",
  "BURN_OVC",
  "PREPARE_VIDEO_ENCODER",
  "PREPARE_VIDEO_CQ",
  "PREPARE_AUDIO_CODEC",
];

interface CookieTestFeedback {
  ok: boolean;
  summary: string;
  hint: string;
}

function isOn(v?: string): boolean {
  return ["1", "true", "yes", "on"].includes((v || "0").toLowerCase());
}

export function DownloadBurnSection() {
  const api = useWorkbenchStore((s) => s.api);
  const refreshHealth = useWorkbenchStore((s) => s.refreshHealth);
  const openSettingsSection = useWorkbenchStore((s) => s.openSettingsSection);
  const setSettingsDirty = useWorkbenchStore((s) => s.setSettingsDirty);
  const [vals, setVals] = React.useState<Record<string, string>>({});
  const [savedVals, setSavedVals] = React.useState<Record<string, string>>({});
  const [testingProxy, setTestingProxy] = React.useState(false);
  const [testingCookies, setTestingCookies] = React.useState(false);
  const [cookieFeedback, setCookieFeedback] = React.useState<CookieTestFeedback | null>(null);
  const [saving, setSaving] = React.useState(false);

  React.useEffect(() => {
    if (!api) return;
    void api.getEnvConfig().then((r) => {
      const v = r.values || {};
      setVals(v);
      setSavedVals(v);
    });
  }, [api]);

  const isDirty = React.useMemo(
    () => DL_KEYS.some((k) => (vals[k] ?? "") !== (savedVals[k] ?? "")),
    [vals, savedVals]
  );

  React.useEffect(() => {
    setSettingsDirty(isDirty);
    return () => setSettingsDirty(false);
  }, [isDirty, setSettingsDirty]);

  const setKey = (k: string, v: string) => {
    setVals((p) => ({ ...p, [k]: v }));
    if (k.startsWith("YTDLP_COOKIES_")) {
      setCookieFeedback(null);
    }
  };

  const cookiesMode = (vals.YTDLP_COOKIES_MODE || "auto").trim().toLowerCase() || "auto";
  const { browser: cookieBrowser, profile: cookieProfile } = React.useMemo(
    () => parseBrowserSpec(vals.YTDLP_COOKIES_BROWSER || "chrome"),
    [vals.YTDLP_COOKIES_BROWSER]
  );

  const save = React.useCallback(async (): Promise<boolean> => {
    if (!api) return false;
    setSaving(true);
    try {
      const updates: Record<string, string> = {};
      for (const k of DL_KEYS) {
        if (vals[k] !== undefined) updates[k] = String(vals[k]);
      }
      const res = await api.saveEnvConfig({ updates });
      const next = res.values || vals;
      setVals(next);
      setSavedVals(next);
      setSettingsDirty(false);
      toast.success("下载与压制参数已保存");
      void refreshHealth();
      return true;
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
      return false;
    } finally {
      setSaving(false);
    }
  }, [api, vals, refreshHealth, setSettingsDirty]);

  React.useEffect(() => registerSettingsSaver(save), [save]);

  const testProxy = async () => {
    if (!api) return;
    setTestingProxy(true);
    try {
      const res = await api.testProxy(vals.YTDLP_PROXY || "", isOn(vals.YTDLP_PROXY_ENABLED || "1"));
      const msg = res.summary || (res.ok ? "代理连通正常" : "代理不可达");
      if (res.ok) toast.success(msg);
      else if (res.partial) toast.warning(msg);
      else toast.error(msg);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    } finally {
      setTestingProxy(false);
    }
  };

  const testCookies = async () => {
    if (!api) return;
    setTestingCookies(true);
    try {
      const spec = formatBrowserSpec(cookieBrowser, cookieProfile);
      const res = await api.testCookies(cookiesMode, spec, vals.YTDLP_COOKIES_FILE || "");
      setCookieFeedback({ ok: res.ok, summary: res.summary, hint: res.hint });
      if (res.ok) toast.success(res.summary);
      else toast.warning(res.summary);
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      setCookieFeedback({ ok: false, summary: `Cookies 测试失败：${msg}`, hint: "" });
      toast.error(msg);
    } finally {
      setTestingCookies(false);
    }
  };

  const pickCookiesFile = async () => {
    const picked = await getPlatform().pickFiles({
      title: "选择 Netscape 格式 cookies.txt 文件",
      multi: false,
      filters: [{ name: "Cookies 文本文件", extensions: ["txt"] }],
    });
    if (picked.length > 0) {
      setKey("YTDLP_COOKIES_FILE", picked[0]);
    }
  };

  return (
    <div className="flex flex-col gap-5 pb-8">
      <section className="flex flex-col gap-2.5">
        <h3 className="text-[14px] font-semibold text-ink">下载代理与 yt-dlp 策略</h3>
        <Card className="divide-y divide-line">
          <div className="flex items-center justify-between gap-4 px-4 py-3">
            <div>
              <div className="text-[13.5px] font-medium text-ink">启用下载代理</div>
              <div className="text-xs text-ink-muted">用于视频下载与工具更新</div>
            </div>
            <Switch
              checked={isOn(vals.YTDLP_PROXY_ENABLED)}
              onCheckedChange={(c) => setKey("YTDLP_PROXY_ENABLED", c ? "1" : "0")}
            />
          </div>

          <div className="flex flex-col @[560px]:flex-row @[560px]:items-center justify-between gap-3 px-4 py-3">
            <div className="flex min-w-0 flex-1 items-center gap-2 text-[13.5px] font-medium text-ink whitespace-nowrap">
              <Globe className="size-4 text-ink-subtle shrink-0" />
              <span>代理地址</span>
            </div>
            <div className="flex items-center gap-2 w-full @[560px]:w-auto shrink-0">
              <Input
                value={vals.YTDLP_PROXY || ""}
                onChange={(e) => setKey("YTDLP_PROXY", e.target.value)}
                placeholder="http://127.0.0.1:7890"
                mono
                className="flex-1 min-w-0 @[560px]:w-64 @[560px]:flex-initial"
              />
              <Button variant="outline" size="sm" className="shrink-0" disabled={testingProxy} onClick={() => void testProxy()}>
                <Wifi className="size-3.5" />
                {testingProxy ? "测速中..." : "测试连通"}
              </Button>
            </div>
          </div>

          <div className="flex flex-col @[500px]:flex-row @[500px]:items-center justify-between gap-3 px-4 py-3">
            <span className="text-[13.5px] font-medium text-ink">yt-dlp 更新通道</span>
            <Select
              value={vals.YTDLP_UPDATE_CHANNEL || "stable"}
              onValueChange={(v) => setKey("YTDLP_UPDATE_CHANNEL", v)}
            >
              <SelectTrigger className="w-full @[500px]:w-56"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectGroup>
                  <SelectItem value="stable">正式版 (Stable)</SelectItem>
                  <SelectItem value="nightly">每夜版 (Nightly · 推荐)</SelectItem>
                  <SelectItem value="master">开发版 (Master)</SelectItem>
                </SelectGroup>
              </SelectContent>
            </Select>
          </div>

          <div className="flex flex-col @[500px]:flex-row @[500px]:items-center justify-between gap-3 px-4 py-3">
            <span className="text-[13.5px] font-medium text-ink">SponsorBlock 广告跳过</span>
            <Select
              value={vals.YTDLP_SPONSORBLOCK_MODE || "remove"}
              onValueChange={(v) => setKey("YTDLP_SPONSORBLOCK_MODE", v)}
            >
              <SelectTrigger className="w-full @[500px]:w-56"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectGroup>
                  <SelectItem value="off">关闭（保留原片）</SelectItem>
                  <SelectItem value="mark">仅标记章节</SelectItem>
                  <SelectItem value="remove">自动剪除赞助片段</SelectItem>
                </SelectGroup>
              </SelectContent>
            </Select>
          </div>

          {/* Cookies Authentication (Browser Auto-Load / File / Workspace Auto / Off) */}
          <div className="flex flex-col gap-3 px-4 py-3">
            <div className="flex flex-col @[560px]:flex-row @[560px]:items-center justify-between gap-3">
              <div className="min-w-0">
                <div className="flex items-center gap-1.5 text-[13.5px] font-medium text-ink">
                  <Cookie className="size-4 text-ink-subtle shrink-0" />
                  <span>Cookies 登录态获取方式</span>
                </div>
                <div className="text-xs text-ink-muted">
                  用于会员、年龄限制与 YouTube 403 防风控下载（支持直接从浏览器自动读取）
                </div>
              </div>
              <div className="flex items-center gap-2 w-full @[560px]:w-auto shrink-0">
                <Select
                  value={cookiesMode}
                  onValueChange={(v) => setKey("YTDLP_COOKIES_MODE", v)}
                >
                  <SelectTrigger className="flex-1 min-w-0 @[560px]:w-56 @[560px]:flex-initial">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectGroup>
                      <SelectItem value="browser">从浏览器自动读取（推荐）</SelectItem>
                      <SelectItem value="auto">自动检测工作区 cookies.txt</SelectItem>
                      <SelectItem value="file">从指定 cookies.txt 文件加载</SelectItem>
                      <SelectItem value="none">关闭（匿名下载）</SelectItem>
                    </SelectGroup>
                  </SelectContent>
                </Select>
                <Button
                  variant="outline"
                  size="sm"
                  className="shrink-0"
                  disabled={testingCookies}
                  onClick={() => void testCookies()}
                >
                  {testingCookies ? (
                    <Loader2 className="size-3.5 animate-spin" />
                  ) : (
                    <ShieldCheck className="size-3.5" />
                  )}
                  {testingCookies ? "检测中..." : "测试读取"}
                </Button>
              </div>
            </div>

            {cookiesMode === "browser" ? (
              <div className="flex flex-col gap-2.5 rounded-xl border border-line bg-canvas/60 p-3">
                <div className="flex flex-col @[560px]:flex-row @[560px]:items-center gap-2.5">
                  <div className="flex flex-1 flex-col gap-1">
                    <span className="text-[11.5px] font-medium text-ink-muted">目标浏览器</span>
                    <Select
                      value={cookieBrowser}
                      onValueChange={(b) => setKey("YTDLP_COOKIES_BROWSER", formatBrowserSpec(b, cookieProfile))}
                    >
                      <SelectTrigger className="w-full"><SelectValue /></SelectTrigger>
                      <SelectContent>
                        <SelectGroup>
                          {COOKIE_BROWSERS.map((item) => (
                            <SelectItem key={item.value} value={item.value}>
                              {item.label}
                            </SelectItem>
                          ))}
                        </SelectGroup>
                      </SelectContent>
                    </Select>
                  </div>
                  <div className="flex flex-1 flex-col gap-1">
                    <span className="text-[11.5px] font-medium text-ink-muted">
                      配置档案 Profile（可选）
                    </span>
                    <Input
                      mono
                      value={cookieProfile}
                      onChange={(e) => setKey("YTDLP_COOKIES_BROWSER", formatBrowserSpec(cookieBrowser, e.target.value))}
                      placeholder="留空用默认档案，如 Profile 1"
                    />
                  </div>
                </div>
                <div className="text-[11.5px] leading-relaxed text-ink-muted">
                  与 ytdlp-interface 一致，下载时自动传入{" "}
                  <code className="rounded bg-subtle px-1 py-0.5 font-mono text-[11px] text-ink">
                    --cookies-from-browser {formatBrowserSpec(cookieBrowser, cookieProfile)}
                  </code>
                  。Windows 下 <strong>Firefox</strong> 开着浏览器也能直读最稳；Chrome / Edge 127+ 若遇锁库或 DPAPI 加密限制，点上方「测试读取」可立即排查。
                </div>
              </div>
            ) : null}

            {cookiesMode === "file" ? (
              <div className="flex flex-col gap-2 rounded-xl border border-line bg-canvas/60 p-3">
                <div className="flex items-center gap-2">
                  <Input
                    mono
                    value={vals.YTDLP_COOKIES_FILE || ""}
                    onChange={(e) => setKey("YTDLP_COOKIES_FILE", e.target.value)}
                    placeholder="选择任意 Netscape 格式的 cookies.txt 文件路径..."
                    className="flex-1 min-w-0"
                  />
                  <Button variant="outline" size="sm" className="shrink-0" onClick={() => void pickCookiesFile()}>
                    <FolderOpen className="size-3.5" />
                    浏览
                  </Button>
                  <Button
                    variant="tonal"
                    size="sm"
                    className="shrink-0"
                    onClick={() => openSettingsSection("advanced", { cfgKey: "cookies" })}
                  >
                    <Cookie className="size-3.5" />
                    编辑工作区文件
                  </Button>
                </div>
              </div>
            ) : null}

            {cookiesMode === "auto" ? (
              <div className="flex items-center justify-between gap-3 rounded-xl border border-line bg-canvas/60 px-3 py-2">
                <span className="text-[12px] text-ink-muted">
                  自动检测当前工作区根目录的 <code className="font-mono text-ink">cookies.txt</code>，不存在时匿名下载。
                </span>
                <Button
                  variant="tonal"
                  size="sm"
                  className="shrink-0"
                  onClick={() => openSettingsSection("advanced", { cfgKey: "cookies" })}
                >
                  <Cookie className="size-3.5" />
                  编辑 cookies.txt
                </Button>
              </div>
            ) : null}

            {cookieFeedback ? (
              <div
                className={
                  cookieFeedback.ok
                    ? "flex items-start gap-2 rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-3 py-2.5 text-[12px] text-ink"
                    : "flex items-start gap-2 rounded-xl border border-amber-500/35 bg-amber-500/10 px-3 py-2.5 text-[12px] text-ink"
                }
              >
                {cookieFeedback.ok ? (
                  <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-emerald-500" />
                ) : (
                  <AlertTriangle className="mt-0.5 size-4 shrink-0 text-amber-500" />
                )}
                <div className="min-w-0 flex-1">
                  <div className="font-medium">{cookieFeedback.summary}</div>
                  {cookieFeedback.hint ? (
                    <div className="mt-0.5 text-[11.5px] text-ink-muted">{cookieFeedback.hint}</div>
                  ) : null}
                </div>
              </div>
            ) : null}
          </div>
        </Card>
      </section>

      <section className="flex flex-col gap-2.5">
        <h3 className="text-[14px] font-semibold text-ink">稳轴转码与字幕硬压编码</h3>
        <Card className="divide-y divide-line">
          <div className="flex items-center justify-between gap-4 px-4 py-3">
            <span className="text-[13.5px] font-medium text-ink">硬压渲染后端</span>
            <Select value={vals.BURN_BACKEND || "ffmpeg"} onValueChange={(v) => setKey("BURN_BACKEND", v)}>
              <SelectTrigger className="w-56"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectGroup>
                  <SelectItem value="ffmpeg">FFmpeg (libass · 推荐)</SelectItem>
                  <SelectItem value="mpv">mpv 渲染管线</SelectItem>
                </SelectGroup>
              </SelectContent>
            </Select>
          </div>
          <div className="flex items-center justify-between gap-4 px-4 py-3">
            <span className="text-[13.5px] font-medium text-ink">硬压视频编码器 (BURN_OVC)</span>
            <Select value={vals.BURN_OVC || "hevc_nvenc"} onValueChange={(v) => setKey("BURN_OVC", v)}>
              <SelectTrigger className="w-56"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectGroup>
                  <SelectItem value="hevc_nvenc">HEVC NVENC (H.265 GPU)</SelectItem>
                  <SelectItem value="h264_nvenc">H.264 NVENC (GPU)</SelectItem>
                  <SelectItem value="libx264">CPU libx264</SelectItem>
                  <SelectItem value="libx265">CPU libx265</SelectItem>
                </SelectGroup>
              </SelectContent>
            </Select>
          </div>
          <div className="flex flex-col @[500px]:flex-row @[500px]:items-center justify-between gap-3 px-4 py-3">
            <span className="text-[13.5px] font-medium text-ink">稳轴代理视频编码器 (PREPARE_VIDEO_ENCODER)</span>
            <Select
              value={vals.PREPARE_VIDEO_ENCODER || "auto"}
              onValueChange={(v) => setKey("PREPARE_VIDEO_ENCODER", v)}
            >
              <SelectTrigger className="w-full @[500px]:w-56"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectGroup>
                  <SelectItem value="auto">自动（优先 H.264 NVENC）</SelectItem>
                  <SelectItem value="h264_nvenc">H.264 NVENC (GPU)</SelectItem>
                  <SelectItem value="hevc_nvenc">HEVC NVENC (体积更小)</SelectItem>
                  <SelectItem value="libx264">CPU libx264</SelectItem>
                  <SelectItem value="libx265">CPU libx265</SelectItem>
                </SelectGroup>
              </SelectContent>
            </Select>
          </div>
          <div className="flex items-center justify-between gap-4 px-4 py-3">
            <div>
              <div className="text-[13.5px] font-medium text-ink">稳轴代理质量系数 (PREPARE_VIDEO_CQ)</div>
              <div className="text-xs text-ink-muted">数值越小画质越高、体积越大（推荐 20–24）</div>
            </div>
            <Input
              value={vals.PREPARE_VIDEO_CQ || "22"}
              onChange={(e) => setKey("PREPARE_VIDEO_CQ", e.target.value)}
              mono
              className="w-28"
            />
          </div>
          <div className="flex flex-col @[500px]:flex-row @[500px]:items-center justify-between gap-3 px-4 py-3">
            <span className="text-[13.5px] font-medium text-ink">稳轴代理音频编码 (PREPARE_AUDIO_CODEC)</span>
            <Select
              value={vals.PREPARE_AUDIO_CODEC || "aac"}
              onValueChange={(v) => setKey("PREPARE_AUDIO_CODEC", v)}
            >
              <SelectTrigger className="w-full @[500px]:w-56"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectGroup>
                  <SelectItem value="aac">AAC 192k（推荐 · 体积小）</SelectItem>
                  <SelectItem value="copy">直接复制原音轨 (copy)</SelectItem>
                  <SelectItem value="flac">FLAC 无损（体积较大）</SelectItem>
                </SelectGroup>
              </SelectContent>
            </Select>
          </div>
        </Card>
      </section>

      <div className="flex justify-end">
        <Button variant="primary" size="sm" disabled={saving || !isDirty} onClick={() => void save()}>
          <Save className="size-3.5" />
          {isDirty ? "保存下载与压制设置 *" : "已同步"}
        </Button>
      </div>

      <FloatingSaveBar
        visible={isDirty}
        saving={saving}
        message="下载与压制参数有未保存修改"
        onDiscard={() => {
          setVals(savedVals);
          setCookieFeedback(null);
        }}
        onSave={() => void save()}
      />
    </div>
  );
}
