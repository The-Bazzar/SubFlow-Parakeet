# 命令行与环境配置

## 查看帮助

```powershell
subtitle-translation help
subtitle-translation translate --help
```

help 打印全部子命令的真实参数帮助，不运行模型、下载、安装或初始化配置。--help / --version 属于元信息操作，仍保留。

## 命令行只描述本次项目

| 命令 | 保留的项目参数 |
|---|---|
| pipeline | URL、--video、--json、--existing-ass、--output、--source-lang/--lang、--target-lang、--project-dir |
| batch | URLs、--report、--source-lang/--lang、--target-lang |
| translate | JSON、--video、--template、--output、--glossary、--source-lang/--lang、--target-lang、--only-scenes、--only-glossary、--only-output-path、--export-only |
| proofread | 已完成的翻译工作 JSON、--output-json、--output、--template、--glossary、--source-lang/--lang、--target-lang、--reexport-only |
| download | URL、--project-dir |
| prepare-video | 原片路径、--project-dir |
| whisper | 视频路径、--lang/--source-lang、--project-dir |
| burn | 视频/字幕路径、--sub-file、--output、--project-dir |
| merge-ass | 两份 ASS 路径、--output |
| init | --directory |
| setup-mfa | Windows 默认原生；--distribution 显式选择已有 WSL 发行版 |
| gui | --project-dir、--workspace、--server、--host、--port、--token、--info、--check、--doctor、--reset-ui、--export-diag（启动桌面工作台或本地 FastAPI 后端与维护体检，不影响任何 CLI 子命令） |

全局 --project-dir 仍用于选择配置根，不改变输出根。语言等项目参数可覆盖配置对应默认值。only 模式保留：显式选择 only-scenes/only-glossary 时执行所选阶段，不因 pipeline 对应 skip 配置而变成空操作。内部候选工作 JSON 路径仍供 batch 协调器使用。

普通 `subtitle-translation translate <video.json>` 每次重新翻译及联合断句，`PROOFREAD=1` 时重新校对；不以 `.beautified.json` 或文本/定时检查点命中跳过这些请求，无需设置 `FORCE_REBUILD`。原始 ASR 不改写，glossary/采用稿、场景、检索库和原生 MFA 声学缓存可复用；`--only-*` 仍只执行所选操作。`pipeline`/`batch` 的内部续跑（含 Harness 已验证语义包复用）沿用原缓存策略，但同样受外部 ASS 修改保护约束。

两种零模型重导入口（均零 LLM 请求、零 MFA 对轴）：
- `translate <video.json> --export-only`：以原始 ASR JSON 定位已有 `<base>.beautified.json`，仅按当前模板与显示定时重新导出 ASS/SRT，不修改工作 JSON。
- `proofread <base>.beautified.json --reexport-only`：直接读取已完成的翻译工作 JSON 重新导出 ASS/SRT，跳过校对模型请求，同时保留工作 JSON 与外部 ASS 的原子发布保护。

普通 `proofread <base>.beautified.json`（未传 `--reexport-only` 时）明确校对已有目标文本，每次重跑校对，不受 `PROOFREAD=0` 影响，也不启动翻译/对轴。默认更新输入工作 JSON；`--output-json` 另存 JSON，`--output` 单独控制双语 ASS（单语 `.<source>.ass` / `.<target>.ass` 仍按输出目录生成）。规范源文 ASS 为 `.<source>.ass`，不再带 proofread 后缀。新工作 JSON 的 `subtitle_languages` 优先于环境默认语言；与已保存语言冲突的显式参数报错；旧文件无该字段时使用 CLI/`.env`/ASR 默认值并警告。只接受完整已定时的新结构，不从原始 ASR、ASS/SRT 或文本检查点恢复缺失字段；整体数据流见 [项目概览](../README.md)。

**外部精修 ASS 保护**：所有会写出 `.ass` 的入口（普通 `translate`、`pipeline`/`batch` 内部续跑与 Harness 缓存回放、`translate --export-only`、`proofread`、`proofread --reexport-only` 及桌面端保存重导）均在执行前与原子替换前两次检查 `.asr_work/export_state/ass_baseline.json`，范围覆盖本次实际将写的全部目标 `.ass`（双语与单语同等检查，包括无基线或基线损坏的旧工程文件）。检测到外部修改或缺少可信基线时拒绝覆盖，并保留原工作 JSON、旧 ASS/SRT 与基线。仅 CLI 的 `translate --export-only` 与独立 `proofread`（含 `--reexport-only`）允许通过 `FORCE_REBUILD=1` 显式覆盖；`proofread` 也可在单语稿未冲突时通过 `--output <new.ass>` 另存双语稿。普通 `translate` 与内部续跑中 `FORCE_REBUILD=1` 仅表示重新计算，不会静默覆盖外部精修 ASS。

## 开关和调优全部从环境配置读取

以下参数不再解析：--mfa/--no-mfa、--proofread/--no-proofread、--no-split、所有 --skip-*、--quiet、--force、--dry-run、--batch-size、分段/场景调优参数、provider/model/device/编码器调优和任意额外 burn argv。旧参数直接报错，不提供静默兼容。

| 配置 | 默认值 | 作用 |
|---|---|---|
| MFA_ENABLED | 模板 auto | 翻译后窗口化 MFA 声学对轴：`auto`（模板默认）在英文源文且本地 MFA runtime 与媒体就绪时启用，非英文或未就绪时自动回落 ASR 词轴；`1` 严格强制启用（非英文或缺失 runtime/媒体直接报错，不静默回退）；`0` 强制关闭并使用 ASR 词轴；既有配置完全缺失该键时保留旧关闭回退（D10 既有用户 `.env` 不被覆盖） |
| PROOFREAD | 模板 1 | 翻译流程中的纯译文校对（默认开启；设为 0 可关闭省 token）；不控制显式 proofread 命令；既有配置不覆盖 |
| SPLIT_ENABLED | 1 | 整句翻译后独立 split 请求语义分段，0 保留整句 |
| TRANSLATE_QA_REPAIR | 模板 1（缺失键兼容回退 0） | 仅适用于直连 API 翻译流程：整句翻译后检测复读/漏译/数字漂移/术语偏差，仅对命中句段发起最多 1 轮定向返修；不控制 AI Harness |
| TRANSLATE_BATCH_SIZE | 20 | 每次请求完整句段数；已有显式配置不覆盖 |
| PROOFREAD_BATCH_SIZE | TRANSLATE_BATCH_SIZE 的一半，至少 1 | 按 event 数量预算组织完整句；单句不拆开，允许超预算 |
| SCENE_THRESHOLD | 0.15 | 场景检测阈值 |
| SCENE_MIN_INTERVAL_FRAMES | 2 | 最小场景变化间隔 |
| LOG_LEVEL | INFO | 控制台和文件统一按 TRACE/DEBUG/INFO/WARNING/ERROR/CRITICAL 阈值过滤 |
| DRY_RUN | 0 | pipeline/batch/burn 仅打印计划/命令 |
| FORCE_REBUILD | 0 | 重建工作缓存并重新规划/翻译；使用后应恢复 0 |
| GLOSSARY_REUSE | 0 | only-glossary 默认重建，设 1 复用；batch 内部按阶段使用 |
| PIPELINE_SKIP_* | 见模板 | DOWNLOAD/WHISPER/SCENE_DETECTION/KNOWLEDGE/TRANSLATE/BURN，原 batch skip 输入限制保留 |
| WHISPER_MODEL / WHISPER_ALIGN_MODEL / WHISPER_DEVICE | 见模板 | ASR 模型与设备 |
| TRANSLATE_PROVIDER / TRANSLATE_MODEL | 见模板 | 翻译模型 |
| BURN_OVC / BURN_OVCOPTS / BURN_OAC / BURN_RES | 见模板 | 编码设置 |
| BURN_BACKEND | ffmpeg | ffmpeg 或 mpv |
| BURN_EXTRA_ARGS_JSON | [] | 字符串 argv 数组，不经过 shell |
| SEMANTIC_BACKEND | api | `api` 直连 LLM API，`harness` 将术语/审阅/翻译/断句/简介委派给外部 AI Harness |
| HARNESS_PROVIDER | antigravity | AI Harness 厂商（支持 `antigravity` / `codex` / `deepseek`，对应 `agy` / `codex` / `dsh` CLI，需已安装并登录） |
| HARNESS_MODEL / HARNESS_EFFORT | 留空 | 传给 Harness 的模型 slug 与推理强度 |
| HARNESS_TIMEOUT | 1800 | 单视频 Harness 会话总超时秒数 |
| HARNESS_SENTENCE_PART_SIZE | 40 | 本地冻结待译句段的分片大小（Antigravity 等大上下文引擎可设为 60） |
| HARNESS_STAGED_SESSIONS | auto | 分阶段清爽会话模式：`auto`（≥120 句自动拆分 Phase 1 考据与 Phase 2 均衡分批翻译会话）/ `1` / `0` |
| HARNESS_SESSION_BATCH_PARTS | 3 | 分阶段模式下每个全新翻译会话最多处理的分卷数（推荐 3，配合 40 句/卷即每会话 ≤120 句；自动均衡切分避免碎片尾批，下一批自动附带上一卷末尾 6 句双语译文衔接语境） |
| HARNESS_MAX_CONCURRENCY | 1 | batch 中并发运行 Harness 的上限 |
| AGY_PATH_WIN / AGY_PATH_LINUX | 留空 | 显式覆盖 `agy` 可执行文件路径 |

TRANSLATE_BATCH_SIZE 必须大于 0；SCENE_MIN_INTERVAL_FRAMES 不得为负数；SCENE_THRESHOLD 必须是 0 到 1 之间的有限数。无效数值在执行媒体或模型阶段前报错，不静默截断或接受 NaN。
TRANSLATE_CONTEXT_WINDOW 已删除，翻译按项目共享会话历史，RAG 使用 EMBEDDING_TOP_K，不再为每项添加邻句字段。

`.env` 是常规配置入口，进程环境仍按原有优先级覆盖。已有本地值不被 setup/init 覆盖，缺失键由 setup 补齐；包内 examples/.env.example 是唯一示例源。桌面端会将 API Key 存入系统密钥库（Windows Credential Manager / macOS Keychain / Linux Secret Service），并在 `.env` 中写入 `keychain:<KEY>` 引用；CLI 与桌面端均透明解析该引用，同时完全兼容既有明文 `.env`。修改配置不要删除字幕或 ASR 缓存；模型/prompt 或输入身份变化才失效相应产物，日志设置不参与语义身份。

## 内部阶段调用

模型元数据不是 .env 配置。在 providers.json 的对应 provider 下可选填写：

```json
{
  "model_info": [
    {"id": "my-deployed-model", "context_length": 65536},
    {"id": "another-model", "context_length": null}
  ]
}
```

列表缺省/为空或 context_length 缺省/null 时自动查询；正整数用于覆盖当前部署窗口，按实际请求模型 ID 精确匹配，重复 ID/非法窗口报错。各 provider 相互独立，model_info 不是模型白名单，也不改变 default_model 或模型选择优先级。
正常使用无需填写列表。程序先读 model_info，缺失时仅匿名查询 [OpenRouter 公开目录](https://openrouter.ai/api/v1/models?output_modalities=all)，不调用 provider /models；可直接在该目录查看 id/context_length。仅公开目录查窗口时忽略 vendor 前缀；版本和变体仍精确匹配，候选窗口不一致则回退。实际发送的模型 ID 不改写，不会自动开通模型或提供 API key。用户仍需 BYOK，不新增 models 命令。只为已成功调用的模型缓存窗口和来源，按实际请求 ID 写入配置根 providers.json 对应的 provider/model_info。填写 .env 或 default_model 不会触发扫描；只查窗口或命中阶段缓存不写回。已有有效项不被覆盖。自动条目换端点失效，可删除该项或其 context_length 后重启刷新。完整格式见包内 providers.example.json。

pipeline/batch 不再拼接已删除的开关 argv，而将任务配置快照通过私有 stage_overrides 映射传给 translate。batch 仍按原 admission/取消/原子 publish 规则调度；阶段内 skip/reuse 只是协调器决定，不对用户暴露另一个开关通道，不通过全局临时改环境反复切换任务状态。
显式 translate 的重新翻译策略由 CLI 分派内部传递，不使用 FORCE_REBUILD 代替，因此不会附带强制重建 glossary/采用稿或清除声学缓存。

本变更涉及 D2/D3/D6/D7 的入口、阶段协议、配置和缓存边界，需实现 PR 评审。only 模式、配置根、输出根、generation 与模型安装策略不变；不修改外部维护的 prompt example 文案。
