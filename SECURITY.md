# Security & Privacy Policy

## 本地敏感数据保护

**SubFlow Parakeet** 在设计上严格隔离用户凭据与隐私数据：
- `.env`、`providers.json`、`cookies.txt`、`tavily_domains.json`、`asr_runtime.json` 等文件均由 `.gitignore` 忽略，**绝不纳入版本控制**。
- 桌面端「导出诊断包」与 `subtitle-translation gui --export-diag` 采用**严格白名单导出**（仅收集版本信息、UI 偏好、脱敏日志片段与近期任务状态），不会打包 `.env` 或 `cookies.txt`，并对日志中的 `*_API_KEY`、`*_TOKEN`、`Bearer` 令牌自动打码。
- 发版导出脚本 `scripts/export_oss_release.py` 在打包前自动运行全量隐私与个人路径扫描，发现异常立即阻断。

## 提交 Issue 时的注意事项

- 贴日志或配置文件前，请先确认未包含真实 API Key、代理密码、Cookie 内容或私有链接。
- 推荐直接附带 `SubFlowParakeet-v4.exe --info` 输出或应用内生成的脱敏诊断包。

## 报告安全漏洞

如果你发现了潜在的安全隐患（如命令注入、路径穿越、凭据泄漏等），请勿在公开 Issue 中披露利用细节；请通过 GitHub **Security Advisories（私密漏洞报告）** 提交，我们会在确认后尽快修复并发布安全更新。
