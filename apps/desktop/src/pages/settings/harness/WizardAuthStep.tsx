import { Check, CheckCircle2, Copy, ExternalLink, KeyRound, Link2, Loader2, LogIn } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { getPlatform } from "@/lib/platform";
import type { HarnessAuthSession, HarnessInstallGuide } from "@/lib/types";
import { cn } from "@/lib/utils";

interface Props {
  selected: "antigravity" | "codex" | "deepseek";
  guide: HarnessInstallGuide;
  installed: boolean;
  authenticated: boolean;
  accountEmail?: string | null;
  liveAuthSession: HarnessAuthSession | null;
  authCode: string;
  submittingCode: boolean;
  apiKeyInput: string;
  savingKey: boolean;
  onAuthCodeChange: (v: string) => void;
  onApiKeyChange: (v: string) => void;
  onTriggerLogin: (noBrowser: boolean) => void;
  onSubmitAuthCode: () => void;
  onCancelAuth: () => void;
  onSaveApiKey: () => void;
  onCopy: (key: string, text: string, tip?: string) => void;
}

export function WizardAuthStep({
  selected,
  guide,
  installed,
  authenticated,
  accountEmail,
  liveAuthSession,
  authCode,
  submittingCode,
  apiKeyInput,
  savingKey,
  onAuthCodeChange,
  onApiKeyChange,
  onTriggerLogin,
  onSubmitAuthCode,
  onCancelAuth,
  onSaveApiKey,
  onCopy,
}: Props) {
  const isAuthActive = liveAuthSession?.status === "running" || liveAuthSession?.status === "waiting_code";

  return (
    <div className="rounded-xl border border-line bg-surface p-3.5 flex flex-col gap-3">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <span
            className={cn(
              "flex size-5 items-center justify-center rounded-full text-[11px] font-semibold",
              authenticated ? "bg-ok-soft text-ok" : "bg-subtle text-ink-muted"
            )}
          >
            {authenticated ? <Check className="size-3" /> : "3"}
          </span>
          <span className="text-[13px] font-medium text-ink">步骤 3 · {guide.auth_step.title}</span>
        </div>
        <Button variant="ghost" size="xs" onClick={() => void getPlatform().openExternal(guide.auth_step.portal_url)}>
          <ExternalLink className="size-3" />
          {guide.auth_step.portal_label}
        </Button>
      </div>

      <div className="text-xs text-ink-muted">{guide.auth_step.description}</div>

      {authenticated ? (
        <div className="flex items-center gap-2 rounded-lg border border-ok/30 bg-ok-soft/45 px-3 py-2 text-xs text-ink">
          <CheckCircle2 className="size-4 text-ok shrink-0" />
          <span>当前已完成认证{accountEmail ? `（${accountEmail}）` : ""}，可直接启用。</span>
        </div>
      ) : null}

      {guide.auth_step.mode === "oauth" || guide.auth_step.mode === "oauth_or_key" ? (
        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant={installed && !authenticated ? "primary" : "outline"}
            size="sm"
            disabled={!installed || isAuthActive}
            onClick={() => onTriggerLogin(false)}
          >
            {isAuthActive && !liveAuthSession?.no_browser ? (
              <Loader2 className="size-3.5 animate-spin" />
            ) : (
              <LogIn className="size-3.5" />
            )}
            浏览器登录
          </Button>
          {selected === "antigravity" ? (
            <Button variant="outline" size="sm" disabled={!installed || isAuthActive} onClick={() => onTriggerLogin(true)}>
              <Link2 className="size-3.5" />
              手动链接登录（无痕/多配置）
            </Button>
          ) : null}
          {!installed ? <span className="text-[11.5px] text-ink-subtle">完成步骤 2 安装后即可直接在此登录</span> : null}
        </div>
      ) : null}

      {isAuthActive && liveAuthSession ? (
        <div className="rounded-lg border border-accent/35 bg-accent-soft/40 p-2.5 flex flex-col gap-2">
          <div className="flex items-center justify-between gap-2 text-xs text-accent-ink">
            <span className="inline-flex items-center gap-1.5 min-w-0 truncate">
              <Loader2 className="size-3.5 animate-spin shrink-0" />
              <span className="truncate">{liveAuthSession.message}</span>
            </span>
            <Button variant="ghost" size="xs" onClick={onCancelAuth}>
              取消
            </Button>
          </div>
          {liveAuthSession.auth_url ? (
            <div className="flex items-center gap-1.5">
              <div className="flex-1 min-w-0 truncate rounded border border-line bg-surface px-2 py-1 font-mono text-[11px] text-ink-muted">
                {liveAuthSession.auth_url}
              </div>
              <Button
                variant="outline"
                size="xs"
                onClick={() => onCopy("wizard-oauth-url", liveAuthSession.auth_url!, "已复制授权链接")}
              >
                <Copy className="size-3" />
                复制链接
              </Button>
            </div>
          ) : null}
          {liveAuthSession.no_browser ? (
            <div className="flex items-center gap-1.5">
              <Input
                value={authCode}
                onChange={(e) => onAuthCodeChange(e.target.value)}
                placeholder="粘贴授权码..."
                mono
                className="flex-1"
              />
              <Button variant="primary" size="xs" disabled={!authCode.trim() || submittingCode} onClick={onSubmitAuthCode}>
                提交
              </Button>
            </div>
          ) : null}
        </div>
      ) : null}

      {guide.auth_step.env_key ? (
        <div className="flex flex-col gap-1.5 pt-1 border-t border-line/70">
          <div className="flex items-center justify-between text-xs">
            <span className="inline-flex items-center gap-1.5 text-ink-muted">
              <KeyRound className="size-3.5" />
              <span>{guide.auth_step.env_key}</span>
            </span>
            {guide.auth_step.env_key_configured ? (
              <Badge tone="ok">已在 .env 中配置</Badge>
            ) : (
              <Badge tone="neutral">未配置</Badge>
            )}
          </div>
          <div className="flex items-center gap-2">
            <Input
              type="password"
              value={apiKeyInput}
              onChange={(e) => onApiKeyChange(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && apiKeyInput.trim()) onSaveApiKey();
              }}
              placeholder={
                guide.auth_step.env_key_configured
                  ? "已配置；如需更换请粘贴新 Key 并保存"
                  : `粘贴你的 ${guide.auth_step.env_key}...`
              }
              mono
              className="flex-1"
            />
            <Button variant="tonal" size="sm" disabled={!apiKeyInput.trim() || savingKey} onClick={onSaveApiKey}>
              {savingKey ? <Loader2 className="size-3.5 animate-spin" /> : null}
              保存到 .env
            </Button>
          </div>
        </div>
      ) : null}
    </div>
  );
}
