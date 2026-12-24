"""Repository-level machine guards (CLAUDE symlink, host paths, zero runtime deps, README version)."""

from __future__ import annotations

import ast
import importlib.util
import os
import re
import subprocess
import sys
from pathlib import Path

import prepare_commit_msg_hooks

REPO_ROOT = Path(__file__).resolve().parents[1]
PKG_ROOT = REPO_ROOT / "prepare_commit_msg_hooks"

# Assembled from segments so this guard file never triggers a literal grep hit.
_FORBIDDEN_PATTERNS = (
    ("linux-home", re.compile(r"/" + r"home/")),
    ("macos-home", re.compile(r"/" + r"Users/")),
    ("windows-users", re.compile(r"[A-Za-z]:\\" + r"Users\\")),
    ("home-import", re.compile(r"@" + r"~/")),
    ("cern-mirror", re.compile(r"gitlab\." + r"cern\.ch")),
    ("tsinghua-mirror", re.compile(r"pypi\.tuna\." + r"tsinghua\.edu\.cn")),
)


def _tracked_files() -> list[Path]:
    if (REPO_ROOT / ".git").exists():
        proc = subprocess.run(
            ["git", "ls-files", "-z"],
            cwd=REPO_ROOT,
            capture_output=True,
            check=True,
        )
        paths = [REPO_ROOT / entry.decode("utf-8") for entry in proc.stdout.split(b"\0") if entry]
        return [p for p in paths if p.is_file() and not p.is_symlink()]
    return [
        p
        for p in REPO_ROOT.rglob("*")
        if p.is_file() and ".git" not in p.parts and ".venv" not in p.parts
    ]


def _is_stdlib_or_local(module_name: str) -> bool:
    if module_name == "prepare_commit_msg_hooks":
        return True
    stdlib_names = getattr(sys, "stdlib_module_names", None)
    if stdlib_names is not None:
        return module_name in stdlib_names
    if module_name in sys.builtin_module_names:
        return True
    spec = importlib.util.find_spec(module_name)
    if spec is None or not spec.origin:
        return False
    origin = Path(spec.origin).resolve()
    return "site-packages" not in origin.parts and "dist-packages" not in origin.parts


def test_claude_symlink_and_agents_budget() -> None:
    agents = REPO_ROOT / "AGENTS.md"
    assert agents.is_file(), "AGENTS.md must exist"
    assert len(agents.read_bytes()) <= 6144, "AGENTS.md must stay <= 6144 bytes"
    claude = REPO_ROOT / "CLAUDE.md"
    assert claude.exists() or claude.is_symlink(), "CLAUDE.md must exist"
    if os.name == "posix":
        assert claude.is_symlink(), "CLAUDE.md must be a symlink to AGENTS.md"
        assert os.readlink(claude) == "AGENTS.md"


def test_no_host_paths_or_mirrors_in_tracked_files() -> None:
    offenders: list[str] = []
    for path in _tracked_files():
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        rel = path.relative_to(REPO_ROOT).as_posix()
        for lineno, line in enumerate(text.splitlines(), start=1):
            for label, pattern in _FORBIDDEN_PATTERNS:
                if pattern.search(line):
                    offenders.append(f"{rel}:{lineno} [{label}]")
    assert offenders == [], f"Forbidden paths or mirrors found: {offenders}"


def test_zero_third_party_runtime_deps() -> None:
    offenders: list[str] = []
    for path in sorted(PKG_ROOT.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        rel = path.relative_to(REPO_ROOT).as_posix()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".", 1)[0]
                    if not _is_stdlib_or_local(top):
                        offenders.append(f"{rel}:{node.lineno} import {alias.name}")
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                top = node.module.split(".", 1)[0]
                if not _is_stdlib_or_local(top):
                    offenders.append(f"{rel}:{node.lineno} from {node.module}")
    assert offenders == [], f"Non-stdlib runtime imports found: {offenders}"

    pyproject = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert re.search(r"^dependencies\s*=\s*\[.+\]", pyproject, re.M) is None


def test_readme_version_pins_match_package_version() -> None:
    expected = f"rev: v{prepare_commit_msg_hooks.__version__}"
    for name in ("README.md", "README_CN.md"):
        text = (REPO_ROOT / name).read_text(encoding="utf-8")
        pins = re.findall(r"rev:\s+v[0-9]+\.[0-9]+\.[0-9]+", text)
        assert pins, f"{name} missing pre-commit version pin"
        assert all(pin == expected for pin in pins), f"{name} pins {pins} != {expected}"
