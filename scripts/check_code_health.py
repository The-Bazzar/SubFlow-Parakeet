"""AST structural code-health ratchet across core/ and tests/ (zero third-party dependencies)."""

from __future__ import annotations

import argparse
import ast
import json
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

METRICS: tuple[str, ...] = (
    "core_broad_except",
    "core_silent_except_pass",
    "tests_private_attr_calls",
    "tests_mock_private_patch",
)

GUIDANCE: dict[str, str] = {
    "core_broad_except": "捕获具名异常类型（如 OSError/ValueError/KeyError）；仅最外层守护边界允许宽泛 Exception。",
    "core_silent_except_pass": "严禁新增静默吞错（except: pass / continue / ...）；至少记录明确日志或显式返回错误状态。",
    "tests_private_attr_calls": "测试应面向公开接口与契约不变量，不要新增跨对象直接调用 ._private()。",
    "tests_mock_private_patch": "优先通过公开参数、临时目录或端口注入验证行为，不要新增 patch/setattr 内部私有属性。",
}


def _collect_python_files(root: Path) -> list[str]:
    if (root / ".git").exists():
        res = subprocess.run(
            ["git", "-C", str(root), "ls-files", "--cached", "--others", "--exclude-standard", "-z", "--", "core", "tests"],
            capture_output=True,
        )
        if res.returncode == 0:
            files = [
                rel
                for rel in res.stdout.decode("utf-8", errors="replace").split("\0")
                if rel.endswith(".py") and (root / rel).is_file()
            ]
            return sorted(set(files))
    files = []
    for base in ("core", "tests"):
        base_dir = root / base
        if not base_dir.is_dir():
            continue
        for path in base_dir.rglob("*.py"):
            if "__pycache__" in path.parts:
                continue
            files.append(path.relative_to(root).as_posix())
    return sorted(set(files))


def _contains_broad_name(node: ast.AST | None) -> bool:
    if node is None:
        return True
    if isinstance(node, ast.Name):
        return node.id in {"Exception", "BaseException"}
    if isinstance(node, ast.Tuple):
        return any(_contains_broad_name(elt) for elt in node.elts)
    return False


def _is_silent_stmt(stmt: ast.stmt) -> bool:
    if isinstance(stmt, (ast.Pass, ast.Continue)):
        return True
    return isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant) and stmt.value.value is Ellipsis


def _const_str(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _is_private_name(name: str) -> bool:
    return name.startswith("_") and not name.startswith("__")


class _HealthVisitor(ast.NodeVisitor):
    def __init__(self, rel_path: str) -> None:
        self.in_core = rel_path.startswith("core/")
        self.in_tests = rel_path.startswith("tests/")
        self.counts: Counter[str] = Counter()

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
        if self.in_core and _contains_broad_name(node.type):
            self.counts["core_broad_except"] += 1
            if len(node.body) == 1 and _is_silent_stmt(node.body[0]):
                self.counts["core_silent_except_pass"] += 1
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        if self.in_tests:
            self._inspect_test_call(node)
        self.generic_visit(node)

    def _inspect_test_call(self, node: ast.Call) -> None:
        func = node.func
        if isinstance(func, ast.Attribute):
            # Detect monkeypatch.setattr(..., "_private", ...) or mock.patch.object(..., "_private")
            if func.attr == "setattr" and isinstance(func.value, ast.Name) and func.value.id == "monkeypatch":
                if len(node.args) >= 2:
                    attr_name = _const_str(node.args[1])
                    if attr_name and _is_private_name(attr_name):
                        self.counts["tests_mock_private_patch"] += 1
                return
            if func.attr == "object" and isinstance(func.value, ast.Attribute) and func.value.attr == "patch":
                if len(node.args) >= 2:
                    attr_name = _const_str(node.args[1])
                    if attr_name and _is_private_name(attr_name):
                        self.counts["tests_mock_private_patch"] += 1
                return
            if func.attr == "object" and isinstance(func.value, ast.Name) and func.value.id == "patch":
                if len(node.args) >= 2:
                    attr_name = _const_str(node.args[1])
                    if attr_name and _is_private_name(attr_name):
                        self.counts["tests_mock_private_patch"] += 1
                return
            if _is_private_name(func.attr):
                if not (isinstance(func.value, ast.Name) and func.value.id in {"self", "cls"}):
                    self.counts["tests_private_attr_calls"] += 1


def scan_repository(root: Path) -> tuple[dict[str, int], dict[str, list[tuple[str, int]]], int]:
    """Scan core/ and tests/ Python files and return (totals, per_file_counts, file_count)."""
    files = _collect_python_files(root)
    if not files:
        raise RuntimeError(f"No Python files found under core/ or tests/ in {root}")
    totals = {m: 0 for m in METRICS}
    per_file: dict[str, list[tuple[str, int]]] = defaultdict(list)
    for rel in files:
        source = (root / rel).read_text(encoding="utf-8-sig")
        visitor = _HealthVisitor(rel)
        visitor.visit(ast.parse(source, filename=rel))
        for metric, count in visitor.counts.items():
            totals[metric] += count
            per_file[metric].append((rel, count))
    for metric in per_file:
        per_file[metric].sort(key=lambda item: (-item[1], item[0]))
    return totals, dict(per_file), len(files)


def load_baseline(path: Path) -> dict[str, int]:
    if not path.is_file():
        raise RuntimeError(f"Baseline file not found: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    metrics = data.get("metrics") if isinstance(data, dict) else None
    if not isinstance(metrics, dict):
        raise RuntimeError(f"Invalid baseline JSON in {path}: missing 'metrics' object")
    parsed: dict[str, int] = {}
    for metric in METRICS:
        val = metrics.get(metric)
        if not isinstance(val, int) or isinstance(val, bool) or val < 0:
            raise RuntimeError(f"Invalid baseline value for '{metric}' in {path}")
        parsed[metric] = val
    return parsed


def save_baseline(path: Path, totals: dict[str, int]) -> None:
    payload = {"version": 1, "metrics": {m: totals[m] for m in METRICS}}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1], help="Repository root")
    parser.add_argument("--baseline", type=Path, help="Baseline JSON path (default: scripts/code-health-baseline.json)")
    parser.add_argument("--report", type=Path, help="Optional JSON report output path")
    parser.add_argument("--update-baseline", action="store_true", help="Write current counts as the new baseline")
    args = parser.parse_args(argv)
    try:
        root = args.root.resolve()
        baseline_path = args.baseline or (root / "scripts" / "code-health-baseline.json")
        totals, per_file, file_count = scan_repository(root)
        if args.update_baseline:
            save_baseline(baseline_path, totals)
            print(f"Updated code health baseline at {baseline_path} ({file_count} Python files):")
            for m in METRICS:
                print(f"  {m:28s}: {totals[m]:5d}")
            return 0

        baseline = load_baseline(baseline_path)
        regressions = [m for m in METRICS if totals[m] > baseline[m]]
        if args.report:
            args.report.parent.mkdir(parents=True, exist_ok=True)
            args.report.write_text(
                json.dumps({"files": file_count, "baseline": baseline, "current": totals, "regressions": regressions}, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )

        print(f"Code health ratchet ({file_count} Python files):")
        for m in METRICS:
            delta = totals[m] - baseline[m]
            sign = f"+{delta}" if delta > 0 else str(delta)
            print(f"  {m:28s}: {totals[m]:5d} (baseline {baseline[m]:5d}, delta {sign})")

        if regressions:
            print("Code health ratchet FAILED (metrics must not exceed baseline):", file=sys.stderr)
            for m in regressions:
                delta = totals[m] - baseline[m]
                print(f"  - {m}: {baseline[m]} -> {totals[m]} (+{delta})", file=sys.stderr)
                print(f"    修复指引: {GUIDANCE[m]}", file=sys.stderr)
                for rel, count in per_file.get(m, ())[:10]:
                    print(f"    * {rel}: {count}", file=sys.stderr)
            return 1
        return 0
    except (OSError, RuntimeError, ValueError, SyntaxError, UnicodeDecodeError) as error:
        print(f"Code health check failed: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
