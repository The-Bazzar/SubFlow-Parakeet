"""Unit tests for the zero-leak open-source repository and release archive exporter."""

from __future__ import annotations

import hashlib
import importlib.util
import re
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXPORTER_PATH = ROOT / "scripts" / "export_oss_release.py"


def _load_exporter():
    spec = importlib.util.spec_from_file_location("export_oss_release", EXPORTER_PATH)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load exporter script: {EXPORTER_PATH}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class OssReleaseExporterTests(unittest.TestCase):
    def test_audit_directory_for_leaks_catches_forbidden_files_secrets_and_personal_paths(self) -> None:
        mod = _load_exporter()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "README.md").write_text("# Clean Project\n", encoding="utf-8")
            self.assertEqual(mod.audit_directory_for_leaks(root), [])

            # Forbidden file names
            (root / ".env").write_text("SAFE=1\n", encoding="utf-8")
            (root / "cookies.txt").write_text("# netscape\n", encoding="utf-8")
            # Synthetic secret token & local machine path markers
            fake_key = "sk-" + "proj-abcdef1234567890"
            fake_hf = "hf_" + "1234567890abcdef1234"
            fake_local_path = r"C:\Users\alice\Desktop\secret"
            (root / "leak.txt").write_text(
                f"key={fake_key}\nhf={fake_hf}\ndir={fake_local_path}\n",
                encoding="utf-8",
            )

            findings = mod.audit_directory_for_leaks(root)
            joined = "\n".join(findings)
            self.assertIn(".env", joined)
            self.assertIn("cookies.txt", joined)
            self.assertIn("leak.txt", joined)
            self.assertGreaterEqual(len(findings), 5)

    def test_export_clean_release_excludes_untracked_secrets_and_initializes_git(self) -> None:
        mod = _load_exporter()
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            src_repo = base / "src"
            src_repo.mkdir()
            (src_repo / "pyproject.toml").write_text('[project]\nname = "demo"\nversion = "3.0.0"\n', encoding="utf-8")
            (src_repo / "README.md").write_text("# Demo OSS\n", encoding="utf-8")
            (src_repo / ".gitignore").write_text(".env\ncookies.txt\nproviders.json\n", encoding="utf-8")

            subprocess.run(["git", "init", "-b", "master"], cwd=src_repo, check=True, capture_output=True)
            subprocess.run(["git", "config", "user.name", "Test"], cwd=src_repo, check=True, capture_output=True)
            subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=src_repo, check=True, capture_output=True)
            subprocess.run(["git", "add", "pyproject.toml", "README.md", ".gitignore"], cwd=src_repo, check=True, capture_output=True)
            subprocess.run(["git", "commit", "-m", "initial"], cwd=src_repo, check=True, capture_output=True)

            # Create ignored/untracked secrets in source repo — MUST NEVER enter export
            (src_repo / ".env").write_text("OPENAI_API_KEY=" + "sk-" + "live99999999999999\n", encoding="utf-8")
            (src_repo / "cookies.txt").write_text("SECRET_COOKIE\n", encoding="utf-8")
            (src_repo / "providers.json").write_text('{"openai":{"api_key":"' + 'sk-' + 'secret1234567890"}}', encoding="utf-8")

            out_dir = base / "out"
            result = mod.export_clean_release(
                src_repo,
                out_dir,
                include_windows_launcher=False,
                init_git=True,
            )

            repo_stage = Path(result["repo_dir"])
            source_zip = Path(result["source_zip"])
            sums_file = Path(result["sha256sums"])

            self.assertTrue(repo_stage.is_dir())
            self.assertTrue((repo_stage / "README.md").is_file())
            self.assertFalse((repo_stage / ".env").exists())
            self.assertFalse((repo_stage / "cookies.txt").exists())
            self.assertFalse((repo_stage / "providers.json").exists())
            self.assertTrue((repo_stage / ".git").is_dir())

            # Verify initialized clean 1-commit main branch
            branch = subprocess.run(
                ["git", "rev-parse", "--abbrev-ref", "HEAD"],
                cwd=repo_stage,
                check=True,
                capture_output=True,
                text=True,
            ).stdout.strip()
            count = subprocess.run(
                ["git", "rev-list", "--count", "HEAD"],
                cwd=repo_stage,
                check=True,
                capture_output=True,
                text=True,
            ).stdout.strip()
            self.assertEqual(branch, "main")
            self.assertEqual(count, "1")

            # Verify source archive & SHA256SUMS
            self.assertTrue(source_zip.is_file())
            self.assertTrue(sums_file.is_file())
            self.assertIn(source_zip.name, sums_file.read_text(encoding="utf-8"))
            with zipfile.ZipFile(source_zip, "r") as zf:
                names = set(zf.namelist())
                self.assertIn("README.md", names)
                self.assertFalse(any(n.endswith(".env") or "cookies.txt" in n for n in names))

    def test_export_prunes_ai_dev_files_from_repo_and_dev_files_from_windows_user_zip(self) -> None:
        mod = _load_exporter()
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            src_repo = base / "src"
            (src_repo / ".agents" / "skills").mkdir(parents=True)
            (src_repo / "docs" / "superpowers" / "specs").mkdir(parents=True)
            (src_repo / "docs" / "archive").mkdir(parents=True)
            (src_repo / ".github" / "workflows").mkdir(parents=True)
            (src_repo / "tests").mkdir(parents=True)
            (src_repo / "scripts").mkdir(parents=True)
            (src_repo / "dist").mkdir(parents=True)

            (src_repo / "pyproject.toml").write_text('[project]\nname = "demo"\nversion = "3.0.0"\n', encoding="utf-8")
            (src_repo / "README.md").write_text("# Clean Demo\n", encoding="utf-8")
            (src_repo / "CONTRIBUTING.md").write_text("# Contribute\n", encoding="utf-8")
            (src_repo / "AGENTS.md").write_text("# Internal Agent Rules\n", encoding="utf-8")
            (src_repo / "DISCIPLINE.md").write_text("# Internal Discipline\n", encoding="utf-8")
            (src_repo / "MIGRATION.md").write_text("# Old Migration\n", encoding="utf-8")
            (src_repo / "PARAKEET-README.md").write_text("# Dev Notes\n", encoding="utf-8")
            (src_repo / ".agents" / "skills" / "demo.md").write_text("skill\n", encoding="utf-8")
            (src_repo / "docs" / "cli-and-env.md").write_text("# User CLI\n", encoding="utf-8")
            (src_repo / "docs" / "superpowers" / "specs" / "spec.md").write_text("spec\n", encoding="utf-8")
            (src_repo / "docs" / "archive" / "old.md").write_text("old\n", encoding="utf-8")
            (src_repo / ".github" / "workflows" / "tests.yml").write_text("name: CI\n", encoding="utf-8")
            (src_repo / "tests" / "test_sample.py").write_text("pass\n", encoding="utf-8")
            (src_repo / "scripts" / "setup.ps1").write_text("Write-Host ok\n", encoding="utf-8")
            (src_repo / "scripts" / "setup.sh").write_text("#!/bin/sh\n", encoding="utf-8")
            (src_repo / "scripts" / "export_oss_release.py").write_text("# exporter\n", encoding="utf-8")

            subprocess.run(["git", "init", "-b", "master"], cwd=src_repo, check=True, capture_output=True)
            subprocess.run(["git", "config", "user.name", "Test"], cwd=src_repo, check=True, capture_output=True)
            subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=src_repo, check=True, capture_output=True)
            subprocess.run(["git", "add", "."], cwd=src_repo, check=True, capture_output=True)
            subprocess.run(["git", "commit", "-m", "initial"], cwd=src_repo, check=True, capture_output=True)

            # Pretend compiled native Windows executable exists in dist/
            (src_repo / "dist" / "SubFlowParakeet.exe").write_bytes(b"MZ")

            result = mod.export_clean_release(src_repo, base / "out", include_windows_launcher=True, init_git=False)
            repo_stage = Path(result["repo_dir"])

            # Public repo keeps real user docs, CI & tests, but removes AI handoff & legacy dev files
            self.assertTrue((repo_stage / "docs" / "cli-and-env.md").is_file())
            self.assertTrue((repo_stage / ".github" / "workflows" / "tests.yml").is_file())
            self.assertTrue((repo_stage / "tests" / "test_sample.py").is_file())
            for pruned in (".agents", "AGENTS.md", "DISCIPLINE.md", "MIGRATION.md", "PARAKEET-README.md", "docs/superpowers", "docs/archive"):
                self.assertFalse((repo_stage / pruned).exists(), f"Should be pruned from public repo: {pruned}")

            # End-user Windows ZIP places SubFlowParakeet.exe at root and omits dev/CI files
            with zipfile.ZipFile(result["windows_zip"], "r") as zf:
                win_names = set(zf.namelist())
                self.assertIn("README.md", win_names)
                self.assertIn("SubFlowParakeet.exe", win_names)
                self.assertNotIn("SubFlowParakeet-v4.exe", win_names)
                self.assertIn("scripts/setup.ps1", win_names)
                self.assertIn("docs/cli-and-env.md", win_names)
                self.assertFalse(any(n.startswith(".github/") or n.startswith("tests/") for n in win_names))
                self.assertNotIn("CONTRIBUTING.md", win_names)
                self.assertNotIn("scripts/setup.sh", win_names)
                self.assertNotIn("scripts/export_oss_release.py", win_names)

    def _init_minimal_repo(self, src_repo: Path, *, with_exe: bool) -> None:
        src_repo.mkdir(parents=True, exist_ok=True)
        (src_repo / "pyproject.toml").write_text('[project]\nname = "demo"\nversion = "6.0.0"\n', encoding="utf-8")
        (src_repo / "README.md").write_text("# Demo OSS\n", encoding="utf-8")
        subprocess.run(["git", "init", "-b", "master"], cwd=src_repo, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.name", "Test"], cwd=src_repo, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=src_repo, check=True, capture_output=True)
        subprocess.run(["git", "add", "pyproject.toml", "README.md"], cwd=src_repo, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-m", "initial"], cwd=src_repo, check=True, capture_output=True)
        if with_exe:
            (src_repo / "dist").mkdir(parents=True, exist_ok=True)
            (src_repo / "dist" / "SubFlowParakeet.exe").write_bytes(b"MZ-test")

    def _parse_sha256sums(self, sums_path: Path) -> dict[str, str]:
        entries: dict[str, str] = {}
        for line in sums_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            digest, filename = line.split("  ", 1)
            entries[filename] = digest
        return entries

    def test_export_with_prebuilt_exe_creates_source_and_windows_zips_and_matching_checksums(self) -> None:
        mod = _load_exporter()
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            src_repo = base / "src"
            out_dir = base / "out"
            self._init_minimal_repo(src_repo, with_exe=True)

            result = mod.export_clean_release(src_repo, out_dir, include_windows_launcher=True, init_git=False)
            source_zip = Path(result["source_zip"])
            windows_zip = Path(result["windows_zip"])
            sums_file = Path(result["sha256sums"])

            self.assertEqual(source_zip.name, "SubFlow-Parakeet-v6.0.0-source.zip")
            self.assertEqual(windows_zip.name, "SubFlow-Parakeet-v6.0.0-windows.zip")
            self.assertTrue(source_zip.is_file())
            self.assertTrue(windows_zip.is_file())

            sums = self._parse_sha256sums(sums_file)
            self.assertEqual(set(sums.keys()), {source_zip.name, windows_zip.name})
            self.assertEqual(sums[source_zip.name], hashlib.sha256(source_zip.read_bytes()).hexdigest())
            self.assertEqual(sums[windows_zip.name], hashlib.sha256(windows_zip.read_bytes()).hexdigest())

    def test_export_without_prebuilt_exe_creates_only_source_zip_and_matching_checksums(self) -> None:
        mod = _load_exporter()
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            src_repo = base / "src"
            out_dir = base / "out"
            self._init_minimal_repo(src_repo, with_exe=False)

            result = mod.export_clean_release(src_repo, out_dir, include_windows_launcher=True, init_git=False)
            source_zip = Path(result["source_zip"])
            sums_file = Path(result["sha256sums"])

            self.assertEqual(source_zip.name, "SubFlow-Parakeet-v6.0.0-source.zip")
            self.assertTrue(source_zip.is_file())
            self.assertEqual(result["windows_zip"], "")
            self.assertEqual(list(out_dir.glob("*windows.zip")), [])

            sums = self._parse_sha256sums(sums_file)
            self.assertEqual(set(sums.keys()), {source_zip.name})
            self.assertEqual(sums[source_zip.name], hashlib.sha256(source_zip.read_bytes()).hexdigest())

    def test_release_docs_and_cli_env_doc_match_actual_ci_artifacts_and_defaults(self) -> None:
        stale_zip_re = re.compile(r"SubFlow-Parakeet-v[^\s`'\"]*windows\.zip", re.IGNORECASE)
        required_artifacts = (
            "SubFlow-Parakeet-*-x64-setup.exe",
            "SubFlowParakeet.exe",
            "SubFlow-Parakeet-v*-source.zip",
            "SHA256SUMS.txt",
        )
        for rel in ("README.md", "README_EN.md", ".github/workflows/release.yml", "llms.txt"):
            text = (ROOT / rel).read_text(encoding="utf-8")
            self.assertIsNone(stale_zip_re.search(text), f"{rel} must not reference non-existent windows.zip bundle")
            for artifact in required_artifacts:
                self.assertIn(artifact, text, f"{rel} should document {artifact}")
            # P1-D: standalone SubFlowParakeet.exe must not promise unconditional zero-Python auto-bootstrap
            for bad_promise in (
                "首次启动同样自动配置",
                "first launch likewise provisions",
                "same auto-bootstrap",
            ):
                self.assertNotIn(bad_promise, text, f"{rel} must not overpromise standalone EXE auto-bootstrap")
            self.assertIn("resources/runtime/", text, f"{rel} should state NSIS vs standalone EXE runtime prerequisite")

        cli_env = (ROOT / "docs" / "cli-and-env.md").read_text(encoding="utf-8")
        mfa_line = next(line for line in cli_env.splitlines() if line.startswith("| MFA_ENABLED |"))
        self.assertIn("模板 auto", mfa_line)
        self.assertNotIn("模板 1", mfa_line)
        qa_line = next(line for line in cli_env.splitlines() if line.startswith("| TRANSLATE_QA_REPAIR |"))
        self.assertIn("直连 API", qa_line)
        harness_line = next(line for line in cli_env.splitlines() if line.startswith("| HARNESS_PROVIDER |"))
        for provider in ("antigravity", "codex", "deepseek"):
            self.assertIn(provider, harness_line)
        gui_line = next(line for line in cli_env.splitlines() if line.startswith("| gui |"))
        self.assertNotIn("v4", gui_line)
        self.assertIn("keychain:<KEY>", cli_env)
        self.assertIn("ass_baseline.json", cli_env)
        proofread_line = next(line for line in cli_env.splitlines() if line.startswith("| proofread |"))
        self.assertIn("--reexport-only", proofread_line)
        self.assertIn("--export-only", cli_env)
        self.assertIn("零 LLM 请求", cli_env)

        skill = (ROOT / "skills" / "subflow-parakeet" / "SKILL.md").read_text(encoding="utf-8")
        skill_mfa = next(line for line in skill.splitlines() if line.startswith("| `MFA_ENABLED` |"))
        self.assertIn("auto", skill_mfa)

    def test_p2c_public_export_tree_has_zero_broken_relative_markdown_links(self) -> None:
        import subprocess

        mod = _load_exporter()
        tracked = subprocess.check_output(
            ["git", "ls-files"],
            cwd=str(ROOT),
            text=True,
        ).splitlines()
        pruned_prefixes = [p.rstrip("/") for p in mod.PRUNE_FROM_PUBLIC_EXPORT]

        def is_pruned(rel: str) -> bool:
            norm = rel.replace("\\", "/")
            return any(norm == pref or norm.startswith(pref + "/") for pref in pruned_prefixes)

        public_files = {f.replace("\\", "/") for f in tracked if not is_pruned(f)}
        link_re = re.compile(r"\[[^\]]+\]\(([^)#]+)(?:#[^)]*)?\)")
        broken: list[str] = []
        for rel in sorted(public_files):
            if not rel.endswith(".md"):
                continue
            md_path = ROOT / rel
            text = md_path.read_text(encoding="utf-8", errors="replace")
            for match in link_re.finditer(text):
                target = match.group(1).strip()
                if not target or "://" in target or target.startswith("mailto:"):
                    continue
                resolved = (md_path.parent / target).resolve()
                try:
                    rel_target = resolved.relative_to(ROOT.resolve()).as_posix()
                except ValueError:
                    rel_target = ""
                exists_in_public = rel_target in public_files or (
                    bool(rel_target) and any(k.startswith(rel_target + "/") for k in public_files)
                )
                if not exists_in_public:
                    line_no = text[: match.start()].count("\n") + 1
                    broken.append(f"{rel}:{line_no} -> {target}")
        self.assertEqual(broken, [], f"Broken relative links in public export tree: {broken}")


if __name__ == "__main__":
    unittest.main()
