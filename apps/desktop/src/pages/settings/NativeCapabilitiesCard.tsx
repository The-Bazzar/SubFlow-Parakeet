import * as React from "react";
import { Bell, ExternalLink, KeyRound, Loader2, RefreshCw, ShieldCheck } from "lucide-react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { getPlatform, type AppUpdateInfo, type KeychainStatus } from "@/lib/platform";
import type { EnvConfigResponse } from "@/lib/types";
import { useWorkbenchStore } from "@/stores/useWorkbenchStore";

interface NativeCapabilitiesCardProps {
  refreshTrigger?: number;
  onSecretsMigrated?: (env: EnvConfigResponse) => void;
}

export function NativeCapabilitiesCard({ refreshTrigger = 0, onSecretsMigrated }: NativeCapabilitiesCardProps = {}) {
  const api = useWorkbenchStore((s) => s.api);
  const appVersion = useWorkbenchStore((s) => s.appVersion);
  const refreshHealth = useWorkbenchStore((s) => s.refreshHealth);
  const platform = React.useMemo(() => getPlatform(), []);
  const [keychain, setKeychain] = React.useState<KeychainStatus | null>(null);
  const [plaintextSecretKeys, setPlaintextSecretKeys] = React.useState<string[]>([]);
  const [envKeychainAvailable, setEnvKeychainAvailable] = React.useState(false);
  const [migrating, setMigrating] = React.useState(false);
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

  React.useEffect(() => {
    if (!api) return;
    let active = true;
    void api
      .getEnvConfig()
      .then((res) => {
        if (!active) return;
        setPlaintextSecretKeys(res.plaintext_secret_keys || []);
        setEnvKeychainAvailable(Boolean(res.keychain_available));
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [api, refreshTrigger]);

  const handleMigrateSecrets = async () => {
    if (!api || migrating) return;
    setMigrating(true);
    try {
      const res = await api.migrateSecretsToKeychain();
      setPlaintextSecretKeys(res.env.plaintext_secret_keys || []);
      setEnvKeychainAvailable(Boolean(res.env.keychain_available));
      onSecretsMigrated?.(res.env);
      void refreshHealth();
      if (res.ok) {
        toast.success(`已将 ${res.migrated_keys.length} 个密钥迁入系统密钥库`);
      } else {
        const failedKeys = Object.keys(res.failed || {});
        const failedDetail = failedKeys.length > 0 ? `（${failedKeys.join("、")}）` : "";
        toast.warning(`已迁移 ${res.migrated_keys.length} 个密钥，${failedKeys.length} 个失败${failedDetail}`);
      }
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    } finally {
      setMigrating(false);
    }
  };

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
    <section className="flex flex-col gap-2">
      <div className="flex items-center justify-between px-1">
        <h3 className="text-[12.5px] font-semibold tracking-[0.01em] text-ink-muted">原生桌面能力与版本更新</h3>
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
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-[13.5px] font-medium text-ink">系统密钥库与原生扫描</span>
                <Badge tone={keychain?.available ? "ok" : "neutral"} dot>
                  {keychain?.available ? keychain.backendLabel : "Web 回退模式"}
                </Badge>
                {plaintextSecretKeys.length > 0 ? (
                  <Badge tone="warn" title={plaintextSecretKeys.join(", ")}>
                    明文密钥 {plaintextSecretKeys.length} 项
                  </Badge>
                ) : null}
              </div>
              <p className="mt-0.5 text-[11.5px] text-ink-subtle">
                {plaintextSecretKeys.length > 0
                  ? `检测到 ${plaintextSecretKeys.length} 个明文密钥（${plaintextSecretKeys.join("、")}）`
                  : platform.runtime === "tauri"
                    ? "原生工作区扫描、系统密钥库与桌面通知已启用"
                    : "浏览器预览模式 · 桌面端自动启用全部原生能力"}
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            {plaintextSecretKeys.length > 0 && keychain?.available && envKeychainAvailable ? (
              <Button
                variant="tonal"
                size="xs"
                disabled={migrating}
                onClick={() => void handleMigrateSecrets()}
              >
                {migrating ? (
                  <Loader2 className="size-3.5 animate-spin" />
                ) : (
                  <KeyRound className="size-3.5" />
                )}
                {migrating ? "迁移中..." : "一键迁入系统密钥库"}
              </Button>
            ) : null}
            <span className="font-mono text-xs text-ink-muted shrink-0">v{appVersion}</span>
          </div>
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
