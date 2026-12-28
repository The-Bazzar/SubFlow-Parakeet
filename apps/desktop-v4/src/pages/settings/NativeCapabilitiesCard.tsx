import * as React from "react";
import { Bell, ExternalLink, Loader2, RefreshCw, ShieldCheck } from "lucide-react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { getPlatform, type AppUpdateInfo, type KeychainStatus } from "@/lib/platform";
import { useWorkbenchStore } from "@/stores/useWorkbenchStore";

export function NativeCapabilitiesCard() {
  const appVersion = useWorkbenchStore((s) => s.appVersion);
  const platform = React.useMemo(() => getPlatform(), []);
  const [keychain, setKeychain] = React.useState<KeychainStatus | null>(null);
  const [checkingUpdate, setCheckingUpdate] = React.useState(false);
  const [updateInfo, setUpdateInfo] = React.useState<AppUpdateInfo | null>(null);

  React.useEffect(() => {
    let active = true;
    void platform
      .keychainStatus?.()
      .then((res) => {
        if (active) setKeychain(res);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [platform]);

  const handleCheckAppUpdate = async () => {
    if (!platform.checkAppUpdate) {
      toast.info("浏览器预览模式不支持原生版本检查，请使用桌面端运行");
      return;
    }
    setCheckingUpdate(true);
    try {
      const info = await platform.checkAppUpdate();
      setUpdateInfo(info);
      if (info.updateAvailable) {
        toast.success(`发现新版本 v${info.latestVersion}`);
      } else {
        toast.info(`当前已是最新版本 (v${info.currentVersion})`);
      }
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    } finally {
      setCheckingUpdate(false);
    }
  };

  const handleTestNotification = async () => {
    const ok = await platform.sendNativeNotification?.(
      "SubFlow Parakeet 原生通知已就绪",
      "长任务（下载、ASR、翻译与硬压）完成或失败后将自动向桌面推送提醒。"
    );
    if (ok) {
      toast.success("已发送系统桌面通知");
    } else {
      toast.info("当前运行环境未启用原生桌面通知（需在 Tauri 桌面端运行）");
    }
  };

  return (
    <section className="flex flex-col gap-2.5">
      <div className="flex items-center justify-between">
        <h3 className="text-[14px] font-semibold text-ink">原生桌面能力与版本更新</h3>
        <div className="flex items-center gap-2">
          <Button variant="outline" size="xs" onClick={() => void handleTestNotification()}>
            <Bell className="size-3.5" />
            测试系统通知
          </Button>
          <Button
            variant="outline"
            size="xs"
            disabled={checkingUpdate}
            onClick={() => void handleCheckAppUpdate()}
          >
            {checkingUpdate ? (
              <Loader2 className="size-3.5 animate-spin" />
            ) : (
              <RefreshCw className="size-3.5" />
            )}
            {checkingUpdate ? "检查中..." : "检查桌面端更新"}
          </Button>
        </div>
      </div>

      <Card className="divide-y divide-line">
        <div className="flex items-center justify-between gap-4 px-4 py-3">
          <div className="flex items-center gap-3 min-w-0">
            <div className="flex size-8 items-center justify-center rounded-lg bg-subtle text-accent shrink-0">
              <ShieldCheck className="size-4" />
            </div>
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                <span className="text-[13.5px] font-medium text-ink">系统密钥库与原生扫描</span>
                <Badge tone={keychain?.available ? "ok" : "neutral"} dot>
                  {keychain?.available ? keychain.backendLabel : "Web 回退模式"}
                </Badge>
              </div>
              <p className="mt-0.5 text-[11.5px] text-ink-subtle">
                {platform.runtime === "tauri"
                  ? "已启用 Rust 原生工作区极速扫描、系统密钥库接口与桌面任务完成通知。"
                  : "当前处于浏览器预览模式，打包或启动 Tauri 桌面壳后将自动启用全部系统级能力。"}
              </p>
            </div>
          </div>
          <span className="font-mono text-xs text-ink-muted shrink-0">v{appVersion}</span>
        </div>

        {updateInfo ? (
          <div className="flex items-center justify-between gap-4 px-4 py-3 bg-subtle/40">
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                <span className="text-xs font-medium text-ink">
                  {updateInfo.updateAvailable
                    ? `新版本可用：v${updateInfo.latestVersion}`
                    : `已是最新版本：v${updateInfo.currentVersion}`}
                </span>
                {updateInfo.updateAvailable ? <Badge tone="accent">Update</Badge> : null}
              </div>
              {updateInfo.publishedAt ? (
                <p className="mt-0.5 font-mono text-[11px] text-ink-subtle">
                  发布日期：{updateInfo.publishedAt.slice(0, 10)}
                </p>
              ) : null}
            </div>
            {updateInfo.releaseUrl ? (
              <Button
                variant="tonal"
                size="xs"
                onClick={() => void platform.openExternal(updateInfo.releaseUrl)}
              >
                <ExternalLink className="size-3.5" />
                查看 Release
              </Button>
            ) : null}
          </div>
        ) : null}
      </Card>
    </section>
  );
}
