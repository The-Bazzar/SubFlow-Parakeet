# Architecture & Codebase Map

This guide is for developers cloning **SubFlow Parakeet** for the first time who want a clear mental model of how a video URL or local file flows from the desktop UI (or CLI) all the way to `.beautified.json`, `.ass`, and an optional hardsubbed video.

---

## 1. High-Level Layered Architecture

```mermaid
flowchart TD
    UI["apps/desktop-v4 (React 19 + Tailwind v4 + CodeMirror 6)"]
    SHELL["apps/desktop-v4/src-tauri (Tauri 2 Native Shell + WebView2)"]
    API["core/subtitle_translation/gui/server (Local Loopback FastAPI + WS)"]
    CLI["core/subtitle_translation/cli.py (Unified CLI Subcommands)"]
    PIPE["pipeline.py & batch_runtime.py / batch_scheduler.py"]
    ASR["ASR Layer: Parakeet ONNX / Qwen3-ASR / WhisperX"]
    SEM["Semantic Layer: Direct LLM API OR AI Harness Sandbox"]
    MFA["Post-Translation Windowed MFA (windowed_mfa.py + mfa.py)"]
    OUT["Atomic Export: .beautified.json -> .ass / .srt / .description -> FFmpeg Burn"]

    UI <--> SHELL
    UI <-->|"HTTP + X-SubFlow-Token + WS"| API
    SHELL -->|"spawns & supervises"| API
    API -->|"runs CLI jobs in subprocesses"| CLI
    CLI --> PIPE
    PIPE --> ASR
    ASR --> SEM
    SEM --> MFA
    MFA --> OUT
```

### Core Architectural Invariants

1. **JSON-first single source of truth**: Raw ASR output (`<base>.json`) is immutable. Translation, sentence splitting, acoustic alignment, proofreading, and desktop subtitle edits all operate atomically on `<base>.beautified.json`. SRT/ASS files are derived exports.
2. **Decoupled desktop shell**: The Tauri 2 Rust binary only supervises the local loopback FastAPI daemon (`127.0.0.1`, random per-launch `X-SubFlow-Token`, strict Origin allowlist) and exposes OS native bridges (file dialogs, external Aegisub/player launching). All pipeline execution still goes through the real Python CLI so CLI and GUI behavior never diverge.
3. **Process & resource isolation**: Batch execution schedules Download/Prepare (NVENC pool ≤ 4), WhisperX/ASR (serialized GPU worker), and Burn cleanly without starving VRAM. Heavy optional stacks (`[rag]` ChromaDB, Parakeet ONNX, WhisperX, MFA 3.4.x) stay lazily imported or isolated in dedicated environments.

---

## 2. End-to-End Data Flow

```text
YouTube URL / Local Video
  │
  ├─ 1. download          -> <base>.original.<ext> + .info.json + .description + cover
  ├─ 2. prepare-video     -> <base>.mkv (stable CFR proxy, CPU decode + NVENC/x264)
  ├─ 3. ASR               -> <base>.json (read-only transcript with coarse/word timestamps)
  ├─ 4. glossary / review -> glossary.md + <base>.source_review.json (immutable snapshots in .asr_work/)
  ├─ 5. semantic backend  -> Direct LLM API (whole-sentence translate -> split_prompt.md split)
  │                          OR AI Harness sandbox (agy / codex / dsh with deterministic commit gates)
  ├─ 6. acoustic timing   -> Windowed corpus MFA (MFA_ENABLED=1) OR ASR word projection (MFA_ENABLED=0)
  ├─ 7. scene detection   -> <base>.scenes.json / .scenechange.txt (read-only sidecars; never shifts word timing)
  ├─ 8. optional proofread-> Target-only revision (frozen source text, IDs, and timestamps)
  ├─ 9. export            -> <base>.beautified.json + .<src>.ass + .<tgt>.ass + .<src>-<tgt>.ass + .split.<tgt>.srt
  └─ 10. optional burn    -> FFmpeg / mpv hardsubbed video (skipped by default via PIPELINE_SKIP_BURN=1)
```

---

## 3. Codebase Map (Where to Look)

### Entry Points & Orchestration
| Path | Responsibility |
| --- | --- |
| [core/subtitle_translation/cli.py](../core/subtitle_translation/cli.py) | Thin console entry point (`subtitle-translation` / `python -m subtitle_translation`) dispatching all subcommands (`pipeline`, `batch`, `translate`, `proofread`, `merge-ass`, `download`, `prepare-video`, `whisper`, `burn`, `setup-asr`, `setup-mfa`, `doctor`, `gui`). |
| [core/subtitle_translation/config.py](../core/subtitle_translation/config.py) | `.env` loading, tool path resolution, feature flags, and `ProjectConfig` snapshot. |
| [core/subtitle_translation/pipeline.py](../core/subtitle_translation/pipeline.py) | Single-URL / single-video end-to-end orchestration. |
| [core/subtitle_translation/stages.py](../core/subtitle_translation/stages.py) | Thin CLI & compatibility facade over [stage_common.py](../core/subtitle_translation/stage_common.py), [stage_download.py](../core/subtitle_translation/stage_download.py), [stage_media.py](../core/subtitle_translation/stage_media.py), and [stage_burn.py](../core/subtitle_translation/stage_burn.py) (`download`, `prepare-video`, `whisper`, `burn`). |
| [core/subtitle_translation/batch/runtime.py](../core/subtitle_translation/batch/runtime.py) / [scheduler.py](../core/subtitle_translation/batch/scheduler.py) / [cache.py](../core/subtitle_translation/batch/cache.py) | Concurrent batch runner, NVENC/ASR wave scheduler, `.prepare.json` / `.asr.json` generation cache & lock recovery. |

### ASR & Acoustic Alignment (MFA)
| Path | Responsibility |
| --- | --- |
| [core/subtitle_translation/parakeet_asr.py](../core/subtitle_translation/parakeet_asr.py) & [core/subtitle_translation/asr/backends/parakeet.py](../core/subtitle_translation/asr/backends/parakeet.py) | Parakeet TDT ONNX (Silero VAD + RMS valley chunking, `v2` English / `v3` multilingual, CPU `int8`). |
| [core/subtitle_translation/asr/backends/qwen_asr.py](../core/subtitle_translation/asr/backends/qwen_asr.py) | Qwen3-ASR backend for CJK/Asian languages or external vLLM endpoints. |
| [core/subtitle_translation/whisper_worker.py](../core/subtitle_translation/whisper_worker.py) | Long-lived spawned WhisperX worker reusing ASR/alignment models across batch items. |
| [core/subtitle_translation/windowed_mfa.py](../core/subtitle_translation/windowed_mfa.py) & [core/subtitle_translation/mfa.py](../core/subtitle_translation/mfa.py) | Post-translation sentence window planning (≤60s / ≤12 units), single-corpus MFA align, and coarse fallback reconciliation. |
| [core/subtitle_translation/aligned_transcript.py](../core/subtitle_translation/aligned_transcript.py) | Deterministic character/word projection mapping normalized MFA words back to verbatim display text. |

### Translation, AI Harness & Subtitle Export
| Path | Responsibility |
| --- | --- |
| [core/subtitle_translation/translate_cli.py](../core/subtitle_translation/translate_cli.py) | Thin CLI orchestration (`main`, `_run_translate_command`, `_run_harness_translate_command`) and backwards-compatible facade re-exporting symbols from the modular pipeline stages below ([core/translate_srt.py](../core/translate_srt.py) is a module alias). |
| [core/subtitle_translation/llm_session.py](../core/subtitle_translation/llm_session.py) | `LLMConfig`, provider/env/prompt loading, shared `ChatSession`, retry templates, and JSON protocol extraction. |
| [core/subtitle_translation/rag_store.py](../core/subtitle_translation/rag_store.py) | Optional `[rag]` Chroma vector store, single-input embeddings, and transcript/glossary/evidence chunk builders. |
| [core/subtitle_translation/scene_detection.py](../core/subtitle_translation/scene_detection.py) | Read-only `ffprobe` media probing and CUDA/CPU scene detection sidecars (`.scenes.json` / `.scenechange.txt`). |
| [core/subtitle_translation/project_metadata.py](../core/subtitle_translation/project_metadata.py) | Video metadata reading, description noise filtering, and glossary file I/O. |
| [core/subtitle_translation/tavily_search.py](../core/subtitle_translation/tavily_search.py) & [core/subtitle_translation/glossary_builder.py](../core/subtitle_translation/glossary_builder.py) | Tavily domain preferences, bilingual search plans, tool-calling glossary sessions, finalizer, and fallback. |
| [core/subtitle_translation/source_alignment.py](../core/subtitle_translation/source_alignment.py) & [core/subtitle_translation/review_proofread.py](../core/subtitle_translation/review_proofread.py) | Tokenization, ASR word-boundary projection, source-first batching, source review publication, MFA prep, and target-only proofreading. |
| [core/subtitle_translation/subtitle_export.py](../core/subtitle_translation/subtitle_export.py) | Transcript JSON I/O, SRT/ASS serialization, `[Aegisub Project Garbage]` linking, and description/chapter translation. |
| [core/subtitle_translation/bilingual_translation.py](../core/subtitle_translation/bilingual_translation.py) | Two-stage whole-sentence translation + independent `split_prompt.md` cue splitting and per-turn logging. |
| [core/subtitle_translation/proofread.py](../core/subtitle_translation/proofread.py) | Standalone target-only `proofread` subcommand and atomic staged result publisher (`publish_results`). |
| [core/subtitle_translation/source_review.py](../core/subtitle_translation/source_review.py) | Local-edit bounded English source review validator and immutable `.asr_work/source_review/` snapshots. |
| [core/subtitle_translation/model_context.py](../core/subtitle_translation/model_context.py) | Context window lookup (`providers.json` + anonymous OpenRouter catalog) and 80% history compaction. |
| [core/subtitle_translation/harness/runner.py](../core/subtitle_translation/harness/runner.py) & [core/subtitle_translation/harness/arbiter.py](../core/subtitle_translation/harness/arbiter.py) | Isolated AI Harness sandbox orchestration (`antigravity` / `codex` / `deepseek`), staged sessions, stall watchdog, and thin arbiter facade over [lint.py](../core/subtitle_translation/harness/lint.py), [review_gate.py](../core/subtitle_translation/harness/review_gate.py), [bundle_verify.py](../core/subtitle_translation/harness/bundle_verify.py), [bundle_import.py](../core/subtitle_translation/harness/bundle_import.py), and [inspect_frame.py](../core/subtitle_translation/harness/inspect_frame.py). |
| [core/subtitle_translation/display_timing.py](../core/subtitle_translation/display_timing.py) & [core/subtitle_translation/zh_punctuation.py](../core/subtitle_translation/zh_punctuation.py) | Export-only gap bridging / tail hold / optional TPP lead-in & scene-cut snapping, plus CJK punctuation, Pangu spacing & optional OpenCC regional conversion (`ZH_VARIANT`). |
| [core/subtitle_translation/subtitle_qa.py](../core/subtitle_translation/subtitle_qa.py) & [core/subtitle_translation/model_pricing.py](../core/subtitle_translation/model_pricing.py) | Shared deterministic translation QA gates (visual width, repetition, untranslated leftovers, number conservation, glossary compliance) and offline nominal USD cost / cache-savings estimator. |
| [core/subtitle_translation/gui/subtitle_exporter.py](../core/subtitle_translation/gui/subtitle_exporter.py) | Guided 7-format subtitle exporter (`WebVTT`, bilingual/ZH `SRT`, `FCPXML 1.9` for DaVinci Resolve / Final Cut Pro, `CSV` CPS review table, `TXT`, and `Markdown`). |

### Desktop Workbench (v6 Liquid Glass · Tauri 2 + FastAPI + SQLite)
| Path | Responsibility |
| --- | --- |
| [core/subtitle_translation/events.py](../core/subtitle_translation/events.py) & [core/subtitle_translation/gui/job_store.py](../core/subtitle_translation/gui/job_store.py) | Structured JSONL event bus and WAL-mode SQLite job/event/telemetry store (with seamless `jobs.json` migration). |
| [core/subtitle_translation/gui/server/app.py](../core/subtitle_translation/gui/server/app.py) & [core/subtitle_translation/gui/server/schemas.py](../core/subtitle_translation/gui/server/schemas.py) | Loopback FastAPI app factory, `X-SubFlow-Token` auth, Origin allowlist regex, WebSocket stream, and Pydantic v2 API contracts. |
| [core/subtitle_translation/gui/config_api.py](../core/subtitle_translation/gui/config_api.py) & [core/subtitle_translation/gui/workspace_api.py](../core/subtitle_translation/gui/workspace_api.py) | Thin GUI backend facades over [env_schema.py](../core/subtitle_translation/gui/env_schema.py), [config_files.py](../core/subtitle_translation/gui/config_files.py), [env_inspector.py](../core/subtitle_translation/gui/env_inspector.py), [project_scanner.py](../core/subtitle_translation/gui/project_scanner.py), [subtitle_studio.py](../core/subtitle_translation/gui/subtitle_studio.py), and [artifact_media.py](../core/subtitle_translation/gui/artifact_media.py). |
| [core/subtitle_translation/gui/server/routes_config.py](../core/subtitle_translation/gui/server/routes_config.py) & [core/subtitle_translation/gui/model_discovery.py](../core/subtitle_translation/gui/model_discovery.py) | `.env` schema/save, provider live model discovery & `/models` connectivity test, ASS studio, and tool updates. |
| [core/subtitle_translation/gui/server/routes_jobs.py](../core/subtitle_translation/gui/server/routes_jobs.py) & [core/subtitle_translation/gui/jobs.py](../core/subtitle_translation/gui/jobs.py) | Subprocess job queue (`JobManager`), CLI/stage planner ([job_planner.py](../core/subtitle_translation/gui/job_planner.py)), structured event consumption, and clean process-tree cancellation. |
| [apps/desktop-v4/src/](../apps/desktop-v4/README.md) | React 19 + Tailwind CSS v4 + Zustand + CodeMirror 6 frontend (`DeckPage`, `MonitorPage`, `ModulesPage`, `SettingsPage`, `OnboardingWizard`, `RuntimeBootstrapScreen`, `ExportSubtitleDialog`). |
| [apps/desktop-v4/src-tauri/src/backend.rs](../apps/desktop-v4/src-tauri/src/backend.rs) & [apps/desktop-v4/src-tauri/src/bootstrap.rs](../apps/desktop-v4/src-tauri/src/bootstrap.rs) | Tauri 2 Rust daemon launcher (`SUBFLOW_DAEMON_TOKEN` env auth), bundled runtime discovery, and atomic zero-Python first-run `uv` bootstrapper. |
| [apps/desktop-v4/src-tauri/src/project_scanner.rs](../apps/desktop-v4/src-tauri/src/project_scanner.rs), [keychain.rs](../apps/desktop-v4/src-tauri/src/keychain.rs), [shell_open.rs](../apps/desktop-v4/src-tauri/src/shell_open.rs), [external_tools.rs](../apps/desktop-v4/src-tauri/src/external_tools.rs), [notifications.rs](../apps/desktop-v4/src-tauri/src/notifications.rs), [updater.rs](../apps/desktop-v4/src-tauri/src/updater.rs) | Zero-dependency Rust OS native bridges: fast workspace scanner, Win32 DPAPI / macOS / Linux keychain, Win32 `ShellExecuteW` URL open & `SHOpenFolderAndSelectItems` file reveal, Aegisub/player handoff, desktop notifications, and GitHub Releases updater. |

### Packaging, Maintenance & Quality Gates
| Path | Responsibility |
| --- | --- |
| [core/subtitle_translation/examples/.env.example](../core/subtitle_translation/examples/.env.example) | Single authoritative `.env` template (bundled as wheel package data; top section lists the minimal 3–5 quick-start keys). |
| [scripts/check_all.py](../scripts/check_all.py) & [scripts/export_openapi.py](../scripts/export_openapi.py) | Cross-platform 11-gate local/CI verification runner (AST ratchet, doc path lint, Ruff, Pyright, OpenAPI TS drift check, `pytest`, frontend `typecheck`/`test`/`build`, Rust `test`/`clippy`). |
| [scripts/stage_bundled_runtime.py](../scripts/stage_bundled_runtime.py) & [scripts/export_oss_release.py](../scripts/export_oss_release.py) | Self-contained Tauri runtime payload stager and zero-leak public repository / Release exporter. |

---

## 4. Naming Legend (Why Three Names Exist)

Because this project evolved from a Python CLI into a multi-engine desktop workbench, three names intentionally coexist for backwards compatibility with existing user setups:

| Name | Where It Appears | Notes |
| --- | --- | --- |
| **SubFlow Parakeet** | Product name, GitHub repo, Desktop UI title, Tauri installer | User-facing brand name. |
| **`subtitle-translation`** | Python package name (`pyproject.toml`), CLI command (`subtitle-translation`), Python module (`subtitle_translation`) | Stable CLI & import namespace. |
| **`subtitle-translation-parakeet`** | Desktop preferences directory (`%LOCALAPPDATA%\subtitle-translation-parakeet\desktop\settings.json` on Windows; `~/.config/subtitle-translation-parakeet/desktop/settings.json` on Linux/macOS) | Preserved so existing users keep preferences seamlessly across upgrades. |

---

## 5. Subtle Protocol Notes for Contributors

- **Why Gemini has double-nested `extra_body`**: In [core/subtitle_translation/examples/providers.example.json](../core/subtitle_translation/examples/providers.example.json) and [core/subtitle_translation/prompt_defaults.py](../core/subtitle_translation/prompt_defaults.py), the `gemini` preset intentionally uses `"request_kwargs": {"extra_body": {"extra_body": {"google": ...}}}`. The outer `extra_body` is consumed by the OpenAI Python SDK (`client.chat.completions.create(**kwargs)`) and merged into the top-level JSON request payload, while Gemini's `/v1beta/openai` endpoint expects an inner `"extra_body"` key in the JSON body for Google-native tools. This contract is covered by [tests/test_json_protocol.py](../tests/test_json_protocol.py).
- **Why `.beautified.json` keeps its legacy filename**: Historical v1/v2 versions performed timeline beautification; v4 only runs read-only scene detection and uses raw ASR or post-translation MFA timestamps, keeping the `.beautified.json` suffix strictly for workspace and tool compatibility.
- **Public export hygiene**: Never commit `.env`, `providers.json`, `cookies.txt`, `asr_runtime.json`, or personal absolute paths. Public releases are always staged and audited through [scripts/export_oss_release.py](../scripts/export_oss_release.py).
