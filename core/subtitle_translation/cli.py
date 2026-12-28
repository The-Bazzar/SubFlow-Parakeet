"""Modern Typer + Rich console entrypoint for SubFlow Parakeet."""

from __future__ import annotations

import argparse
import contextlib
import importlib.resources
import os
import shutil
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Annotated

import typer

from . import __version__, merge_ass, pipeline, stages
from . import translate_cli as translate_srt
from .batch import runtime as batch_runtime

COMMANDS = (
    "help",
    "pipeline",
    "batch",
    "translate",
    "proofread",
    "merge-ass",
    "download",
    "prepare-video",
    "transcribe",
    "whisper",
    "burn",
    "init",
    "setup-mfa",
    "setup-asr",
    "doctor",
    "gui",
)

_FORWARD_CONTEXT = {
    "allow_extra_args": True,
    "ignore_unknown_options": True,
    "help_option_names": [],
}

app = typer.Typer(
    name="subtitle-translation",
    help="SubFlow Parakeet — AI-assisted bilingual subtitle workstation.",
    rich_markup_mode="rich",
    add_completion=False,
    context_settings={"help_option_names": ["-h", "--help"]},
)


def _forwarding_command(subparsers, name: str, help_text: str) -> None:
    command = subparsers.add_parser(name, help=help_text)
    command.add_argument("args", nargs=argparse.REMAINDER)


def build_parser() -> argparse.ArgumentParser:
    """Return an argparse compatibility view exposing all public subcommand names."""
    parser = argparse.ArgumentParser(
        prog="subtitle-translation",
        description="SubFlow Parakeet — AI-assisted bilingual subtitle workstation",
    )
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("--project-dir", default=None, help="Project configuration directory")
    subparsers = parser.add_subparsers(dest="command", required=False)
    subparsers.add_parser("help", help="Print detailed help for every public subcommand")
    _forwarding_command(subparsers, "pipeline", "Run the complete subtitle pipeline")
    _forwarding_command(subparsers, "batch", "Process multiple YouTube URLs with stage scheduling")
    _forwarding_command(subparsers, "translate", "Translate a WhisperX JSON transcript")
    _forwarding_command(subparsers, "proofread", "Proofread target text in an already timed translation JSON")
    _forwarding_command(subparsers, "merge-ass", "Merge source and target ASS files")
    _forwarding_command(subparsers, "download", "Download a video and its metadata")
    _forwarding_command(subparsers, "prepare-video", "Create the timestamp-stabilized edit video")
    _forwarding_command(subparsers, "transcribe", "Run configured ASR engine (Parakeet/Qwen3-ASR/WhisperX) and create a JSON")
    _forwarding_command(subparsers, "whisper", "Alias for transcribe (Parakeet/Qwen3-ASR/WhisperX)")
    _forwarding_command(subparsers, "burn", "Burn an ASS subtitle into a video with ffmpeg")
    _forwarding_command(subparsers, "setup-mfa", "Install the managed English MFA tool environment")
    _forwarding_command(subparsers, "setup-asr", "Install an isolated ASR runtime for Parakeet (onnx-asr) or Qwen3-ASR")
    _forwarding_command(subparsers, "doctor", "Inspect hardware, GPU acceleration, tools, and ASR/MFA readiness")
    _forwarding_command(subparsers, "gui", "Launch the native desktop workbench")
    init_parser = subparsers.add_parser("init", help="Create missing project configuration files")
    init_parser.add_argument("--directory", default=".", help="Project configuration directory")
    return parser


def _normalize_result(result) -> int:
    return int(result or 0)


def _run_init(directory: str) -> int:
    root = Path(directory).expanduser().resolve()
    try:
        root.mkdir(parents=True, exist_ok=True)
        examples = {
            ".env.example": ".env",
            "providers.example.json": "providers.json",
            "tavily_domains.example.json": "tavily_domains.json",
            "glossary_prompt.example.md": "glossary_prompt.md",
            "translate_prompt.example.md": "translate_prompt.md",
            "proofread_prompt.example.md": "proofread_prompt.md",
            "split_prompt.example.md": "split_prompt.md",
            "template.ass.example": "template.ass",
        }
        for name, target_name in examples.items():
            source = importlib.resources.files("subtitle_translation").joinpath("examples").joinpath(name)
            target = root / target_name
            if not target.exists():
                with source.open("rb") as source_file, target.open("wb") as target_file:
                    shutil.copyfileobj(source_file, target_file)
                print(f"created {target_name}")
        return 0
    except OSError as error:
        print(f"Error: failed to initialize project: {error}", file=sys.stderr)
        return 1


@app.callback(invoke_without_command=True)
def _root_callback(
    ctx: typer.Context,
    version: Annotated[
        bool,
        typer.Option("--version", is_eager=True, help="Show SubFlow Parakeet version and exit."),
    ] = False,
    project_dir: Annotated[
        str | None,
        typer.Option("--project-dir", help="Project configuration directory."),
    ] = None,
) -> None:
    if version:
        typer.echo(__version__)
        raise typer.Exit(code=0)
    if project_dir:
        os.environ["SUBTITLE_TRANSLATION_PROJECT_DIR"] = str(Path(project_dir).expanduser().resolve())
    if ctx.invoked_subcommand is None:
        typer.echo(ctx.get_help())
        raise typer.Exit(code=2)


@app.command("pipeline", rich_help_panel="Core Workflows", context_settings=_FORWARD_CONTEXT)
def _cmd_pipeline(ctx: typer.Context) -> None:
    """Run the complete end-to-end subtitle pipeline for one URL or local media."""
    raise typer.Exit(code=_normalize_result(pipeline.main(list(ctx.args))))


@app.command("batch", rich_help_panel="Core Workflows", context_settings=_FORWARD_CONTEXT)
def _cmd_batch(ctx: typer.Context) -> None:
    """Process multiple YouTube URLs concurrently with GPU/NVENC wave scheduling."""
    raise typer.Exit(code=_normalize_result(batch_runtime.main(list(ctx.args))))


@app.command("translate", rich_help_panel="Core Workflows", context_settings=_FORWARD_CONTEXT)
def _cmd_translate(ctx: typer.Context) -> None:
    """Translate an ASR JSON transcript (glossary, translate, split, optional MFA & proofread)."""
    raise typer.Exit(code=_normalize_result(translate_srt.main(list(ctx.args), rerun_translation=True)))


@app.command("proofread", rich_help_panel="Core Workflows", context_settings=_FORWARD_CONTEXT)
def _cmd_proofread(ctx: typer.Context) -> None:
    """Proofread target-language text in an already timed translation JSON."""
    from . import proofread

    raise typer.Exit(code=_normalize_result(proofread.main(list(ctx.args))))


@app.command("merge-ass", rich_help_panel="Core Workflows", context_settings=_FORWARD_CONTEXT)
def _cmd_merge_ass(ctx: typer.Context) -> None:
    """Merge source and target ASS files into one bilingual ASS file."""
    raise typer.Exit(code=_normalize_result(merge_ass.main(list(ctx.args))))


@app.command("download", rich_help_panel="Local Media Stages", context_settings=_FORWARD_CONTEXT)
def _cmd_download(ctx: typer.Context) -> None:
    """Download a video, thumbnail, description, and metadata via yt-dlp."""
    raise typer.Exit(code=_normalize_result(stages.main_download(list(ctx.args))))


@app.command("prepare-video", rich_help_panel="Local Media Stages", context_settings=_FORWARD_CONTEXT)
def _cmd_prepare_video(ctx: typer.Context) -> None:
    """Create a timestamp-stabilized edit video proxy (NVENC / CPU fallback)."""
    raise typer.Exit(code=_normalize_result(stages.main_prepare_video(list(ctx.args))))


@app.command("transcribe", rich_help_panel="Local Media Stages", context_settings=_FORWARD_CONTEXT)
def _cmd_transcribe(ctx: typer.Context) -> None:
    """Run configured ASR engine (Parakeet / Qwen3-ASR / WhisperX) and write transcript JSON."""
    raise typer.Exit(code=_normalize_result(stages.main_whisper(list(ctx.args), command_name="transcribe")))


@app.command("whisper", rich_help_panel="Local Media Stages", context_settings=_FORWARD_CONTEXT)
def _cmd_whisper(ctx: typer.Context) -> None:
    """Alias for transcribe (Parakeet / Qwen3-ASR / WhisperX)."""
    raise typer.Exit(code=_normalize_result(stages.main_whisper(list(ctx.args), command_name="whisper")))


@app.command("burn", rich_help_panel="Local Media Stages", context_settings=_FORWARD_CONTEXT)
def _cmd_burn(ctx: typer.Context) -> None:
    """Hard-burn an ASS subtitle into a video using FFmpeg or mpv."""
    raise typer.Exit(code=_normalize_result(stages.main_burn(list(ctx.args))))


@app.command("init", rich_help_panel="Environment & Desktop", context_settings=_FORWARD_CONTEXT)
def _cmd_init(ctx: typer.Context) -> None:
    """Create missing project configuration files (.env, providers.json, prompts, template.ass)."""
    init_parser = argparse.ArgumentParser(
        prog="subtitle-translation init",
        description="Create missing project configuration files",
    )
    init_parser.add_argument("--directory", default=".", help="Project configuration directory")
    parsed = init_parser.parse_args(list(ctx.args))
    raise typer.Exit(code=_run_init(parsed.directory))


@app.command("doctor", rich_help_panel="Environment & Desktop", context_settings=_FORWARD_CONTEXT)
def _cmd_doctor(ctx: typer.Context) -> None:
    """Inspect hardware, GPU acceleration, external tools, and ASR/MFA readiness."""
    from . import hardware

    raise typer.Exit(code=_normalize_result(hardware.main_doctor(list(ctx.args))))


@app.command("setup-asr", rich_help_panel="Environment & Desktop", context_settings=_FORWARD_CONTEXT)
def _cmd_setup_asr(ctx: typer.Context) -> None:
    """Install an isolated ASR runtime for Parakeet (onnx-asr) or Qwen3-ASR."""
    from .asr import runtime as asr_runtime

    raise typer.Exit(code=_normalize_result(asr_runtime.main(list(ctx.args))))


@app.command("setup-mfa", rich_help_panel="Environment & Desktop", context_settings=_FORWARD_CONTEXT)
def _cmd_setup_mfa(ctx: typer.Context) -> None:
    """Install the managed English MFA tool environment."""
    from . import mfa_setup

    raise typer.Exit(code=_normalize_result(mfa_setup.main(list(ctx.args))))


@app.command("gui", rich_help_panel="Environment & Desktop", context_settings=_FORWARD_CONTEXT)
def _cmd_gui(ctx: typer.Context) -> None:
    """Launch the local desktop workbench backend server."""
    from . import gui

    raise typer.Exit(code=_normalize_result(gui.main(list(ctx.args))))


@app.command("help", rich_help_panel="Environment & Desktop", context_settings=_FORWARD_CONTEXT)
def _cmd_help(ctx: typer.Context) -> None:
    """Print detailed help for every public subcommand."""
    if ctx.args:
        typer.echo("Error: help does not accept additional arguments", err=True)
        raise typer.Exit(code=2)
    if ctx.parent is not None:
        typer.echo(ctx.parent.get_help())
    for name in COMMANDS:
        if name == "help":
            continue
        print(f"\n{'=' * 20} subtitle-translation {name} {'=' * 20}")
        try:
            code = main([name, "--help"])
        except SystemExit as error:
            if error.code not in (None, 0):
                raise typer.Exit(code=int(error.code) if isinstance(error.code, int) else 1) from error
        else:
            if code not in (0, None):
                raise typer.Exit(code=code)
    raise typer.Exit(code=0)


@app.command("_harness-tool", hidden=True, context_settings=_FORWARD_CONTEXT)
def _cmd_harness_tool(ctx: typer.Context) -> None:
    """Internal deterministic verification bridge for AI Harness sandboxes."""
    from .harness import arbiter

    raise typer.Exit(code=_normalize_result(arbiter.main(list(ctx.args))))


def _cli_exception_types() -> tuple[tuple[type[BaseException], ...], tuple[type[BaseException], ...]]:
    exit_types: list[type[BaseException]] = [typer.Exit]
    usage_types: list[type[BaseException]] = []
    typer_exc = getattr(typer, "exceptions", None)
    if typer_exc is not None and hasattr(typer_exc, "TyperException"):
        usage_types.append(typer_exc.TyperException)
    with contextlib.suppress(ImportError):
        import click as _click

        exit_types.append(_click.exceptions.Exit)
        usage_types.append(_click.ClickException)
    return tuple(exit_types), tuple(usage_types)


def main(argv: Sequence[str] | None = None) -> int:
    raw_args = list(sys.argv[1:] if argv is None else argv)
    click_cmd = typer.main.get_command(app)
    exit_types, usage_types = _cli_exception_types()
    try:
        with click_cmd.make_context("subtitle-translation", raw_args) as ctx:
            result = click_cmd.invoke(ctx)
        return _normalize_result(result)
    except exit_types as exc:
        return int(getattr(exc, "exit_code", 0))
    except usage_types as exc:
        show = getattr(exc, "show", None)
        if callable(show):
            show()
        return int(getattr(exc, "exit_code", 2))


if __name__ == "__main__":
    raise SystemExit(main())
