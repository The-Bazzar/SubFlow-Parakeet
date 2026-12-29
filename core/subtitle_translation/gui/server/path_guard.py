"""Canonical filesystem path validation and workspace scoping for the v4 local server."""

from __future__ import annotations

import ctypes
import logging
import os
import string
import sys
from collections.abc import Sequence
from pathlib import Path

logger = logging.getLogger(__name__)

_DARWIN_PRIVATE_PREFIXES = ("/private/var", "/private/tmp", "/private/etc")


def _darwin_alias_for_real_path(real_path: str) -> str | None:
    """Map macOS canonical ``/private/{var,tmp,etc}`` paths back to their standard symlink alias."""
    for pfx in _DARWIN_PRIVATE_PREFIXES:
        if real_path == pfx or real_path.startswith(pfx + "/"):
            return real_path[len("/private") :]
    return None


def _win_short_path(trusted_path: str) -> str | None:
    """Return Windows 8.3 short path for an already-trusted filesystem path, or None."""
    if os.name != "nt":
        return None
    try:
        buf_len = 32768
        buf = ctypes.create_unicode_buffer(buf_len)
        res = ctypes.windll.kernel32.GetShortPathNameW(trusted_path, buf, buf_len)
        if 0 < res < buf_len and buf.value:
            return os.path.normpath(buf.value)
    except (OSError, AttributeError, ValueError):
        logger.debug("GetShortPathNameW unavailable for %s", trusted_path)
    return None


def _local_fs_roots() -> tuple[str, ...]:
    """Return static local filesystem root anchors (excludes UNC/network paths)."""
    if os.name == "nt":
        return tuple(f"{letter}:\\" for letter in string.ascii_uppercase)
    return ("/",)


def _match_child_entry(parent: Path, part: str, *, want_dir: bool | None = None) -> Path | None:
    """Resolve a single path segment directly from OS directory entries under ``parent``."""
    if not part or part in {".", ".."} or "/" in part or "\\" in part or "\x00" in part:
        return None
    target_key = part.lower() if os.name == "nt" else part
    check_short = os.name == "nt" and "~" in part
    try:
        with os.scandir(parent) as entries:
            for entry in entries:
                entry_key = entry.name.lower() if os.name == "nt" else entry.name
                matched = entry_key == target_key
                if not matched and check_short:
                    short_full = _win_short_path(entry.path)
                    if short_full and os.path.basename(short_full).lower() == target_key:
                        matched = True
                if not matched:
                    continue
                if want_dir is True and not entry.is_dir(follow_symlinks=True):
                    return None
                if want_dir is False and not entry.is_file(follow_symlinks=True):
                    return None
                return Path(entry.path)
    except OSError:
        return None
    return None


def _is_within_base(candidate: Path, base: Path) -> bool:
    base_norm = os.path.normpath(os.path.realpath(str(base)))
    cand_norm = os.path.normpath(os.path.realpath(str(candidate)))
    if os.name == "nt":
        base_cmp = base_norm.lower()
        cand_cmp = cand_norm.lower()
    else:
        base_cmp = base_norm
        cand_cmp = cand_norm
    prefix = base_cmp if base_cmp.endswith(os.sep) else base_cmp + os.sep
    return cand_cmp == base_cmp or cand_cmp.startswith(prefix)


def _split_drive_and_parts(norm_path: str) -> tuple[str, list[str]]:
    drive, tail = os.path.splitdrive(norm_path)
    parts = [p for p in tail.split(os.sep) if p and p != "."]
    return drive, parts


def _relative_parts_under(raw_path: str, base: Path) -> list[str] | None:
    """Compute normalized relative path parts via pure string ops if ``raw_path`` lies within ``base``."""
    if not raw_path or "\x00" in raw_path:
        return None
    expanded = os.path.expanduser(raw_path.strip())

    # Build trusted prefix variants (realpath + abspath + macOS /private symlink alias + Windows 8.3 equivalents)
    base_real = os.path.normpath(os.path.realpath(str(base)))
    base_abs = os.path.normpath(os.path.abspath(str(base)))
    base_short = _win_short_path(base_real)
    base_variants: list[str] = [base_real]
    if base_abs not in base_variants:
        base_variants.append(base_abs)
    if sys.platform == "darwin":
        darwin_alias = _darwin_alias_for_real_path(base_real)
        if darwin_alias and darwin_alias not in base_variants:
            base_variants.append(darwin_alias)

    # First check relative paths (no drive / leading slash)
    if not os.path.isabs(expanded):
        cand_norm = os.path.normpath(os.path.join(base_real, expanded))
        if os.name == "nt":
            b_cmp, c_cmp = base_real.lower(), cand_norm.lower()
        else:
            b_cmp, c_cmp = base_real, cand_norm
        prefix = b_cmp if b_cmp.endswith(os.sep) else b_cmp + os.sep
        if c_cmp == b_cmp:
            return []
        if c_cmp.startswith(prefix):
            rel = cand_norm[len(prefix) :]
            parts = [p for p in rel.split(os.sep) if p and p != "."]
            return None if any(p == ".." for p in parts) else parts
        return None

    cand_norm = os.path.normpath(expanded)
    cand_drive, cand_parts = _split_drive_and_parts(cand_norm)
    if any(p == ".." for p in cand_parts):
        return None

    # Compare absolute path segment-by-segment against trusted base variants (supports macOS /var & Windows 8.3 paths)
    for variant in base_variants:
        b_drive, b_parts = _split_drive_and_parts(variant)
        if os.name == "nt":
            if cand_drive.lower() != b_drive.lower():
                continue
        elif cand_drive != b_drive:
            continue
        if len(cand_parts) < len(b_parts):
            continue

        short_parts: list[str] | None = None
        if os.name == "nt" and base_short:
            _, sp = _split_drive_and_parts(base_short)
            if len(sp) == len(b_parts):
                short_parts = sp

        matched = True
        for idx, b_seg in enumerate(b_parts):
            c_seg = cand_parts[idx]
            if os.name == "nt":
                allowed = {b_seg.lower()}
                if short_parts is not None:
                    allowed.add(short_parts[idx].lower())
                if c_seg.lower() not in allowed:
                    matched = False
                    break
            elif c_seg != b_seg:
                matched = False
                break
        if matched:
            return cand_parts[len(b_parts) :]
    return None


def resolve_scoped_existing_path(
    raw_path: str,
    allowed_roots: Sequence[Path],
    *,
    want_file: bool | None = None,
    allowed_exts: frozenset[str] | None = None,
) -> Path:
    """Resolve an existing file/directory strictly inside ``allowed_roots`` via OS directory entries."""
    for root in allowed_roots:
        base = Path(os.path.normpath(os.path.realpath(str(root))))
        parts = _relative_parts_under(raw_path, root)
        if parts is None:
            continue
        cur = base
        ok = True
        for idx, part in enumerate(parts):
            is_last = idx == len(parts) - 1
            seg_want_dir = (not want_file) if (is_last and want_file is not None) else (None if is_last else True)
            nxt = _match_child_entry(cur, part, want_dir=seg_want_dir)
            if nxt is None:
                ok = False
                break
            cur = nxt
        if not ok:
            continue
        if not _is_within_base(cur, base):
            continue
        if want_file is True and not cur.is_file():
            continue
        if want_file is False and not cur.is_dir():
            continue
        if allowed_exts is not None and cur.suffix.lower() not in allowed_exts:
            raise PermissionError("不支持访问该文件扩展名")
        return cur
    raise PermissionError("路径不存在或超出当前工作区允许范围")


def resolve_scoped_writable_file(raw_path: str, allowed_roots: Sequence[Path]) -> Path:
    """Resolve an existing or new writable file path strictly inside ``allowed_roots``."""
    try:
        return resolve_scoped_existing_path(raw_path, allowed_roots, want_file=True)
    except PermissionError:
        logger.debug("Writable target does not exist yet; checking scoped parent directory")

    for root in allowed_roots:
        base = Path(os.path.normpath(os.path.realpath(str(root))))
        parts = _relative_parts_under(raw_path, root)
        if not parts:
            continue
        parent = base
        ok = True
        for part in parts[:-1]:
            nxt = _match_child_entry(parent, part, want_dir=True)
            if nxt is None:
                ok = False
                break
            parent = nxt
        if not ok or not _is_within_base(parent, base):
            continue
        leaf = parts[-1]
        if not leaf or leaf in {".", ".."} or "/" in leaf or "\\" in leaf or "\x00" in leaf:
            continue
        # Only allow clean filenames matching strict character safety (no control chars)
        if any(ord(ch) < 32 for ch in leaf):
            continue
        candidate_str = os.path.normpath(os.path.join(str(parent), leaf))
        base_str = str(base)
        base_prefix = base_str if base_str.endswith(os.sep) else base_str + os.sep
        if candidate_str.startswith(base_prefix):
            return Path(candidate_str)

    raise PermissionError("目标路径不在当前工作区允许范围内")


def validate_local_directory(raw_path: str) -> Path:
    """Validate and resolve a user-chosen local directory without allowing traversal or UNC paths."""
    cleaned = raw_path.strip()
    if not cleaned or "\x00" in cleaned:
        raise ValueError("目录路径无效")
    if ".." in Path(cleaned).parts:
        raise ValueError("目录路径不能包含相对上级目录")

    expanded = os.path.normpath(os.path.abspath(os.path.expanduser(cleaned)))
    matched_root: Path | None = None
    rest = ""
    for anchor in _local_fs_roots():
        if os.name == "nt":
            if expanded.upper().startswith(anchor):
                matched_root = Path(anchor)
                rest = expanded[len(anchor) :]
                break
        else:
            if expanded.startswith(anchor):
                matched_root = Path(anchor)
                rest = expanded[len(anchor) :]
                break

    if matched_root is None:
        raise ValueError("仅支持本机磁盘目录")

    parts = [p for p in rest.split(os.sep) if p and p != "."]
    cur = matched_root
    for part in parts:
        nxt = _match_child_entry(cur, part, want_dir=True)
        if nxt is None:
            raise ValueError("所选目录不存在或无法访问")
        cur = nxt
    return cur.resolve()


def validate_local_file(raw_path: str, *, allowed_exts: set[str] | None = None) -> Path:
    """Validate and resolve a user-chosen local file without allowing traversal or UNC paths."""
    cleaned = raw_path.strip()
    if not cleaned or "\x00" in cleaned:
        raise ValueError("文件路径无效")
    if ".." in Path(cleaned).parts:
        raise ValueError("文件路径不能包含相对上级目录")

    expanded = os.path.normpath(os.path.abspath(os.path.expanduser(cleaned)))
    matched_root: Path | None = None
    rest = ""
    for anchor in _local_fs_roots():
        if os.name == "nt":
            if expanded.upper().startswith(anchor):
                matched_root = Path(anchor)
                rest = expanded[len(anchor) :]
                break
        else:
            if expanded.startswith(anchor):
                matched_root = Path(anchor)
                rest = expanded[len(anchor) :]
                break

    if matched_root is None:
        raise ValueError("仅支持本机磁盘文件")

    parts = [p for p in rest.split(os.sep) if p and p != "."]
    if not parts:
        raise ValueError("文件路径无效")
    cur = matched_root
    for idx, part in enumerate(parts):
        is_last = idx == len(parts) - 1
        nxt = _match_child_entry(cur, part, want_dir=not is_last)
        if nxt is None:
            raise ValueError("所选文件不存在或无法访问")
        cur = nxt
    resolved = cur.resolve()
    if allowed_exts is not None and resolved.suffix.lower() not in allowed_exts:
        raise ValueError("不支持的文件扩展名")
    return resolved
