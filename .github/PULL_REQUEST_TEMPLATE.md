## 变更摘要 / Summary

- 

## 关联 Issue / Related Issues

- Closes #

## 提交前自查清单 / Checklist

- [ ] 未包含 `.env`、`providers.json`、`cookies.txt`、真实 API Key 或个人绝对路径
- [ ] 已运行 `scripts/check_code_health.py` 且未突破基线（`delta <= 0`）
- [ ] 已运行 `scripts/check_agents_md.py` 且无断链，且 `ruff check core scripts tests` 零报错
- [ ] 已运行 `python -m unittest discover -s tests`（未弱化任何既有测试断言）
- [ ] 若改动 `apps/desktop-v4`，已运行 `pnpm run typecheck && pnpm run test && pnpm run build:renderer`
- [ ] 若改动 `apps/desktop-v4/src-tauri`，已运行 `cargo test` 与 `cargo clippy --all-targets -- -D warnings`
