"""Contract tests verifying modular decomposition of `core/translate_srt.py`."""

from __future__ import annotations

import importlib
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
CORE_DIR = REPO_ROOT / "core"
if str(CORE_DIR) not in sys.path:
    sys.path.insert(0, str(CORE_DIR))

import translate_srt as facade
from subtitle_translation import (
    facade_compat,
    glossary_builder,
    llm_session,
    project_metadata,
    rag_store,
    review_proofread,
    scene_detection,
    source_alignment,
    subtitle_export,
    tavily_search,
)

EXTRACTED_SUBMODULES: tuple[str, ...] = (
    "subtitle_translation.facade_compat",
    "subtitle_translation.llm_session",
    "subtitle_translation.rag_store",
    "subtitle_translation.scene_detection",
    "subtitle_translation.project_metadata",
    "subtitle_translation.tavily_search",
    "subtitle_translation.glossary_builder",
    "subtitle_translation.source_alignment",
    "subtitle_translation.review_proofread",
    "subtitle_translation.subtitle_export",
)


class TranslateSrtModularizationTests(unittest.TestCase):
    def test_translate_srt_stays_thin_facade(self) -> None:
        line_count = len((CORE_DIR / "subtitle_translation" / "translate_cli.py").read_text(encoding="utf-8-sig").splitlines())
        self.assertLess(line_count, 850, f"core/subtitle_translation/translate_cli.py regrew to {line_count} lines")

    def test_extracted_submodules_import_standalone_without_loading_translate_srt(self) -> None:
        code = (
            "import importlib, sys\n"
            f"sys.path.insert(0, {str(CORE_DIR)!r})\n"
            f"modules = {list(EXTRACTED_SUBMODULES)!r}\n"
            "for name in modules:\n"
            "    importlib.import_module(name)\n"
            "assert 'translate_srt' not in sys.modules and 'subtitle_translation.translate_cli' not in sys.modules, 'circular import of translate facade detected'\n"
            "print('OK', len(modules))\n"
        )
        proc = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, f"stdout={proc.stdout}\nstderr={proc.stderr}")
        self.assertIn(f"OK {len(EXTRACTED_SUBMODULES)}", proc.stdout)

    def test_facade_reexports_exact_module_objects(self) -> None:
        pairs = [
            (llm_session, "LLMConfig"),
            (llm_session, "ChatSession"),
            (llm_session, "llm_json_once"),
            (llm_session, "load_providers"),
            (llm_session, "load_prompt"),
            (rag_store, "EmbeddingConfig"),
            (rag_store, "SingleInputEmbeddings"),
            (rag_store, "build_embedding_index"),
            (rag_store, "refresh_embedding_retriever"),
            (scene_detection, "get_frame_rate"),
            (scene_detection, "get_scene_changes"),
            (scene_detection, "detect_project_scenes"),
            (project_metadata, "GLOSSARY_FALLBACK_MARKER"),
            (project_metadata, "read_video_metadata_fields"),
            (project_metadata, "ensure_local_metadata_in_glossary"),
            (tavily_search, "tavily_search"),
            (tavily_search, "build_tavily_search_plan"),
            (glossary_builder, "GlossaryBuildOptions"),
            (glossary_builder, "build_glossary"),
            (glossary_builder, "build_glossary_with_tools"),
            (source_alignment, "text_tokens"),
            (source_alignment, "source_word_boundaries"),
            (source_alignment, "source_first_batch"),
            (review_proofread, "build_source_review"),
            (review_proofread, "prepare_mfa_review"),
            (review_proofread, "proofread_target_events"),
            (subtitle_export, "load_transcript"),
            (subtitle_export, "save_transcript"),
            (subtitle_export, "write_ass"),
            (subtitle_export, "export_subtitles"),
            (subtitle_export, "translate_description"),
        ]
        for mod, symbol in pairs:
            self.assertIs(getattr(facade, symbol), getattr(mod, symbol), f"{mod.__name__}.{symbol}")

    def test_resolve_compat_honors_both_facade_and_submodule_patches(self) -> None:
        # 1. Patch on `translate_srt` propagates into submodule helper
        with mock.patch.object(facade, "load_providers", return_value={"custom": {"default_model": "m-facade"}}):
            self.assertEqual(llm_session.resolve_provider_model("custom"), "m-facade")

        # 2. Patch directly on defining submodule takes precedence even when `translate_srt` is loaded
        with mock.patch.object(llm_session, "load_providers", return_value={"custom": {"default_model": "m-sub"}}):
            self.assertEqual(llm_session.resolve_provider_model("custom"), "m-sub")

        # 3. Unpatched resolves identically
        orig = object()
        self.assertIs(facade_compat.resolve_compat("nonexistent_symbol_xyz", orig, orig), orig)

    def test_every_extracted_submodule_is_importable_from_package(self) -> None:
        for name in EXTRACTED_SUBMODULES:
            mod = importlib.import_module(name)
            self.assertIsNotNone(mod)


if __name__ == "__main__":
    unittest.main()
