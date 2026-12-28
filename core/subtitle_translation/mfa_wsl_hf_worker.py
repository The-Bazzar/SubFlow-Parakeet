"""Self-contained WSL MFA ``align_hf --use_g2p`` corpus runner.

Executes inside the WSL MFA environment (e.g. ``subflow-align``) and stages
all corpus WAV/LAB files and Kaldi/SQLite temporaries in fast WSL native
``/tmp`` before exporting word tiers back to Windows as a single JSON file.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, cast

DEFAULT_HF_MODEL = "MontrealCorpusTools/english_mfa"
DEFAULT_DIALECT = "english_us_mfa"
DEFAULT_BEAM = 20
DEFAULT_RETRY_BEAM = 80


def _hf_model_cache_info(model_id: str) -> dict[str, Any]:
    clean_id = model_id.split("@", 1)[0]
    pinned = model_id.split("@", 1)[1] if "@" in model_id else ""
    hf_home = Path(os.environ.get("HF_HOME") or (Path.home() / ".cache" / "huggingface"))
    model_dir = hf_home / "hub" / ("models--" + clean_id.replace("/", "--"))
    snapshots_dir = model_dir / "snapshots"
    snapshots = sorted(p.name for p in snapshots_dir.iterdir() if p.is_dir()) if snapshots_dir.is_dir() else []
    selected = pinned if (pinned and pinned in snapshots) else (snapshots[-1] if snapshots else "")
    snapshot_path = (snapshots_dir / selected) if selected else None
    has_acoustic = bool(snapshot_path and (snapshot_path / "acoustic").is_dir())
    has_dict = bool(snapshot_path and (snapshot_path / "dictionary").is_dir())
    has_g2p = bool(snapshot_path and (snapshot_path / "g2p").is_dir())
    return {
        "model_id": clean_id,
        "revision": selected,
        "snapshots": snapshots,
        "has_acoustic": has_acoustic,
        "has_dictionary": has_dict,
        "has_g2p": has_g2p,
        "ready": bool(selected and has_acoustic and has_dict and has_g2p),
    }


def _environment_fingerprint() -> str:
    distributions = sorted(
        (cast(Any, item.metadata).get("Name", ""), item.version)
        for item in importlib.metadata.distributions()
    )
    payload = {"python": list(sys.version_info[:3]), "distributions": distributions}
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def run_probe(model_id: str, aligner_bin: str, *, fast: bool = False) -> dict[str, Any]:
    aligner_version: str | None = None
    praatio_version: str | None = None
    try:
        aligner_version = importlib.metadata.version("montreal-forced-aligner")
    except importlib.metadata.PackageNotFoundError:
        aligner_version = None
    try:
        praatio_version = importlib.metadata.version("praatio")
    except importlib.metadata.PackageNotFoundError:
        praatio_version = None

    cache = _hf_model_cache_info(model_id)
    bin_exists = bool(aligner_bin and Path(aligner_bin).is_file())
    ok = bool(aligner_version and praatio_version and bin_exists and cache["ready"])
    detail = None
    if not bin_exists:
        detail = f"MFA 可执行文件不存在: {aligner_bin}"
    elif not aligner_version:
        detail = "环境中未安装 montreal-forced-aligner"
    elif not praatio_version:
        detail = "环境中未安装 praatio"
    elif not cache["ready"]:
        detail = f"未在 HuggingFace 缓存中找到完整 {cache['model_id']} (acoustic/dictionary/g2p)"

    return {
        "schema_version": 1,
        "ok": ok,
        "mfa_version": aligner_version or "",
        "praatio_version": praatio_version or "",
        "mfa_bin": aligner_bin,
        "model": cache,
        "environment_sha256": "" if fast else (_environment_fingerprint() if ok else ""),
        "detail": detail,
    }


def _export_word_tier(path: Path) -> list[dict[str, Any]]:
    from praatio import textgrid

    grid = textgrid.openTextgrid(str(path), includeEmptyIntervals=False, reportingMode="error")
    words: list[dict[str, Any]] = []
    for name in grid.tierNames:
        if name != "words" and not name.endswith(" - words"):
            continue
        tier = grid.getTier(name)
        if not isinstance(tier, textgrid.IntervalTier):
            raise ValueError("MFA word tier must contain intervals")
        for entry in tier.entries:
            words.append({"word": entry.label, "start": float(entry.start), "end": float(entry.end)})
    return sorted(words, key=lambda item: (item["start"], item["end"]))


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)


def run_align(
    *,
    manifest_path: Path,
    output_path: Path,
    aligner_bin: str,
    model_id: str,
    dialect: str,
    num_jobs: int,
    use_g2p: bool,
    single_speaker: bool,
    beam: int = DEFAULT_BEAM,
    retry_beam: int = DEFAULT_RETRY_BEAM,
) -> int:
    probe = run_probe(model_id, aligner_bin)
    if not probe["ok"]:
        print(f"Error: {probe['detail']}", file=sys.stderr)
        return 2

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    entries = manifest.get("entries")
    if not isinstance(entries, list) or not entries:
        print("Error: MFA manifest has no entries", file=sys.stderr)
        return 2

    revision = probe["model"]["revision"]
    effective_model = f"{probe['model']['model_id']}@{revision}" if revision else model_id
    effective_jobs = max(1, min(int(num_jobs), len(entries), os.cpu_count() or 1))

    with tempfile.TemporaryDirectory(prefix="kaorouji-mfa-") as tmp_root:
        root = Path(tmp_root)
        corpus_dir = root / "corpus"
        aligned_dir = root / "aligned"
        mfa_temp = root / "mfa_temp"
        corpus_dir.mkdir(parents=True, exist_ok=True)
        aligned_dir.mkdir(parents=True, exist_ok=True)

        ids: list[str] = []
        for entry in entries:
            item_id = str(entry["id"])
            if not re.fullmatch(r"[0-9a-f]{64}", item_id):
                raise ValueError(f"invalid corpus window id: {item_id}")
            ids.append(item_id)
            src_audio = Path(entry["audio"])
            if not src_audio.is_file():
                raise FileNotFoundError(f"window audio not found: {src_audio}")
            shutil.copyfile(src_audio, corpus_dir / f"{item_id}.wav")
            lab_text = str(entry.get("lab_text") or entry.get("text") or "").strip()
            if not lab_text:
                raise ValueError(f"empty lab text for window {item_id}")
            (corpus_dir / f"{item_id}.lab").write_text(lab_text + "\n", encoding="utf-8", newline="\n")

        align_config_path = root / "align_config.yaml"
        safe_beam = max(10, int(beam))
        safe_retry_beam = max(safe_beam * 2, int(retry_beam))
        align_config_path.write_text(
            f"beam: {safe_beam}\nretry_beam: {safe_retry_beam}\n",
            encoding="utf-8",
            newline="\n",
        )

        cmd = [
            aligner_bin,
            "align_hf",
            str(corpus_dir),
            effective_model,
            str(aligned_dir),
            "--config_path", str(align_config_path),
            "--dialect", dialect,
            "--num_jobs", str(effective_jobs),
            "--temporary_directory", str(mfa_temp),
            "--clean",
            "--overwrite",
        ]
        if use_g2p:
            cmd.append("--use_g2p")
        if single_speaker:
            cmd.append("--single_speaker")

        env = dict(os.environ)
        aligner_bin_dir = str(Path(aligner_bin).resolve().parent)
        existing_path = env.get("PATH", "")
        env["PATH"] = f"{aligner_bin_dir}:{existing_path}" if existing_path else aligner_bin_dir
        env["HF_HUB_OFFLINE"] = "1"
        env["TRANSFORMERS_OFFLINE"] = "1"
        env["MFA_ROOT_DIR"] = str(root / "mfa_root")
        env["CUDA_VISIBLE_DEVICES"] = ""

        completed = subprocess.run(cmd, env=env, check=False)
        if completed.returncode != 0:
            print(f"Error: mfa align_hf exited with code {completed.returncode}", file=sys.stderr)
            return int(completed.returncode)

        grids: dict[str, list[Path]] = {}
        for tg_path in aligned_dir.rglob("*.TextGrid"):
            grids.setdefault(tg_path.stem, []).append(tg_path)

        items: list[dict[str, Any]] = []
        for item_id in ids:
            matches = grids.get(item_id, [])
            try:
                if len(matches) != 1:
                    raise ValueError("missing_or_ambiguous_textgrid")
                items.append({"id": item_id, "words": _export_word_tier(matches[0])})
            except Exception:
                items.append({"id": item_id, "words": [], "error": "mfa_window_export_failed"})

        result = {
            "schema_version": 1,
            "mfa_version": probe["mfa_version"],
            "praatio_version": probe["praatio_version"],
            "environment_sha256": probe["environment_sha256"],
            "model_revision": revision,
            "items": items,
        }
        _atomic_write_json(output_path, result)
    return 0


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="WSL MFA align_hf corpus runner")
    parser.add_argument("--probe", action="store_true")
    parser.add_argument("--fast", action="store_true")
    parser.add_argument("--manifest", default="")
    parser.add_argument("--output", default="")
    parser.add_argument("--mfa-bin", dest="aligner_bin", default="mfa")
    parser.add_argument("--model", default=DEFAULT_HF_MODEL)
    parser.add_argument("--dialect", default=DEFAULT_DIALECT)
    parser.add_argument("--num-jobs", type=int, default=4)
    parser.add_argument("--beam", type=int, default=DEFAULT_BEAM)
    parser.add_argument("--retry-beam", type=int, default=DEFAULT_RETRY_BEAM)
    parser.add_argument("--no-g2p", action="store_true")
    parser.add_argument("--no-single-speaker", action="store_true")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    if args.probe:
        payload = run_probe(args.model, args.aligner_bin, fast=bool(args.fast))
        if args.output:
            _atomic_write_json(Path(args.output), payload)
        else:
            print(json.dumps(payload, ensure_ascii=False), flush=True)
        return 0 if payload["ok"] else 1
    if not args.manifest or not args.output:
        print("Error: --manifest and --output are required", file=sys.stderr)
        return 2
    return run_align(
        manifest_path=Path(args.manifest),
        output_path=Path(args.output),
        aligner_bin=args.aligner_bin,
        model_id=args.model,
        dialect=args.dialect,
        num_jobs=args.num_jobs,
        use_g2p=not args.no_g2p,
        single_speaker=not args.no_single_speaker,
        beam=args.beam,
        retry_beam=args.retry_beam,
    )


if __name__ == "__main__":
    raise SystemExit(main())
