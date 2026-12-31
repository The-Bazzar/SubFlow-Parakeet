"""Isolated sandbox bundle creation and read-only input integrity checks."""

from __future__ import annotations

import json
import shutil
import sys
import uuid
from dataclasses import asdict
from pathlib import Path
from typing import Any

from ..artifacts import atomic_write_json, atomic_write_text, file_sha256, json_sha256, read_json_object, text_sha256
from ..chapters import Chapter, strip_description_chapter_block
from ..source_review import SourceUnit, validate_units

BUNDLE_SCHEMA = 1
JOB_MANIFEST_NAME = "job_manifest.json"
DEFAULT_SENTENCE_PART_SIZE = 40


def format_compact_list_json(
    header: dict[str, Any],
    list_key: str,
    items: list[dict[str, Any]],
) -> str:
    """Serialize a JSON object with a primary list as valid compact 1-item-per-line JSON."""
    prefix_parts = [
        f"{json.dumps(k, ensure_ascii=False)}:{json.dumps(v, ensure_ascii=False, separators=(',', ':'))}"
        for k, v in header.items()
    ]
    prefix_parts.append(f"{json.dumps(list_key, ensure_ascii=False)}:[")
    head = "{" + ",".join(prefix_parts)
    if not items:
        return head + "]}\n"
    rows = [json.dumps(item, ensure_ascii=False, separators=(",", ":")) for item in items]
    return head + "\n" + ",\n".join(rows) + "\n]}\n"


def format_harness_tool_cmd(python_executable: str, subcommand: str, job_dir: Path) -> str:
    """Format the platform-appropriate local `_harness-tool` CLI invocation."""
    py_call = f'& "{python_executable}"' if sys.platform.startswith("win") else f'"{python_executable}"'
    return f'{py_call} -m subtitle_translation _harness-tool {subcommand} --job-dir "{job_dir}"'


def build_source_review_note(source_lang_code: str) -> str:
    """Return the shared ASR source-review policy note used in TASK.md and Stage 1 prompts."""
    if source_lang_code == "en":
        return (
            "For English source text, restore the speaker's actual spoken words accurately (fix ASR errors, NOT speaker personality): "
            "`readability` allows at most 2 word-level edits, `context` allows at most 4 word-level edits, moving existing words is forbidden, "
            "and **punctuation/capitalization edits cost 0 word-change budget**. Actively check **sentence continuity across adjacent units** to fix "
            "missing periods/question marks, false ASR window-cut periods that leave the next unit starting lowercase, stray mid-sentence capitals "
            "after commas (e.g. `, Most people` -> `, most people`), accidental ASR duplicate words (`of of`), ASR grammar slips (`there account` -> "
            "`their account`, `pinned down` -> `pin down`), and proper nouns/terms unified globally. NEVER rewrite colloquial speech into formal prose "
            "(keep `gonna`, `don't`, natural fillers like `well`/`you know`/`like`, dialect, deliberate repetition, and the speaker's own factual claims)."
        )
    return "Make only minimal, high-confidence ASR corrections (punctuation, capitalization, misheard terms) while preserving speaker voice and clause order."


def _normalized_relpath(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix()


def collect_input_digests(job_dir: Path) -> dict[str, str]:
    input_root = job_dir / "input"
    if not input_root.is_dir():
        raise ValueError("harness job input directory is missing")
    digests: dict[str, str] = {}
    for file_path in sorted(p for p in input_root.rglob("*") if p.is_file()):
        digests[_normalized_relpath(input_root, file_path)] = file_sha256(file_path)
    return digests


def verify_input_integrity(job_dir: Path) -> dict[str, Any]:
    manifest = read_json_object(job_dir / JOB_MANIFEST_NAME)
    if manifest.get("schema_version") != BUNDLE_SCHEMA:
        raise ValueError("unsupported harness job manifest schema")
    expected = manifest.get("input_digests")
    if not isinstance(expected, dict) or not expected:
        raise ValueError("harness job manifest missing input digests")
    actual = collect_input_digests(job_dir)
    if actual != expected:
        raise ValueError("harness job read-only input files were modified")
    return manifest


def render_task_markdown(
    *,
    job_dir: Path,
    python_executable: str,
    source_lang_code: str,
    target_lang_code: str,
    source_lang_name: str,
    target_lang_name: str,
    mfa_enabled: bool,
    split_enabled: bool,
    skip_knowledge: bool,
    has_metadata: bool,
    unit_count: int,
    has_proofread_prompt: bool = False,
    proofread_enabled: bool = True,
    has_video: bool = False,
    max_inspect_frames: int = 24,
) -> str:
    commit_cmd = format_harness_tool_cmd(python_executable, "commit-review", job_dir)
    verify_cmd = format_harness_tool_cmd(python_executable, "verify-bundle", job_dir)
    inspect_cmd = format_harness_tool_cmd(python_executable, "inspect-frame", job_dir)
    if skip_knowledge:
        phase_one = (
            "## Phase 1: Frozen Sentences Already Prepared\n"
            "- Knowledge/source review is skipped for this run. `work/sentences_part_*.json` is already generated.\n"
            "- Proceed directly to Phase 2.\n"
        )
    else:
        review_note = build_source_review_note(source_lang_code)
        phase_one = f"""## Phase 1: Research, Glossary, and Source Review
1. Read `input/raw_asr.json` ({unit_count} ASR units), `input/metadata.json`, and `input/prompts/glossary_prompt.md`.
2. Use your web search tools as needed to verify real names, titles, domain terminology, quotes, and likely ASR homophone errors. Combine related terms into concise batched queries (typically 4–10 targeted searches; avoid repetitive micro-searches once key names/terms are verified).
3. Write a concise, high-signal `out/glossary.md` in {target_lang_name} following `input/prompts/glossary_prompt.md` (use compact Markdown tables/bullets — keep every verified term, background fact, tone/humor note, and pun candidate without verbose prose essays{"; for Chinese quoted terms use corner brackets 「」 rather than curly quotes “”/‘’ and keep Pangu spacing around Latin/digits" if target_lang_code == "zh" else ""}).
4. Write `out/source_review.json` in compact 1-line-per-edit JSON using the sparse edit format (any unit ID omitted is kept verbatim as `keep`/`candidate`):
   ```json
   {{"edits":[
     {{"id":12,"{source_lang_code}":"corrected full text of unit 12","basis":"context","reason":"short rationale"}}
   ]}}
   ```
   - `basis` must be `"context"` or `"readability"`.
   - {review_note}
   - If no ASR unit needs editing, write `{{"edits": []}}`.
5. Run the deterministic review gate command:
   ```
   {commit_cmd}
   ```
   - If it returns `"ok": false`, fix the reported entries in `out/glossary.md` or `out/source_review.json` and re-run until `"ok": true`.
   - If `"ok": true` also returns `"source_lint_warnings"` (lowercase fragments, stray post-comma capitals, duplicate ASR words, long unpunctuated run-ons, spoken symbol forms), inspect every flagged `unit_ids` in context, fix genuine ASR punctuation/capitalization/boundary glitches in `out/source_review.json`, and re-run `commit-review` before proceeding to Phase 2.
   - Once clean, the tool writes frozen sentence chunks into `work/sentences_part_001.json`, `work/sentences_part_002.json`, etc.
"""

    if split_enabled:
        subtitle_item_schema = f"""```json
{{"items":[
  {{"id":1,"{target_lang_code}":"natural single-cue {target_lang_name} subtitle (unsplit shorthand)"}},
  {{"id":2,"source_parts":["exact contiguous span 1","exact contiguous span 2"],"target_parts":["matching {target_lang_name} subtitle 1","matching {target_lang_name} subtitle 2"]}}
]}}
```
- **Compact zero-redundancy JSON (required to save tokens)**:
  - For **unsplit single-cue sentences**, write `{{"id": N, "{target_lang_code}": "..."}}` (omit `source_parts` and `target_parts` — downstream automatically maps it to the full frozen sentence).
  - For **split multi-cue sentences (2+ parts)**, write `source_parts` and `target_parts` and **omit the redundant `"{target_lang_code}"` field** (downstream derives sentence text from `target_parts` automatically).
  - Prefer compact JSON (minimal indentation/whitespace) to avoid wasting output tokens.
- `source_parts` (when splitting into 2+ cues) MUST copy exact contiguous spans from each frozen sentence's `"source"` in order, covering every word with no edits, omissions, or word-internal splits (downstream timing alignment depends on exact word matching).
- Optional `"display_source"` (unsplit) or `"display_source_parts"` (split, same length as `source_parts`): omit whenever the frozen source is already clean for display; use ONLY when display-only cleanup is needed (residual punctuation/capitalization, normalizing spoken notation like `r slash anti-work` -> `r/antiwork`, or fixing a clear missed ASR slip) while keeping `source_parts` verbatim for alignment. Preserve speaker voice — never paraphrase spoken English into formal prose.
- `target_parts` MUST have the same length as `source_parts`, contain non-empty natural subtitles, and follow `input/prompts/split_prompt.md`.
- **Anti-Translationese & Natural Flow Rule**: NEVER force stiff English clause-order inversion into `target_parts` just to mirror `source_parts` word-for-word. Use natural flowing target-language clauses (e.g. for Chinese, convert English post-modifiers, passive voice, and trailing temporal/causal clauses into smooth chronological/topic-comment continuation clauses using natural connectors like 「当时…」「结果…」「而那…」「其实…」). If splitting a short or tightly inverted clause would inevitably break target-language word order, keep that clause unified as a single cue."""
    else:
        subtitle_item_schema = f"""```json
{{"items":[{{"id":1,"{target_lang_code}":"natural complete {target_lang_name} translation of the whole sentence"}}]}}
```"""

    metadata_section = (
        """4. Translate `input/metadata.json` into `out/metadata.json` using the same glossary and tone:
   ```json
   {
     "title": "translated title",
     "description": "translated description preserving URLs, handles, and paragraph structure",
     "tags": ["translated tag 1"],
     "chapters": [{"id": 1, "title": "translated chapter title"}]
   }
   ```
   - Preserve every chapter `id` from `input/metadata.json` exactly once; never invent or alter timestamps.
   - If `input/metadata.json` has no chapters, set `"chapters": []`."""
        if has_metadata
        else "4. No metadata translation is required for this run (do not create `out/metadata.json`)."
    )

    alignment_note = (
        "Downstream local windowed MFA will align word and subtitle timing after you finish — never generate timestamps."
        if mfa_enabled
        else "Downstream local ASR word timing projection will assign timestamps after you finish — never generate timestamps."
    )

    zh_style_guard = (
        """
### 中文本位与去翻译腔硬红线（每条字幕必守）
- **先写自然中文，再配分片**：`zh` 整句必须先按成熟中文口语语序自然表达，禁止为了凑 `source_parts` 对齐而把 `zh` 写成英文倒装句。
- **消除欧化结构**：禁止机械直译英文后置定语、后置时间/原因/条件状语（如「他在 2019 年被捕 / 在警方发现证据之后 / 在一台废弃十年的服务器上」）；拆分时改用**中文顺译流水句**（如「2019 年他落网了 / 当时警方挖出了关键证据 / 而那台服务器其实早就荒废了十年」），既贴合说话时间线，又完全像母语者口播。
- **双语单屏舒适长度（中英双向把关）**：中文每条宜控制在 **12–20 字**（超过 **22 字** 有自然逗号/分句边界时主动拆条，尽量 ≤26 字）；对应英文每条宜控制在 **40–70 字符**（超过 **75–80 字符** 且有自然停顿时，即便中文较短也应主动拆条，尽量 ≤90 字符，避免英文折成两行压住中文）。
- **小词逻辑、画面与语义自检**：`and / while / so / only to` 等虚词按真实句间逻辑重选中文小词（转折不硬翻「还」）；补实英文悬空省略（忌干瘪的「便已足够」），避免「以 + 名词 + 同义动词」叠床架屋、多成语连缀作定语及字面违和画面（如 `满身肥皂` → `满身肥皂泡`）；标题与核心双关先在内部比选 2–3 个候选再定稿。
- **杜绝翻译腔高频词**：警惕多余的「被」「进行」「该」「其」「以及」「使得」「有着」「位于」「……的……的……」「在某种程度上」「对于……而言」「作为一个……」「通过……来……」。
- **标点与排版规范**：中文全角、英文/数字半角，**中英/数字之间统一加 1 个盘古空格**（如 `2026 年`、`Source 2 引擎`），引号用直角引号「」（禁用弯引号“”/‘’与双引号『』；朗读古籍/信函/史料或引述他人原话统一加引号，**禁用英式 `，」` 标点**，忌 `「话虽如此，」他说`），省略号用标准双省略号「……」（六点），**严控破折号「——」（仅限话语突然打断，解释/插入语改用自然停顿或拆短句）**，**删除每条字幕末尾逗号、句号和冒号**。
"""
        if target_lang_code == "zh"
        else ""
    )

    if proofread_enabled:
        proofread_step = (
            f"""## Phase 2.5: Standalone Target-Language Read-Through, Back-Check & Source Display Sync (Required)
Before running `verify-bundle`, read `input/prompts/proofread_prompt.md` and do a dedicated **read-through and bilingual back-check** of every `out/subtitles_part_*.json`:
1. Read `target_parts` (or `{target_lang_code}`) sequentially like a native viewer watching the video **without looking at English syntax**, and distinguish three cases: **translation errors** (mistranslation, omission, unsupported addition, shifted negation/scope/epistemic modality — MUST fix), **expression issues** (stiff/inverted syntax, misleading small words/connectors, translationese, dangling omissions, unnatural literal imagery, em-dash overuse, unclear referent, broken pacing — fix when genuinely improved), and **pure preference** (keep already-accurate, natural lines; do not ban words mechanically when natural in context).
2. **Anti-anchoring rewrite & source back-check**: when a line reads stiffly or feels contaminated by source syntax/connectors/em-dashes, **do not patch word-by-word on top of the draft** — set the draft aside, re-express the meaning freshly as natural spoken {target_lang_name}, then **back-check every substantive target rewrite against the source** so polishing never alters facts, subjects/objects, negation, certainty boundaries (`allegedly`/`might`/`unconfirmed`), glossary terms, or comedic/reveal timing.
3. **Sync source display track when needed**: if you notice a residual source punctuation, capitalization, spoken-symbol (`r slash X` -> `r/X`), or unmistakable ASR typo that the target line already got right, set optional `"display_source"` / `"display_source_parts"` instead of editing `source_parts`.
4. Never modify `source_parts` during polish; keep `len(target_parts) == len(source_parts)` for split items.
"""
            if has_proofread_prompt
            else f"""## Phase 2.5: Standalone Target-Language Read-Through, Back-Check & Source Display Sync (Required)
Before running `verify-bundle`, read every `out/subtitles_part_*.json` aloud in pure {target_lang_name} without looking at source syntax, fix genuine translation errors and stiff/inverted phrasing (when a line feels anchored to source syntax or overuses em-dashes, set the draft aside and rewrite freshly in natural spoken {target_lang_name} rather than patching word-by-word, while keeping already-natural lines intact), back-check substantive edits against the source so facts/modality/timing never drift, and use optional `"display_source"` / `"display_source_parts"` if any source line still has residual punctuation/casing/ASR display glitches while keeping `source_parts` untouched.
"""
        )
    else:
        proofread_step = f"""## Phase 2.5: Targeted In-Pass Self-Check & Warning-Driven Polish (`PROOFREAD=0`)
- Self-check each sentence aloud in natural spoken {target_lang_name} **as you write each part** so it is publication-ready on the first write (sync obvious English display glitches via optional `"display_source"` / `"display_source_parts"` right away).
- **Do NOT blindly re-read or `edit_file` every completed part file.** Run `verify-bundle` directly after Phase 2, and ONLY edit the specific parts/items flagged by `errors` or `quality_warnings` (or any genuine mistranslation/awkward line you spot).
- Whenever you rewrite a stiff or translationese-tainted line, **do not patch word-by-word on top of the draft** — re-express the meaning cleanly in natural spoken {target_lang_name} and back-check facts, subjects, negation, and qualifiers against the source.
"""

    visual_section = (
        f"""
## Optional Visual Frame Inspection (On-Demand Only)
- If a line has genuine visual ambiguity (on-screen text, slides/UI, visual gag, or unclear referent), inspect its video frame using the read-only `"t"` (seconds) field on the sentence item in `work/sentences_part_*.json` (never copy `"t"` into output JSON, and never scan `raw_asr.json` to guess timestamps):
  ```
  {inspect_cmd} --at <seconds> [--crop left,top,right,bottom]
  ```
- If you need multiple frames, batch those `inspect-frame` calls in parallel in a single turn, then open the returned `out/_frames/<hash>.jpg` files in parallel in the next turn.
- Returns JSON `{{"ok": true, "path": "out/_frames/<hash>.jpg", "timestamp": ...}}`; use normalized `--crop` coordinates (`0 <= left < right <= 1`, `0 <= top < bottom <= 1`) only to zoom small text.
- Hard quota: at most {max_inspect_frames} extracted frames per job. Never extract frames routinely for ordinary dialogue.
"""
        if has_video and max_inspect_frames > 0
        else ""
    )

    return f"""# Subtitle Translation Semantic Job ({source_lang_name} [{source_lang_code}] -> {target_lang_name} [{target_lang_code}])

You are responsible for the complete semantic translation workflow inside this isolated job workspace.
{alignment_note}

## Workspace Rules (Strictly Enforced)
- `input/` is read-only. Never modify anything in `input/` or `work/`.
- Write your deliverables ONLY inside `out/`.
- **Headless Efficiency Rule**: This is an automated headless run — skip planning-checklist tools (`update_steps`) and shell directory-listing commands (`ls`/`Get-ChildItem`/`dir`). Keep internal reasoning focused on genuinely tricky lines (puns, idioms, complex clause reordering, ambiguity, callbacks) and write straightforward short dialogue directly without rehearsing every routine sentence twice in reasoning.
- **Context Discipline Rule**: Stay strictly inside this job workspace — NEVER inspect repository source code outside this job directory, and NEVER read `job_manifest.json` (it is an internal integrity file for local gate scripts). Keeping your context focused on the prompt rules, glossary, and current chunk directly preserves translation quality.
- Perform natural language translation and subtitle splitting semantically yourself (you may organize work across files or subagents as you see fit, but NEVER write mechanical regex/script translators or naive comma-splitting scripts to substitute for semantic translation/splitting).
- **Subagent Prompt Forwarding Rule**: If you delegate any `work/sentences_part_*.json` to subagents, EVERY subagent MUST read `input/prompts/translate_prompt.md`, `input/prompts/split_prompt.md`,{(' `input/prompts/proofread_prompt.md`,' if has_proofread_prompt else '')} and `out/glossary.md` before writing a single line — never let a subagent translate without the full prompt rules.
- Preserve full terminology consistency with `out/glossary.md` across every part and metadata.
{visual_section}
{phase_one}
## Phase 2: Translation, Subtitle Splitting, and Metadata
1. Right as you begin Phase 2 (after `commit-review` succeeds), **re-read** `input/prompts/translate_prompt.md`, `input/prompts/split_prompt.md`, and `out/glossary.md` (if present) so all style, splitting, and punctuation rules are fresh at the top of your working context.
{zh_style_guard}2. Process frozen sentence chunks **one part at a time** (do NOT bulk-read every `work/sentences_part_*.json` upfront before writing `out/subtitles_part_001.json`): read `work/sentences_part_001.json` -> write `out/subtitles_part_001.json`, then read `work/sentences_part_002.json` -> write `out/subtitles_part_002.json`, and repeat until all parts are complete. If there are more than 3 parts, briefly re-check the core rules in `input/prompts/translate_prompt.md` and `out/glossary.md` every 3 parts so style discipline never decays in later chunks.
3. For each `work/sentences_part_NNN.json`, write the matching `out/subtitles_part_NNN.json`:
{subtitle_item_schema}
{metadata_section}

{proofread_step}
## Phase 3: Final Verification Gate
Run the final verification gate command:
   ```
   {verify_cmd}
   ```
   - If it returns `"ok": false`, fix every reported issue and re-run until `"ok": true`.
   - Do not finish until `verify-bundle` returns `"ok": true`.
"""


def compute_job_identity(
    *,
    source_json_sha256: str,
    source_lang_code: str,
    target_lang_code: str,
    mfa_enabled: bool,
    split_enabled: bool,
    skip_knowledge: bool,
    glossary_prompt: str,
    translate_prompt: str,
    split_prompt: str,
    proofread_prompt: str = "",
) -> str:
    """Compute the deterministic identity hash for a harness job's semantic inputs."""
    identity_payload: dict[str, Any] = {
        "schema": BUNDLE_SCHEMA,
        "source_json_sha256": source_json_sha256,
        "languages": [source_lang_code, target_lang_code],
        "mfa_enabled": mfa_enabled,
        "split_enabled": split_enabled,
        "skip_knowledge": skip_knowledge,
        "glossary_prompt_sha256": text_sha256(glossary_prompt),
        "translate_prompt_sha256": text_sha256(translate_prompt),
        "split_prompt_sha256": text_sha256(split_prompt),
    }
    if proofread_prompt:
        identity_payload["proofread_prompt_sha256"] = text_sha256(proofread_prompt)
    return json_sha256(identity_payload)


def build_metadata_payload(metadata: dict[str, Any], chapters: list[Chapter]) -> dict[str, Any]:
    """Build the normalized input/metadata.json payload for a harness job."""
    raw_desc = str(metadata.get("description", ""))
    effective_desc = strip_description_chapter_block(raw_desc) if chapters else raw_desc
    return {
        "title": str(metadata.get("title", "")),
        "url": str(metadata.get("url", "")),
        "description": effective_desc,
        "tags": [str(tag) for tag in metadata.get("tags", [])],
        "chapters": [{"id": chapter.id, "title": chapter.title} for chapter in chapters],
    }


def build_chapters_manifest(chapters: list[Chapter]) -> list[dict[str, Any]]:
    """Build the normalized chapter list stored in job_manifest.json."""
    return [
        {"id": chapter.id, "start_time": chapter.start_time, "title": chapter.title}
        for chapter in chapters
    ]


def prepare_job_bundle(
    *,
    project_dir: Path,
    source_json_path: Path,
    source_units: list[SourceUnit],
    source_lang_code: str,
    target_lang_code: str,
    source_lang_name: str,
    target_lang_name: str,
    mfa_enabled: bool,
    split_enabled: bool,
    skip_knowledge: bool,
    glossary_prompt: str,
    translate_prompt: str,
    split_prompt: str,
    metadata: dict[str, Any],
    chapters: list[Chapter],
    has_metadata: bool | None = None,
    sentence_part_size: int = DEFAULT_SENTENCE_PART_SIZE,
    existing_glossary_path: Path | None = None,
    reuse_glossary: bool = False,
    python_executable: str | None = None,
    proofread_prompt: str = "",
    proofread_enabled: bool = True,
    video_path: Path | None = None,
    ffmpeg_executable: str = "ffmpeg",
    max_inspect_frames: int = 24,
) -> Path:
    """Create an isolated harness job workspace under .asr_work/harness_jobs/."""
    validate_units(source_units)
    if sentence_part_size <= 0:
        raise ValueError("sentence_part_size must be positive")
    source_sha256 = file_sha256(source_json_path)
    py_exe = str(Path(python_executable or sys.executable).resolve())

    if has_metadata is None:
        has_metadata = bool(str(metadata.get("description", "")).strip() or chapters)

    effective_proofread_prompt = proofread_prompt if proofread_enabled else ""
    identity = compute_job_identity(
        source_json_sha256=source_sha256,
        source_lang_code=source_lang_code,
        target_lang_code=target_lang_code,
        mfa_enabled=mfa_enabled,
        split_enabled=split_enabled,
        skip_knowledge=skip_knowledge,
        glossary_prompt=glossary_prompt,
        translate_prompt=translate_prompt,
        split_prompt=split_prompt,
        proofread_prompt=effective_proofread_prompt,
    )
    job_dir = (project_dir / ".asr_work" / "harness_jobs" / identity / uuid.uuid4().hex).resolve()
    input_dir = job_dir / "input"
    prompts_dir = input_dir / "prompts"
    work_dir = job_dir / "work"
    out_dir = job_dir / "out"
    prompts_dir.mkdir(parents=True, exist_ok=True)
    work_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)

    atomic_write_text(
        input_dir / "raw_asr.json",
        format_compact_list_json(
            {"language": source_lang_code},
            "units",
            [{"id": unit.id, "text": unit.text} for unit in source_units],
        ),
    )
    atomic_write_json(input_dir / "metadata.json", build_metadata_payload(metadata, chapters))
    atomic_write_text(prompts_dir / "glossary_prompt.md", glossary_prompt)
    atomic_write_text(prompts_dir / "translate_prompt.md", translate_prompt)
    atomic_write_text(prompts_dir / "split_prompt.md", split_prompt)
    if effective_proofread_prompt:
        atomic_write_text(prompts_dir / "proofread_prompt.md", effective_proofread_prompt)

    if reuse_glossary and existing_glossary_path and existing_glossary_path.is_file():
        shutil.copyfile(existing_glossary_path, out_dir / "glossary.md")

    resolved_video = str(video_path.resolve()) if (video_path is not None and video_path.is_file()) else ""
    max_video_seconds = max((float(unit.end) for unit in source_units), default=0.0)
    clamped_frame_quota = max(0, int(max_inspect_frames))
    input_digests = collect_input_digests(job_dir)
    manifest = {
        "schema_version": BUNDLE_SCHEMA,
        "job_identity": identity,
        "project_dir": str(project_dir.resolve()),
        "source_json_path": str(source_json_path.resolve()),
        "source_json_sha256": source_sha256,
        "video_path": resolved_video,
        "max_video_seconds": max_video_seconds,
        "ffmpeg_executable": ffmpeg_executable or "ffmpeg",
        "max_inspect_frames": clamped_frame_quota,
        "source_lang_code": source_lang_code,
        "target_lang_code": target_lang_code,
        "source_lang_name": source_lang_name,
        "target_lang_name": target_lang_name,
        "mfa_enabled": bool(mfa_enabled),
        "split_enabled": bool(split_enabled),
        "skip_knowledge": bool(skip_knowledge),
        "proofread_enabled": bool(proofread_enabled),
        "has_metadata": has_metadata,
        "sentence_part_size": int(sentence_part_size),
        "python_executable": py_exe,
        "input_digests": input_digests,
        "source_units": [asdict(unit) for unit in source_units],
        "chapters": build_chapters_manifest(chapters),
        "prompt_digests": {
            "glossary": text_sha256(glossary_prompt),
            "translate": text_sha256(translate_prompt),
            "split": text_sha256(split_prompt),
            **({"proofread": text_sha256(effective_proofread_prompt)} if effective_proofread_prompt else {}),
        },
    }
    atomic_write_json(job_dir / JOB_MANIFEST_NAME, manifest)

    task_md = render_task_markdown(
        job_dir=job_dir,
        python_executable=py_exe,
        source_lang_code=source_lang_code,
        target_lang_code=target_lang_code,
        source_lang_name=source_lang_name,
        target_lang_name=target_lang_name,
        mfa_enabled=mfa_enabled,
        split_enabled=split_enabled,
        skip_knowledge=skip_knowledge,
        has_metadata=has_metadata,
        unit_count=len(source_units),
        has_proofread_prompt=bool(effective_proofread_prompt),
        proofread_enabled=bool(proofread_enabled),
        has_video=bool(resolved_video),
        max_inspect_frames=clamped_frame_quota,
    )
    atomic_write_text(job_dir / "TASK.md", task_md)
    return job_dir
