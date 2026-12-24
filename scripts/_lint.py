"""Run all code quality checks in a single command.

Every Python repo runs the same checks against its own package through ``run_lint("<package>/")``.
A repo that doesn't install this library keeps an exact copy of this file as ``_lint.py``, so it is
standard library only; ``lint_setup_problems`` (``testing/conventions.py``) fails a changed copy.
"""

import glob
import subprocess
import tomllib
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

_IGNORED_MARKDOWN_DIRS = frozenset(
    {"node_modules", ".git", "__pycache__", ".venv", "venv", "env", "libpostal"}
)


# Eight lines or more that match in two files, whatever their comments: pylint reports more than
# the number it is given. The settings come from pyproject.toml only, which the convention tests
# read: pylint would take a pylintrc over it.
_SECOND_COPIES = (
    "--rcfile=pyproject.toml",
    "--disable=all",
    "--enable=duplicate-code",
    "--min-similarity-lines=7",
    "--score=n",
)


def _compared(packages: Iterable[str]) -> list[str]:
    """Return the packages' Python files, tests apart.

    Each by name: given a folder, pylint skips every one inside it that has no ``__init__.py``.
    """
    return [
        str(path)
        for package in packages
        for path in (sorted(Path(package).rglob("*.py")) or [Path(package)])
        if "tests" not in path.parts and not path.name.startswith(("test_", "conftest"))
    ]


@dataclass(frozen=True)
class Step:
    """One extra check a repo runs after ruff (``fatal=False`` reports it as a warning)."""

    cmd: tuple[str, ...]
    description: str
    fatal: bool = True


def run_command(cmd: Sequence[str], description: str, allow_failure: bool = False) -> bool:
    """Run a command and print status.

    Args:
        cmd: Command to run as list of strings.
        description: Human-readable description of what's being checked.
        allow_failure: If True, don't exit on failure (for warnings).

    Returns:
        True if command succeeded, False otherwise.

    """
    print(f"📝 {description}")
    try:
        result = subprocess.run(list(cmd), check=not allow_failure, text=True)
        if result.returncode == 0:
            print(f"✅ {description} passed")
        else:
            print(f"⚠️  {description} had warnings (non-fatal)")
        return result.returncode == 0
    except subprocess.CalledProcessError:
        if allow_failure:
            print(f"⚠️  {description} had errors (non-fatal)")
            return False
        print(f"❌ {description} failed")
        return False


def _uses_ty() -> bool:
    pyproject = Path("pyproject.toml")
    return pyproject.exists() and "ty" in tomllib.loads(pyproject.read_text()).get("tool", {})


def run_lint(
    *packages: str,
    vulture_whitelist: bool = True,
    extra_steps: Iterable[Step] = (),
    markdown_ignored: Iterable[str] = (),
) -> int:
    """Run ruff, vulture, pylint (second copies), ty, extra steps and mdformat; any finding fails.

    ty runs where ``pyproject.toml`` sets it up (``[tool.ty]``).

    Args:
        packages: The source directories vulture and pylint read, e.g. ``"src/"``.
        vulture_whitelist: Pass the repo's ``vulture_whitelist.py`` to vulture.
        extra_steps: Repo-specific checks run after those.
        markdown_ignored: Directory names mdformat must not touch, beyond the defaults.

    Returns:
        Exit code (0 for success, non-zero for failure).

    """
    print("🔍 Running code quality checks")
    print()

    if not run_command(["uv", "run", "ruff", "format", "."], "Formatting Python code with ruff"):
        return 1
    if not run_command(
        ["uv", "run", "ruff", "check", ".", "--fix"], "Linting Python code with ruff"
    ):
        return 1

    whitelist = ["vulture_whitelist.py"] if vulture_whitelist else []
    if not run_command(
        ["uv", "run", "vulture", *packages, *whitelist, "--min-confidence", "80"],
        "Checking for dead code with vulture",
    ):
        return 1

    if not run_command(
        ["uv", "run", "pylint", *_SECOND_COPIES, *_compared(packages)],
        "Looking for second copies with pylint",
    ):
        return 1

    steps = list(extra_steps)
    if _uses_ty():
        steps.insert(0, Step(("uv", "run", "ty", "check"), "Type checking with ty"))
    for step in steps:
        if not run_command(step.cmd, step.description, allow_failure=not step.fatal) and step.fatal:
            return 1

    ignored = _IGNORED_MARKDOWN_DIRS | set(markdown_ignored)
    md_files = [
        f
        for f in [*glob.glob("**/*.md", recursive=True), *glob.glob("**/*.mdc", recursive=True)]
        if ignored.isdisjoint(Path(f).parts)
    ]
    if md_files and not run_command(
        ["uv", "run", "mdformat", *md_files], "Formatting markdown files"
    ):
        return 1

    print()
    print("✨ All code quality checks complete!")
    return 0
