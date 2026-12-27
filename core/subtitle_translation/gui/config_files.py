"""Providers JSON and editable project/workspace configuration file I/O for the GUI."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from filelock import FileLock

from ..artifacts import atomic_write_json, atomic_write_text, read_json_object
from ..model_context import configured_limit
from .env_schema import _read_example_text


CONFIG_FILES: dict[str, dict[str, Any]] = {
    "providers": {
        "filename": "providers.json",
        "example": "providers.example.json",
        "scope": "project",
        "format": "json",
        "label": "LLM API 提供商配置",
        "description": "配置各直连 API 厂商的接口地址、认证方式、默认模型与上下文上限。",
    },
    "tavily_domains": {
        "filename": "tavily_domains.json",
        "example": "tavily_domains.example.json",
        "scope": "project",
        "format": "json",
        "label": "Tavily 搜索域名规则",
        "description": "配置术语联网搜索的全局域名和主题域名映射。",
    },
    "glossary_prompt": {
        "filename": "glossary_prompt.md",
        "example": "glossary_prompt.example.md",
        "scope": "project",
        "format": "markdown",
        "label": "Glossary 提示词",
        "description": "本地术语知识库构建提示词（仅修改本地副本，不触及包内 example）。",
    },
    "translate_prompt": {
        "filename": "translate_prompt.md",
        "example": "translate_prompt.example.md",
        "scope": "project",
        "format": "markdown",
        "label": "Translate 提示词",
        "description": "本地整句翻译风格与术语提示词。",
    },
    "split_prompt": {
        "filename": "split_prompt.md",
        "example": "split_prompt.example.md",
        "scope": "project",
        "format": "markdown",
        "label": "Split 断句提示词",
        "description": "本地字幕语义断句提示词。",
    },
    "proofread_prompt": {
        "filename": "proofread_prompt.md",
        "example": "proofread_prompt.example.md",
        "scope": "project",
        "format": "markdown",
        "label": "Proofread 校对提示词",
        "description": "本地纯译文校对提示词。",
    },
    "template_ass": {
        "filename": "template.ass",
        "example": "template.ass.example",
        "scope": "project",
        "format": "ass",
        "label": "ASS 字幕样式模板",
        "description": "定义导出源文/译文/双语 ASS 的分辨率与 [V4+ Styles] 样式。",
    },
    "cookies": {
        "filename": "cookies.txt",
        "example": None,
        "scope": "workspace",
        "format": "text",
        "label": "YouTube Cookies（工作区）",
        "description": "位于当前输出工作区根目录，供 yt-dlp 读取。",
    },
}


def load_providers(project_dir: Path) -> dict[str, Any]:
    path = Path(project_dir).resolve() / "providers.json"
    example = json.loads(_read_example_text("providers.example.json"))
    exists = path.is_file()
    providers = read_json_object(path) if exists else {}
    return {
        "path": str(path),
        "exists": exists,
        "providers": providers,
        "example": example,
    }


def validate_providers(providers: Any) -> None:
    if not isinstance(providers, dict):
        raise ValueError("providers.json 顶层必须是 JSON 对象")
    for name, entry in providers.items():
        if not isinstance(name, str) or not name.strip():
            raise ValueError("provider 名称不能为空")
        if not isinstance(entry, dict):
            raise ValueError(f"provider '{name}' 必须是 JSON 对象")
        url = entry.get("url")
        if not isinstance(url, str) or not url.strip():
            raise ValueError(f"provider '{name}' 必须包含非空 url")
        if "extra_headers" in entry and not isinstance(entry["extra_headers"], dict):
            raise ValueError(f"provider '{name}' 的 extra_headers 必须是对象")
        if "request_kwargs" in entry and not isinstance(entry["request_kwargs"], dict):
            raise ValueError(f"provider '{name}' 的 request_kwargs 必须是对象")
        if "model_info" in entry and entry["model_info"] is not None:
            configured_limit(entry, "__validation_probe__")


def save_providers(project_dir: Path, providers: dict[str, Any]) -> dict[str, Any]:
    validate_providers(providers)
    path = Path(project_dir).resolve() / "providers.json"
    with FileLock(str(path) + ".lock", timeout=5):
        atomic_write_json(path, providers)
    return load_providers(project_dir)


def _resolve_config_file_path(project_dir: Path, workspace_dir: Path, key: str) -> tuple[dict[str, Any], Path]:
    spec = CONFIG_FILES.get(key)
    if spec is None:
        raise KeyError(f"unsupported config file key: {key}")
    root = Path(workspace_dir if spec["scope"] == "workspace" else project_dir).resolve()
    return spec, root / spec["filename"]


def list_config_files(project_dir: Path, workspace_dir: Path) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for key, spec in CONFIG_FILES.items():
        _, path = _resolve_config_file_path(project_dir, workspace_dir, key)
        stat_info = path.stat() if path.is_file() else None
        items.append({
            "key": key,
            "filename": spec["filename"],
            "label": spec["label"],
            "description": spec["description"],
            "format": spec["format"],
            "scope": spec["scope"],
            "can_reset": spec["example"] is not None,
            "path": str(path),
            "exists": stat_info is not None,
            "size": stat_info.st_size if stat_info else 0,
        })
    return items


def read_config_file(project_dir: Path, workspace_dir: Path, key: str) -> dict[str, Any]:
    spec, path = _resolve_config_file_path(project_dir, workspace_dir, key)
    exists = path.is_file()
    content = path.read_text(encoding="utf-8", errors="replace") if exists else ""
    example_content = _read_example_text(spec["example"]) if spec["example"] else None
    return {
        "key": key,
        "filename": spec["filename"],
        "label": spec["label"],
        "description": spec["description"],
        "format": spec["format"],
        "scope": spec["scope"],
        "can_reset": spec["example"] is not None,
        "path": str(path),
        "exists": exists,
        "content": content,
        "example_content": example_content,
    }


def write_config_file(project_dir: Path, workspace_dir: Path, key: str, content: str) -> dict[str, Any]:
    spec, path = _resolve_config_file_path(project_dir, workspace_dir, key)
    if not isinstance(content, str):
        raise ValueError("content must be a string")
    if spec["format"] == "json":
        parsed = json.loads(content)
        if not isinstance(parsed, dict):
            raise ValueError(f"{spec['filename']} 顶层必须是 JSON 对象")
        if key == "providers":
            validate_providers(parsed)
        normalized = json.dumps(parsed, ensure_ascii=False, indent=2) + "\n"
    else:
        normalized = content.replace("\r\n", "\n")
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(path, normalized)
    return read_config_file(project_dir, workspace_dir, key)


def reset_config_file(project_dir: Path, workspace_dir: Path, key: str) -> dict[str, Any]:
    spec, path = _resolve_config_file_path(project_dir, workspace_dir, key)
    if not spec["example"]:
        raise ValueError(f"{spec['filename']} 没有内置示例模板")
    example_content = _read_example_text(spec["example"]).replace("\r\n", "\n")
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(path, example_content)
    return read_config_file(project_dir, workspace_dir, key)
