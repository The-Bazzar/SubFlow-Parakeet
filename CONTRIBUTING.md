# Contributing to SubFlow Parakeet

感谢关注 **SubFlow Parakeet（烤肉工作台）**！提交 Pull Request 或 Issue 前，请花 1 分钟浏览以下开发约定。

## 开发环境初始化

```powershell
# Windows
.\scripts\setup.ps1 -Profile full -NonInteractive

# Linux / macOS
./scripts/setup.sh --profile full --non-interactive
```

## 本地验证门禁（提交 PR 前必跑）

```powershell
# 1. AST 代码健康棘轮（禁止新增宽泛 except Exception / 静默 except: pass / 测试私有属性补丁）
.venv/Scripts/python.exe scripts/check_code_health.py

# 2. 核心文档相对路径巡检
.venv/Scripts/python.exe scripts/check_agents_md.py

# 3. 单元测试套件（离屏模式自动隔离桌面设置）
.venv/Scripts/python.exe -m unittest discover -s tests
```

Linux / macOS 将 `.venv/Scripts/python.exe` 替换为 `.venv/bin/python` 即可。

## 提交与代码规范

- **隐私安全**：严禁提交 `.env`、`providers.json`、`cookies.txt`、`tavily_domains.json`、`asr_runtime.json`、真实 API Key 或个人绝对路径。
- **反 Goodhart 原则**：测试失败时必须修复代码或环境，严禁通过弱化/删除断言来“让测试变绿”。
- **桌面端渲染准则**：QML 边框宽度优先使用整数像素（避免 150% DPI 模糊），重页面使用 `Loader` 延迟加载以保持高刷流畅度，新增 QML 静态资源需同步登记在 `pyproject.toml`。
- **Commit 风格**：推荐使用 Conventional Commits（如 `feat(desktop): ...`、`fix(asr): ...`、`docs: ...`）。
