"""Project video metadata reading, description filtering, and glossary file I/O."""

from __future__ import annotations

import ast
import json
import os
import re
from datetime import datetime, timezone

from subtitle_translation.artifacts import atomic_write_text
from subtitle_translation.llm_session import _read_text_file
from subtitle_translation.project_logging import log
from subtitle_translation.transcript_models import TranscriptContext

GLOSSARY_FALLBACK_MARKER = "<!-- subtitle-translation: glossary fallback -->"

DESCRIPTION_NOISE_PATTERNS = [
    r"https?://",
    r"\bwww\.",
    r"\b(?:patreon|merch|shop|store|discount|sponsor|sponsored|affiliate)\b",
    r"\b(?:subscribe|follow|newsletter|instagram|twitter|x\.com|tiktok|discord|facebook|threads)\b",
    r"\b(?:use\s+code|promo\s+code|coupon)\b",
    r"\b(?:chapters?|timestamps?)\b",
    r"(?:©|\bcopyright\b)",
]


def load_description(desc_path: str) -> str:
    if not desc_path or not os.path.isfile(desc_path):
        return ""
    try:
        content = _read_text_file(desc_path).strip()
        if len(content) > 2000:
            content = content[:2000].rsplit("\n", 1)[0]
        return (
            "\n\nThe following is the video description. Use it for domain terms, "
            "proper names, and context:\n\n"
            + content
            if content
            else ""
        )
    except OSError:
        return ""


def load_glossary(glossary_path: str) -> str:
    if not glossary_path or not os.path.isfile(glossary_path):
        return ""
    try:
        content = "\n".join(
            line
            for line in _read_text_file(glossary_path).splitlines()
            if not line.startswith(GLOSSARY_FALLBACK_MARKER)
        ).strip()
    except OSError:
        return ""
    if not content:
        return ""
    return (
        "\n\n以下是本视频的术语知识库, 请在翻译、校对和简介翻译时严格遵循其中的术语理解、"
        "推荐译法、语气判断和一致性要求:\n\n"
        + content
    )


def load_glossary_prompt_context(glossary_path: str) -> str:
    return load_glossary(glossary_path)


def read_video_metadata_fields(ctx: TranscriptContext) -> dict:
    title = ctx.base
    webpage_url = ""
    uploader = ""
    upload_time = ""
    tags: list[str] = []
    if os.path.isfile(ctx.info_json):
        try:
            with open(ctx.info_json, encoding="utf-8") as f:
                info = json.load(f)
            if isinstance(info, dict):
                title = info.get("title") or title
                webpage_url = info.get("webpage_url") or ""
                uploader = str(info.get("uploader") or info.get("channel") or "")
                timestamp = info.get("timestamp")
                if timestamp:
                    try:
                        upload_time = datetime.fromtimestamp(float(timestamp), tz=timezone.utc).strftime(
                            "%Y-%m-%dT%H:%M:%S%z"
                        )
                        upload_time = upload_time[:-2] + ":" + upload_time[-2:]
                    except (TypeError, ValueError, OSError, OverflowError):
                        upload_time = ""
                if not upload_time:
                    upload_date = str(info.get("upload_date") or "")
                    if len(upload_date) == 8 and upload_date.isdigit():
                        upload_time = f"{upload_date[:4]}-{upload_date[4:6]}-{upload_date[6:8]}"
            else:
                log("DEBUG", f"Ignoring non-object video metadata in {ctx.info_json}: {type(info).__name__}", stage="metadata")
        except (OSError, ValueError, TypeError) as err:
            log("DEBUG", f"Failed to read video metadata from {ctx.info_json}: {type(err).__name__}: {err}", stage="metadata")
    if os.path.isfile(ctx.tags):
        try:
            raw = _read_text_file(ctx.tags)
            for line in raw.strip().splitlines():
                line = line.strip()
                if line.startswith("[") and line.endswith("]"):
                    try:
                        parsed = ast.literal_eval(line)
                        if isinstance(parsed, list):
                            tags.extend(str(t) for t in parsed)
                    except (ValueError, SyntaxError):
                        pass
        except (OSError, UnicodeDecodeError) as err:
            log("DEBUG", f"Failed to read video tags from {ctx.tags}: {type(err).__name__}: {err}", stage="metadata")
    tags = list(dict.fromkeys(tags))
    desc_text = _read_text_file(ctx.desc).strip() if os.path.isfile(ctx.desc) else ""
    return {
        "title": str(title),
        "webpage_url": str(webpage_url),
        "uploader": uploader,
        "upload_time": upload_time,
        "description": desc_text,
        "tags": tags,
    }


def read_metadata(ctx: TranscriptContext) -> tuple[str, str, list[str]]:
    fields = read_video_metadata_fields(ctx)
    return fields["title"], fields["webpage_url"], fields["tags"]


def read_metadata_header(ctx: TranscriptContext) -> str:
    fields = read_video_metadata_fields(ctx)
    if not any(fields.get(key) for key in ("title", "webpage_url", "uploader", "upload_time")):
        return ""

    return (
        f"原视频：{fields['webpage_url']}\n"
        f"原标题：{fields['title']}\n"
        f"原作者：{fields['uploader']}\n"
        f"上传时间：{fields['upload_time']}\n"
        f"\n=====\n\n"
    )


def filter_video_description_for_glossary(description: str, max_chars: int = 1600) -> tuple[str, bool]:
    kept_lines: list[str] = []
    filtered = False
    blank_pending = False
    for raw_line in description.splitlines():
        line = raw_line.strip()
        if not line:
            blank_pending = bool(kept_lines)
            continue
        lowered = line.lower()
        if any(re.search(pattern, lowered, re.IGNORECASE) for pattern in DESCRIPTION_NOISE_PATTERNS):
            filtered = True
            continue
        if re.fullmatch(r"[\W_]+", line):
            filtered = True
            continue
        if blank_pending and kept_lines:
            kept_lines.append("")
        kept_lines.append(line)
        blank_pending = False

    text = "\n".join(kept_lines).strip()
    if len(text) > max_chars:
        text = text[:max_chars].rstrip()
        filtered = True
    return text, filtered


def build_local_glossary_metadata_section(ctx: TranscriptContext) -> str:
    fields = read_video_metadata_fields(ctx)
    lines = ["## 视频元信息", ""]
    if fields["webpage_url"]:
        lines.append(f"原视频：{fields['webpage_url']}")
    if fields["title"]:
        lines.append(f"原标题：{fields['title']}")
    if fields["uploader"]:
        lines.append(f"原作者：{fields['uploader']}")
    if fields["upload_time"]:
        lines.append(f"上传时间：{fields['upload_time']}")
    if fields["tags"]:
        lines.append(f"标签：{', '.join(fields['tags'])}")
    if fields["description"]:
        description, filtered = filter_video_description_for_glossary(fields["description"])
        if description:
            lines.extend(["", "原简介：", "", description])
        if filtered:
            lines.extend(["", "已过滤简介中的推广链接、社媒链接、赞助信息和纯 URL 行。"])
    section = "\n".join(lines).strip()
    return section if section != "## 视频元信息" else ""


def ensure_local_metadata_in_glossary(glossary: str, ctx: TranscriptContext) -> str:
    clean_glossary = glossary.strip()
    if "## 视频元信息" in clean_glossary:
        return clean_glossary
    metadata_section = build_local_glossary_metadata_section(ctx)
    if not metadata_section:
        return clean_glossary
    if not clean_glossary:
        return metadata_section
    return f"{metadata_section}\n\n{clean_glossary}"


def write_glossary_file(ctx: TranscriptContext, glossary: str) -> str:
    clean_glossary = glossary.strip()
    if not clean_glossary:
        return ""
    atomic_write_text(ctx.glossary, clean_glossary + "\n")
    return clean_glossary
