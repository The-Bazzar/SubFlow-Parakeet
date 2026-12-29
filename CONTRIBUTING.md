# Contributing to SubFlow Parakeet

感谢关注 **SubFlow Parakeet（烤肉工作台）**！提交 Pull Request 或 Issue 前，建议先浏览 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) 了解模块地图与数据流，并花 1 分钟查看以下开发约定。

## 开发环境初始化

```powershell
# Windows (PowerShell 7)
.\scripts\setup.ps1 -Profile full -NonInteractive
.\scripts\dev_v4.ps1        # 启动桌面端 v4 开发模式
```

```bash
# Linux / macOS
./scripts/setup.sh --profile full --non-interactive
./scripts/dev_v4.sh         # 启动桌面端 v4 开发模式
```

## 本地验证门禁（提交 PR 前必跑）

推荐使用跨平台统一门禁脚本一键跑齐全部 11 项检查（Python / OpenAPI 契约 / 前端 / Rust）：

```powershell
# Windows
.\.venv\Scripts\python.exe scripts\check_all.py

# Linux / macOS
./.venv/bin/python scripts/check_all.py
```

如需单独执行其中某一项，可拆分运行：

```powershell
# 1. AST 代码健康棘轮（禁止新增宽泛 except Exception / 静默 except: pass / 测试私有属性补丁）
.venv/Scripts/python.exe scripts/check_code_health.py

# 2. 核心文档相对路径巡检、Ruff、Pyright 与 OpenAPI TS 契约校验
.venv/Scripts/python.exe scripts/check_agents_md.py
.venv/Scripts/python.exe -m ruff check core scripts tests
.venv/Scripts/python.exe -m pyright
.venv/Scripts/python.exe scripts/export_openapi.py --check

# 3. 单元测试套件
.venv/Scripts/python.exe -m pytest -q

# 4. v4 桌面前端类型检查与单测
cd apps/desktop-v4 && pnpm run typecheck && pnpm run test

# 5. v4 Tauri Rust 单测与 Clippy 门禁
cargo test --manifest-path apps/desktop-v4/src-tauri/Cargo.toml
cargo clippy --manifest-path apps/desktop-v4/src-tauri/Cargo.toml --all-targets -- -D warnings
```

Linux / macOS 将 `.venv/Scripts/python.exe` 替换为 `.venv/bin/python` 即可。

## 提交与代码规范

- **隐私安全**：严禁提交 `.env`、`providers.json`、`cookies.txt`、`tavily_domains.json`、`asr_runtime.json`、真实 API Key 或个人绝对路径。
- **反 Goodhart 原则**：测试失败时必须修复代码或环境，严禁通过弱化/删除断言来“让测试变绿”。
- **桌面端架构准则**：UI 位于 `apps/desktop-v4/src/`，所有 OS 原生能力统一通过 `src/lib/platform.ts`（`PlatformBridge`）调用，不直接耦合特定壳层；本地后端路由（`core/subtitle_translation/gui/server/`）必须经过 `path_guard.py` 做工作区路径校验并保持 CodeQL 零告警。
- **Commit 风格**：推荐使用 Conventional Commits（如 `feat(desktop): ...`、`fix(asr): ...`、`docs: ...`）。
