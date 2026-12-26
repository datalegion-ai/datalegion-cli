# Vendored from the shared test conventions, v0.4.216. Do not edit: re-copy it; the upgrade sweep diffs it.
"""The conventions every Data Legion repo holds, checked from a repo's tracked files.

1. Every test can fail: it asserts, raises or expects a raise (``pytest.raises``/``warns``, a mock
   ``assert_*``, ``fail``), itself or through a helper anywhere in the tests (``conftest.py``
   included, followed transitively). A test whose whole claim is that valid input runs says so in
   its name (``..._does_not_raise`` / ``..._do_not_raise``) and can fail by raising.
2. No test swallows an exception with ``except ...: pass``: it passes whatever happened.
3. No two tests share a body (decorators included): the second name's behavior goes untested.
4. ``CLAUDE.md`` loads in every session, so it stays short. Each file in ``.claude/rules/`` loads
   only with the files its ``paths`` name, and ``CLAUDE.md`` lists it, for work that opens none.
5. Guidance (``CLAUDE.md``, rules, skills) holds nothing that goes out of date: it says where to
   read a version, a status or a count, never the value (``goes_stale``).
6. A comment or docstring signs nothing with a person or a date (``signed_comments``): the rule goes
   in guidance, the story in the pull request.
7. Every ``.json`` file parses (``broken_json``): a broken migration otherwise fails when applied.
8. No tracked file holds one of our API keys (``raw_api_keys``).
9. Every repo runs the same security checks through ``_security.py`` (``security_setup_problems``).
10. Every Python repo lints the same way (``lint_setup_problems``): the shared settings and lint
    runner, no shared rule overridden, and a hook and CI that run every checker.
11. Every exception says why (``unexplained_exceptions``), on its line or in ``pyproject.toml``.
12. No test reaches a host beyond this machine: each repo's ``conftest.py`` makes
    ``refuse_network_beyond_this_machine`` an autouse fixture, and suites run in random order
    (pytest-randomly), so a test leaning on another's state fails (``suite_setup_problems``, run by
    ``lint_setup_problems``).
13. Scripts read alike (``script_problems``, run by ``lint_setup_problems``): one word per option,
    a name on every database connection, a time limit on every ``urlopen``.

Standard library only, and nothing else from datalegion_shared imports this or is imported here:
a consumer's standardization caches fingerprint every shared module its code imports, so this
module must stay outside that closure. Repos that don't depend on datalegion-shared vendor a
byte-identical copy of this file; the upgrade sweep diffs the copies against this one.
"""

from __future__ import annotations

import ast
import hashlib
import importlib
import importlib.util
import io
import ipaddress
import json
import os
import re
import socket
import subprocess
import tokenize
import tomllib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

TEST_FILES = ("*test_*.py", "*_test.py")
HELPER_FILES = ("*tests/*.py", "*conftest.py")
NO_RAISE_SUFFIXES = ("_does_not_raise", "_do_not_raise")
GUIDANCE_MAX_LINES = 200
# Claude Code reads only the start of a longer file that loads on demand
GUIDANCE_MAX_CHARS = 40_000

YEAR = r"(?<![A-Za-z\d,.])20[2-4]\d(?!\d|,\d)"
MONTH = (
    "Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?"
    "|Sept?(?:ember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?"
)
STALE = {
    "a date": re.compile(rf"{YEAR}|\b(?:{MONTH}) \d{{1,2}}\b"),
    "a version": re.compile(r"(?<![\d.])v?\d+\.\d+\.\d+(?!\.?\d)|\bv\d+\.\d+"),
    "a pull request number": re.compile(
        r"(?<!&)#\d{2,5}\b|\b(?:PRs?|pull requests?) #?\d+", re.IGNORECASE
    ),
    "a word for now": re.compile(
        r"\b(?:currently|presently|as of(?! the\b)|right now|at the moment(?! of\b)"
        r"|(?<!most )recently|nowadays|these days)\b",
        re.IGNORECASE,
    ),
}
# Code, link targets and web addresses don't count
SKIP = re.compile(r"(```|~~~).*?\1|(`+)[^`\n]+\2|\]\([^)]*\)|https?://\S+", re.DOTALL)
# The date of a decision stays true, as a table row's first cell or in "(user, 2026-01-31)"; so does
# a criterion of the accessibility standard
LASTING = re.compile(
    r"^\| *20\d\d-\d\d-\d\d *\||\(user, 20\d\d-\d\d-\d\d\)"
    r"|\bWCAG(?: \d\.\d)?(?:(?:,|/| and| AA?)* ?\(?"
    r"(?:1\.[1-4]|2\.[1-5]|3\.[1-3]|4\.1)\.\d{1,2}(?![\d.]\d)\)?)+",
    re.MULTILINE,
)
# A measurement or a deadline may hold a date, in its own sentence only
DATED = re.compile(
    r"\b(?:measured|expires?|valid until|deadline)\b(?:(?!\.\s).)*", re.IGNORECASE | re.DOTALL
)
FRONT_MATTER = re.compile(r"\A---\n.*?\n---\n", re.DOTALL)
BLOCK = re.compile(r"\n\s*\n|\n(?=\s*(?:[-*|]|\d+\.) )")

_DAY = r"20[2-4]\d-[01]\d(?:-[0-3]\d)?"
# "(measured, 2026-01-31)", "(2026-01-31, the outage)", "user, 2026-01-31". Never a bare date:
# nearly always an example, a law or a clock change
SIGNED = re.compile(
    rf"(?<!\w)\([^()]*[^\W\d][^()]*[,;] {_DAY}\)|(?<!\w)\({_DAY}[,;] [^\W\d][^()]*\)"
    rf"|\b(?:user|review(?:er)?|measured|audited|decided|incident|outage),? (?:on |of )?\(?{_DAY}",
    re.IGNORECASE,
)
QUOTED = re.compile(r"`[^`\n]*`|\"[^\"\n]*\"|(?<!\w)'[^'\n]*'(?!\w)|https?://\S+")
COMMENTS = {
    ("*.ts", "*.tsx", "*.mts", "*.js", "*.mjs"): re.compile(
        r"/\*.*?\*/|(?<![:\w\"'`])//[^\n]*", re.DOTALL
    ),
    ("*.sh", "*.yml", "*.yaml", "*.toml", "*.tf"): re.compile(
        r"(?:^|(?<=\s))#[^\n]*", re.MULTILINE
    ),
    ("*.sql",): re.compile(r"(?:^|(?<=\s))--\s[^\n]*", re.MULTILINE),
}
# These hold comments, so json can't read them
JSON_WITH_COMMENTS = re.compile(r"(^|/)(tsconfig[^/]*|jsconfig|devcontainer|\.vscode/[^/]*)\.json$")


def _tracked(root: Path, patterns: tuple[str, ...]) -> dict[str, ast.Module]:
    names = subprocess.run(
        ["git", "ls-files", "-z", *patterns], cwd=root, capture_output=True, text=True, check=True
    ).stdout.split("\0")[:-1]
    return {
        name: ast.parse((root / name).read_text(encoding="utf-8")) for name in sorted(set(names))
    }


def _functions(tree: ast.AST) -> list[ast.FunctionDef | ast.AsyncFunctionDef]:
    return [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]


Test = tuple[tuple[ast.ClassDef, ...], ast.FunctionDef | ast.AsyncFunctionDef]


def _tests(tree: ast.Module) -> list[Test]:
    """Return the tests pytest collects, each with the classes it sits in.

    Module-level ``test*`` and ``test*`` methods of ``Test*`` classes, a ``Test*`` class nested in
    one included. A ``test*`` function nested in a fixture or another function (a route handler
    named ``test_endpoint``) is no test.
    """
    found: list[Test] = []

    def collect(body: list[ast.stmt], classes: tuple[ast.ClassDef, ...]) -> None:
        for node in body:
            if isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
                collect(node.body, (*classes, node))
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if node.name.startswith("test"):
                    found.append((classes, node))

    collect(tree.body, ())
    return found


def _where(
    name: str, classes: tuple[ast.ClassDef, ...], fn: ast.FunctionDef | ast.AsyncFunctionDef
) -> str:
    """``file::Class::test``, so two same-named methods in two classes can be told apart."""
    return "::".join([name, *(cls.name for cls in classes), fn.name])


def _checks_directly(fn: ast.AST) -> bool:
    for node in ast.walk(fn):
        if isinstance(node, (ast.Assert, ast.Raise)):
            return True
        if isinstance(node, (ast.With, ast.AsyncWith)) and any(
            re.search(r"\b(raises|warns)\(", ast.unparse(item.context_expr)) for item in node.items
        ):
            return True
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr.startswith("assert") or node.func.attr == "fail":
                return True
    return False


def _called_names(fn: ast.AST) -> set[str]:
    names = set()
    for node in ast.walk(fn):
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name):
                names.add(node.func.id)
            elif isinstance(node.func, ast.Attribute):
                names.add(node.func.attr)
    return names


def silent_tests(
    root: Path, tests: tuple[str, ...] = TEST_FILES, helpers: tuple[str, ...] = HELPER_FILES
) -> list[str]:
    """Return every test that can't fail: no assertion or raise, itself or through a helper."""
    trees = _tracked(root, tests)
    by_name = {
        fn.name: fn
        for tree in [*_tracked(root, helpers).values(), *trees.values()]
        for fn in _functions(tree)
        if not fn.name.startswith("test")
    }
    checking = {name for name, fn in by_name.items() if _checks_directly(fn)}
    while more := {n for n, fn in by_name.items() if _called_names(fn) & checking} - checking:
        checking |= more  # a helper calling a checking helper checks too
    return [
        _where(name, classes, fn)
        for name, tree in trees.items()
        for classes, fn in _tests(tree)
        if not _checks_directly(fn)
        and not (_called_names(fn) & checking)
        and not fn.name.endswith(NO_RAISE_SUFFIXES)
    ]


def swallowing_tests(root: Path, tests: tuple[str, ...] = TEST_FILES) -> list[str]:
    """Return every ``except ...: pass`` inside a test, as ``file::Class::test:line``."""
    found = []
    for name, tree in _tracked(root, tests).items():
        for classes, fn in _tests(tree):
            for node in ast.walk(fn):
                if isinstance(node, ast.Try) and any(
                    all(
                        isinstance(stmt, ast.Pass)
                        or (isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant))
                        for stmt in handler.body
                    )
                    for handler in node.handlers
                ):
                    found.append(f"{_where(name, classes, fn)}:{node.lineno}")
    return found


def _self_members_used(fn: ast.AST, cls: ast.ClassDef | None) -> list[ast.stmt]:
    """Return the definitions of the ``self.X`` members a method uses, from its own class."""
    if cls is None:
        return []
    used = {
        n.attr
        for n in ast.walk(fn)
        if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == "self"
    }
    members = []
    for node in cls.body:
        if (isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in used) or (
            isinstance(node, (ast.Assign, ast.AnnAssign))
            and any(
                isinstance(t, ast.Name) and t.id in used
                for t in (node.targets if isinstance(node, ast.Assign) else [node.target])
            )
        ):
            members.append(node)
    return members


def duplicate_test_bodies(root: Path, tests: tuple[str, ...] = TEST_FILES) -> list[list[str]]:
    """Return groups of tests with one body (decorators included, docstrings ignored).

    A method's body includes the definitions of the ``self`` helpers it calls: twin person and
    company test classes share bodies but call their own ``self._slot``, so they test different
    code and are no duplicates.
    """
    by_body: dict[str, list[str]] = {}
    for name, tree in _tracked(root, tests).items():
        for classes, fn in _tests(tree):
            body = fn.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                body = body[1:]
            used = _self_members_used(fn, classes[-1] if classes else None)
            key = ast.dump(
                ast.Module(body=[*map(ast.Expr, fn.decorator_list), *body, *used], type_ignores=[])
            )
            by_body.setdefault(key, []).append(_where(name, classes, fn))
    return [names for names in by_body.values() if len(names) > 1]


def _expand(glob: str) -> list[str]:
    """Return the globs a ``{a,b}`` glob stands for."""
    braces = re.search(r"\{([^{}]*)\}", glob)
    if not braces:
        return [glob]
    head, tail = glob[: braces.start()], glob[braces.end() :]
    return [g for option in braces[1].split(",") for g in _expand(head + option + tail)]


def _glob_regex(glob: str) -> re.Pattern[str]:
    wild = {"**/": "(?:.*/)?", "**": ".*", "*": "[^/]*"}
    return re.compile(
        "".join(wild.get(part, re.escape(part)) for part in re.split(r"(\*\*/|\*\*|\*)", glob))
    )


def _size_problems(name: str, text: str, max_lines: int | None = None) -> list[str]:
    problems = []
    if max_lines and len(text.splitlines()) >= max_lines:
        problems.append(f"{name}: {max_lines} lines or more")
    if len(text) >= GUIDANCE_MAX_CHARS:
        problems.append(f"{name}: {GUIDANCE_MAX_CHARS} characters or more")
    return problems


def _rule_file_problems(name: str, text: str, tracked: list[str]) -> list[str]:
    """Return why a rule file would load nowhere, everywhere or in part."""
    problems = _size_problems(name, text)
    frontmatter = re.match(r'---\npaths:\n((?:  - "[^"\n]+"\n)+)---\n', text)
    if not frontmatter:
        return [*problems, f'{name}: does not open with ---, paths:, lines of   - "glob", ---']
    for glob in re.findall(r'"([^"]+)"', frontmatter[1]):
        if "[" in glob:
            problems.append(f"{name}: {glob} reads its brackets as a character class")
            continue
        for one in _expand(glob):
            if not one.strip("*/"):
                problems.append(f"{name}: {one} matches every file")
            elif not any(map(_glob_regex(one).fullmatch, tracked)):
                problems.append(f"{name}: {one} matches no file")
    return problems


def goes_stale(text: str) -> list[str]:
    """Return what in this text will be wrong one day.

    A net, not proof: no pattern sees "we have 25" or "not built yet". Text in backticks doesn't
    count, which is also how a version or year that never changes ("TLS 1.2") gets through.
    """
    found = []
    for block in BLOCK.split(LASTING.sub("|", SKIP.sub("", FRONT_MATTER.sub("", text)))):
        kept = DATED.sub(lambda m: STALE["a date"].sub("", m[0]), block)
        found += [
            f"{name} that will go out of date: {line.strip()[:60]}"
            for line in kept.splitlines()
            for name, pattern in STALE.items()
            if pattern.search(line)
        ]
    return found


def guidance_problems(root: Path) -> list[str]:
    """Return what is wrong with the repo's ``CLAUDE.md``, ``.claude/rules/`` and skills.

    A rule file opens with frontmatter that holds ``paths`` alone, one double-quoted glob a line:
    any other shape can parse to no paths, which loads the file in every session.
    """
    listed = subprocess.run(
        ["git", "ls-files", "-z"], cwd=root, capture_output=True, text=True, check=True
    ).stdout.split("\0")[:-1]
    tracked = [name for name in listed if (root / name).exists()]
    texts = {
        name: (root / name).read_text(encoding="utf-8")
        for name in tracked
        if name.endswith(".md") and (root / name).is_file()
    }
    cores = [name for name in texts if Path(name).name == "CLAUDE.md"]
    if not cores:
        return ["no CLAUDE.md"]
    problems = [
        f"{name}: a link, whose files this check does not read"
        for name in tracked
        if ".claude/rules/" in f"/{name}" and (root / name).is_symlink()
    ]
    for name in cores:
        problems += _size_problems(name, texts[name], GUIDANCE_MAX_LINES)
        # An import loads whole with the file that names it
        prose = re.sub(r"```.*?```|`[^`\n]*`", "", texts[name], flags=re.DOTALL)
        problems += [
            f"{name}: imports {path}, which loads with it"
            for path in re.findall(r"(?:^|\s)@([\w./~-]*[./][\w./~-]+)", prose)
        ]
    core = "\n".join(re.sub(r"```.*?```", "", texts[name], flags=re.DOTALL) for name in cores)
    rules = [name for name in texts if "/.claude/rules/" in f"/{name}"]
    short = {name: name.split(".claude/rules/", 1)[1] for name in rules}
    for name in rules:
        if f"| `{short[name]}`" not in core:
            problems.append(f"{name}: not in CLAUDE.md's table")
        problems += _rule_file_problems(name, texts[name], tracked)
    for name in texts:
        if Path(name).name == "CLAUDE.md" or re.search(r"(^|/)\.claude/(rules|skills)/", name):
            problems += [f"{name}: {one}" for one in goes_stale(texts[name])]
    if rules:
        problems += [
            f"CLAUDE.md's table names {row}, no file in .claude/rules/"
            for row in re.findall(r"^\| `([\w./-]+\.md)`", core, flags=re.MULTILINE)
            if row not in short.values()
        ]
    return problems


def _names(root: Path, *patterns: str) -> list[str]:
    listed = subprocess.run(
        ["git", "ls-files", "-z", *patterns], cwd=root, capture_output=True, text=True, check=True
    ).stdout.split("\0")[:-1]
    return [name for name in listed if (root / name).is_file()]


def _python_comments(text: str) -> Iterator[tuple[int, str]]:
    for token in tokenize.generate_tokens(io.StringIO(text).readline):
        if token.type == tokenize.COMMENT:
            yield token.start[0], token.string
    documented = (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, documented) and (docstring := ast.get_docstring(node, clean=False)):
            yield node.body[0].lineno, docstring


def signed_comments(root: Path) -> list[str]:
    """Return each comment or docstring line that names who asked or the day it was true.

    A net, not proof. A date the reader needs, such as a law's, passes in backticks. Applied
    migrations are left alone: they never change.
    """
    problems = []
    for patterns, comment in {("*.py",): None, **COMMENTS}.items():
        for name in _names(root, *patterns):
            if "migrations/" in name:
                continue
            try:
                text = (root / name).read_text(encoding="utf-8")
                comments = (
                    [(text.count("\n", 0, m.start()) + 1, m[0]) for m in comment.finditer(text)]
                    if comment
                    else list(_python_comments(text))
                )
            except (SyntaxError, ValueError, tokenize.TokenError) as error:
                problems.append(f"{name}: can't be read: {error}")
                continue
            problems += [
                f"{name}:{first + offset}: {line.strip()[:100]}"
                for first, comment_text in comments
                for offset, line in enumerate(comment_text.splitlines())
                if SIGNED.search(QUOTED.sub("", line))
            ]
    return problems


def _unexplained_settings(name: str, text: str) -> Iterator[str]:
    """Yield each setting in ``pyproject.toml`` that makes an exception with no comment by it.

    The comment is above it, with nothing but its neighbors between, or inside its list.
    """
    tool = tomllib.loads(text).get("tool", {})
    lint = tool.get("ruff", {}).get("lint", {})
    allowed = tool.get("ty", {}).get("analysis", {}).get("allowed-unresolved-imports")
    keys = [
        *(["extend-ignore"] if lint.get("extend-ignore") else []),
        *(files for files, rules in lint.get("extend-per-file-ignores", {}).items() if rules),
        *(["allowed-unresolved-imports"] if allowed else []),
    ]
    lines = text.splitlines()
    # What is left of a line once its strings are gone: a "#" there starts a comment
    bare = [re.sub(r""""[^"]*"|'[^']*'""", "", line).strip() for line in lines]
    for key in keys:
        named = re.compile(rf"""\s*[\w.'" -]*(?<![\w-]){re.escape(key)}["']?\s*=""")
        first = next((i for i, line in enumerate(lines) if named.match(line)), 0)
        last = next(
            (i for i in range(first, len(bare)) if bare[i].split("#")[0].rstrip().endswith("]")),
            first,
        )
        above = first
        while above and bare[above - 1] and not bare[above - 1].startswith(("[", "#")):
            above -= 1
        over = above > 0 and bare[above - 1].startswith("#")
        if not over and not any("#" in line for line in bare[first : last + 1]):
            yield f"{name}: {key}: no comment says why"


def unexplained_exceptions(root: Path) -> list[str]:
    """Return each Python exception to a rule that gives no reason, or that another tool reads."""
    problems = []
    for name in _names(root, "*.py"):
        text = (root / name).read_text(encoding="utf-8")
        if not any(one.search(text) for one in (EXCEPTION, OTHER_EXCEPTION, PYLINT)):
            continue
        for token in tokenize.generate_tokens(io.StringIO(text).readline):
            if token.type != tokenize.COMMENT:
                continue
            at = f"{name}:{token.start[0]}"
            comment = NO_REASON.sub("", token.string)
            if PYLINT.search(token.string):
                alone = not token.line[: token.start[1]].strip()
                if not (alone and SECOND_COPY.fullmatch(token.string)):
                    problems.append(
                        f"{at}: only `# pylint: disable=duplicate-code  # <why>`, on its own line,"
                        " first in the function or file"
                    )
            elif OTHER_EXCEPTION.search(comment):
                problems.append(f"{at}: write `# ty: ignore[<rule>]` and why")
            elif EXCEPTION.search(comment) and not re.search(
                r"[a-z]{2}", EXCEPTION.sub("", comment)
            ):
                problems.append(f"{at}: {token.string[:60]}: say why on the line")
    for name in _names(root, "*pyproject.toml"):
        problems += _unexplained_settings(name, (root / name).read_text(encoding="utf-8"))
    return problems


def broken_json(root: Path) -> list[str]:
    """Return each tracked ``.json`` file that does not parse, with why."""
    problems = []
    for name in _names(root, "*.json"):
        if JSON_WITH_COMMENTS.search(name):
            continue
        try:
            json.loads((root / name).read_text(encoding="utf-8"))
        except ValueError as error:
            problems.append(f"{name}: {error}")
    return problems


def raw_api_keys(root: Path) -> list[str]:
    """Return each tracked file that holds one of our API keys: git history keeps it for good.

    Trivy knows other companies' keys, not ours.
    """
    key = re.compile(rb"legion_[0-9a-f]{64}")
    return [name for name in _names(root) if key.search((root / name).read_bytes())]


# The exact files a repo carries, by the name it keeps them under
SHARED_SHA256 = {
    "ruff-base.toml": "2b4843e69ee20788dfee4321828df0977cc445a68fb3009b897644a6d93471ba",
    "_lint.py": "bf71dcd175d70aa9bfcf8a7c7631642b1fbe21076161889deeb413513bd2a5bc",
    "_security.py": "4bb9b49cefc1f6209125f74dce3163d58c87190a89f166f398ad3e4f7d40b7fe",
    "check_workflow_names.py": "4cc5114bbcffb67409ff5ea7468f031e3740b382e7ec26e4afeec38804c33d4a",
}
CHECKERS = {"mdformat", "pylint", "ruff", "ty", "vulture"}
# All a repo may set in each checker's table: anything else replaces or undoes what the shared
# settings say
ALLOWED = {
    "pylint": set(),
    "ruff": {
        "extend",
        "extend-exclude",
        "src",
        "target-version",
        "lint.allowed-confusables",
        "lint.extend-ignore",
        "lint.extend-per-file-ignores",
        "lint.extend-select",
        "lint.isort.known-first-party",
        "lint.isort.known-third-party",
    },
    "ty": {
        "analysis.allowed-unresolved-imports",
        "environment.extra-paths",
        "environment.python-version",
        "src.exclude",
    },
    "vulture": set(),
}
# One rule, "B008"; "D1" is the docstrings a private repo may leave out
ONE_RULE = re.compile(r"[A-Z]+\d{3,}|D1")
# An exception, its codes included, in every spelling ruff and ty obey
EXCEPTION = re.compile(
    r"#\s*(?:(?:(?:ruff|flake8)\s*:\s*)?(?i:noqa)(?:\s*:\s*[A-Z]+\d+(?:[,\s]+[A-Z]+\d+)*)?"
    r"|ruff\s*:\s*(?:disable|file-ignore|ignore)\s*\[[^\]]*\]"
    r"|ty\s*:\s*ignore(?:\s*\[[^\]]*\])?)"
)
# ty obeys another checker's comment, which nothing holds to a rule's name or a reason
OTHER_EXCEPTION = re.compile(r"#\s*(?:type\s*:\s*ignore|(?:pyright|mypy)\s*:)")
# pylint obeys its name anywhere in a comment. The one exception ends at the next "#", and counts
# only on its own line: at a function's top for that function, at the file's top for the file
PYLINT = re.compile(r"\bpylint\s*:")
SECOND_COPY = re.compile(r"# pylint: disable=duplicate-code  # (?!.*pylint).*[a-z]{2}.*")
# Another tool's comment, or one named in passing, is no reason
NO_REASON = re.compile(r"#\s*(?:fmt|isort|nosec|pragma)\b[^#]*|`[^`]*`")
# A package people install can't ship a `lint` command, so it has scripts/lint.py
LINT_COMMAND = re.compile(
    r"uv run (?:--[\w-]+ )*(?:lint|datalegion-shared-lint|python scripts/lint\.py)"
    r"(?=[\"']?\s*(?:$|&&))",
    re.MULTILINE,
)
OTHER_TOOLS = re.compile(r"\b(bandit|gitleaks|osv-scanner|pip-audit|trivy-action|zizmor-action)\b")
CANNOT_FAIL = re.compile(r"\|\| *true|continue-on-error: *true|\bif: *false\b")


def _settings(table: dict, prefix: str = "") -> Iterator[str]:
    for key, value in table.items():
        # A table of file patterns is one setting
        if isinstance(value, dict) and key != "extend-per-file-ignores":
            yield from _settings(value, f"{prefix}{key}.")
        else:
            yield f"{prefix}{key}"


def _uncommented(path: Path) -> str:
    return re.sub(r"(?m)^\s*#.*\n?|\s#.*$", "", path.read_text(encoding="utf-8"))


def _hidden(root: Path, name: str, tool: dict) -> list[str]:
    """Return each setting that keeps a checker from a tracked Python file.

    ruff leaves out a bare name at any depth. A wildcard is refused: it hides files nobody named.
    """
    folder = Path(name).parent.as_posix()
    inside = "" if folder == "." else f"{folder}/"
    tracked = [
        one.removeprefix(inside)
        for one in _names(root, "*.py")
        if one.startswith(inside) and Path(one).name != "vulture_whitelist.py"
    ]
    patterns = {
        "ruff": tool.get("ruff", {}).get("extend-exclude", []),
        "ty": tool.get("ty", {}).get("src", {}).get("exclude", []),
    }
    return [
        f"{name}: [tool.{checker}] leaves out {pattern}, which can hold Python we keep"
        for checker, excluded in patterns.items()
        for pattern in excluded
        if "*" in pattern or any(f"/{pattern.strip('./')}/" in f"/{one}/" for one in tracked)
    ]


def _project_problems(name: str, tool: dict) -> list[str]:
    """Return what one ``pyproject.toml`` sets that isn't a repo's to set."""
    problems = [
        f"{name}: [tool.{checker}] sets {setting}, which the shared settings own"
        for checker, allowed in ALLOWED.items()
        for setting in _settings(tool.get(checker, {}))
        if setting not in allowed
    ]
    ruff = tool.get("ruff", {})
    root = name == "pyproject.toml"
    parent = "ruff-base.toml" if root else "../" * name.count("/") + "pyproject.toml"
    if (root or ruff) and ruff.get("extend") != parent:
        problems.append(f"{name}: [tool.ruff] doesn't extend {parent}")
    lint = ruff.get("lint", {})
    problems += [
        f"{name}: [tool.ruff] ignores {rule}, a whole family; name each rule"
        for rule in lint.get("extend-ignore", [])
        if not ONE_RULE.fullmatch(rule)
    ]
    problems += [
        f"{name}: [tool.ruff] ignores {', '.join(rules)} in {files}; name the rules and the files"
        for files, rules in lint.get("extend-per-file-ignores", {}).items()
        if "ALL" in rules or not files.removesuffix(".py").strip("*/")
    ]
    return problems


def _copy_problems(root: Path, name: str, *, needed: bool = True) -> list[str]:
    copies = _names(root, name, f"*/{name}")
    if needed and not copies:
        return [f"{name}: missing; copy it from datalegion-shared"]
    return [
        f"{copy}: not the shared file; re-copy it from datalegion-shared"
        for copy in copies
        if hashlib.sha256((root / copy).read_bytes()).hexdigest() != SHARED_SHA256[name]
    ]


def _pull_request_steps(root: Path) -> Iterator[tuple[str, str, list[str]]]:
    """Yield each workflow a pull request runs: its name, its text, its steps; comments left out."""
    for name in _names(root, ".github/workflows/*.yml", ".github/workflows/*.yaml"):
        text = _uncommented(root / name)
        if re.search(r"(?m)^  pull_request:|^on: .*\bpull_request\b", text):
            yield name, text, re.split(r"(?m)^ +- (?=name:|run:|uses:)", text)


def security_setup_problems(root: Path) -> list[str]:
    """Return how this repo's security checks differ from every other repo's."""
    # datalegion-shared runs the source itself
    source = _names(root, "src/datalegion_shared/scripts/security.py")
    problems = _copy_problems(root, "_security.py", needed=not source)
    problems += _copy_problems(root, "check_workflow_names.py")
    workflows = list(_pull_request_steps(root))
    for check in ("scan", "workflows", "audit"):
        command = re.compile(rf"python3 [\w./-]*security\.py {check}[\"']?\s*$", re.MULTILINE)
        steps = [
            (name, step) for name, _, steps in workflows for step in steps if command.search(step)
        ]
        if not steps:
            problems.append(f".github/workflows: no pull request runs _security.py {check}")
        for name, step in steps:
            if CANNOT_FAIL.search(step):
                problems.append(f"{name}: _security.py {check} runs, but can't fail")
            if "TRIVY_" in step:
                problems.append(f"{name}: a TRIVY_ setting changes what _security.py {check} does")
            if check == "audit" and "GH_TOKEN:" not in step:
                problems.append(f"{name}: _security.py audit needs GH_TOKEN for its online checks")
    for name, text, _ in workflows:
        if re.search(r"security\.py", text) and re.search(r"(?m)^    paths(?:-ignore)?:", text):
            problems.append(f"{name}: the security checks skip some pull requests (paths)")
    for name in _names(root, ".github/workflows/*.yml", ".github/workflows/*.yaml"):
        text = _uncommented(root / name)
        problems += [
            f"{name}: runs {tool}, whose job _security.py does"
            for tool in sorted(set(OTHER_TOOLS.findall(text)))
        ]
        problems += [
            f"{name}: {command.strip()} takes a lock that no longer matches; add --locked"
            for command in re.findall(r"uv sync\b[^\n#|&]*", re.sub(r"name: .*", "", text))
            if "--locked" not in command
        ]
    problems += [
        f"{name}: changes what a security check does for the whole repo"
        for name in _names(root, "*.shellcheckrc", "trivy.yaml", "trivy-secret.yaml")
    ]
    if (root / ".trivyignore").exists():
        problems.append(".trivyignore: use .trivyignore.yaml, where each entry says why")
    accepted = root / ".trivyignore.yaml"
    if accepted.exists() and "\nvulnerabilities:" in "\n" + accepted.read_text(encoding="utf-8"):
        problems.append(".trivyignore.yaml: an accepted package problem goes in osv-scanner.toml")
    problems += [
        f"{name}: only the one at the root is read" for name in _names(root, "*/osv-scanner.toml")
    ]
    ignored = root / "osv-scanner.toml"
    if ignored.exists():
        settings = tomllib.loads(ignored.read_text(encoding="utf-8"))
        problems += [
            f"osv-scanner.toml: {name} skips more than one known problem"
            for name in sorted(set(settings) - {"IgnoredVulns"})
        ]
        problems += [
            f"osv-scanner.toml: {entry.get('id')} needs a reason and an end date"
            for entry in settings.get("IgnoredVulns", [])
            if not (
                entry.get("reason") and (entry.get("ignoreUntil") or entry.get("effectiveUntil"))
            )
        ]
    return problems


def lint_setup_problems(root: Path) -> list[str]:
    """Return how this repo's lint differs from every other Python repo's.

    For a repo with a ``pyproject.toml`` at its root.
    """
    core = root / "pyproject.toml"
    if not core.exists():
        return ["no pyproject.toml at the root, where a Python repo sets up lint"]
    project = tomllib.loads(core.read_text(encoding="utf-8"))
    listed = [
        *project.get("project", {}).get("dependencies", []),
        *(one for group in project.get("dependency-groups", {}).values() for one in group),
    ]
    packages = {_normalized(re.split(r"[^\w.-]", one)[0]) for one in listed if isinstance(one, str)}
    packages.add(_normalized(project.get("project", {}).get("name", "")))
    # A workspace member's dependencies are installed with the root's
    for member in project.get("tool", {}).get("uv", {}).get("workspace", {}).get("members", []):
        for path in root.glob(f"{member}/pyproject.toml"):
            nested = tomllib.loads(path.read_text(encoding="utf-8")).get("project", {})
            packages |= {
                _normalized(re.split(r"[^\w.-]", one)[0]) for one in nested.get("dependencies", [])
            }
    problems = [
        f"pyproject.toml: {checker} isn't a dev dependency, so lint can't run it"
        for checker in sorted(CHECKERS - packages)
    ]
    if not project.get("tool", {}).get("ty"):
        problems.append("pyproject.toml: no [tool.ty], so types go unchecked")
    for name in ("ruff-base.toml", "_lint.py"):
        needed = name != "_lint.py" or "datalegion-shared" not in packages
        problems += _copy_problems(root, name, needed=needed)
    for name in _names(root, "*pyproject.toml"):
        tool = tomllib.loads((root / name).read_text(encoding="utf-8")).get("tool", {})
        problems += _project_problems(name, tool) + _hidden(root, name, tool)
    problems += [
        f"{name}: the checker reads this instead of pyproject.toml"
        for name in _names(root, "*ruff.toml", "*ty.toml")
        if Path(name).name in {"ruff.toml", ".ruff.toml", "ty.toml"}
    ]
    runners = [name for name in _names(root, "*.py") if Path(name).name.startswith("lint")]
    if not any(re.search(r"(?<!def )\brun_lint\(", _uncommented(root / one)) for one in runners):
        problems.append("lint.py: doesn't call the shared run_lint")
    hook = root / "lefthook.yml"
    commands = _uncommented(hook) if hook.exists() else ""
    if not LINT_COMMAND.search(commands) or "stage_fixed: true" not in commands:
        problems.append("lefthook.yml: the commit hook doesn't run lint and keep its fixes")
    for name, text, steps in _pull_request_steps(root):
        at = [i for i, step in enumerate(steps) if LINT_COMMAND.search(step)]
        if not at:
            continue
        if re.search(r"(?m)^    paths(?:-ignore)?:", text):
            problems.append(f"{name}: lint skips some pull requests (paths)")
        compares = [step for step in steps[at[0] :] if "git diff --exit-code" in step]
        if not compares:
            problems.append(f"{name}: doesn't fail on a file lint changed")
        if any(CANNOT_FAIL.search(step) for step in (steps[at[0]], *compares)):
            problems.append(f"{name}: lint runs, but can't fail")
        break
    else:
        problems.append(".github/workflows: no pull request runs lint")
    return (
        problems + unexplained_exceptions(root) + suite_setup_problems(root) + script_problems(root)
    )


OPTION_WORDS = {
    **dict.fromkeys(("--out", "--out-dir", "--out-file", "--out-prefix", "--json-out"), "--output"),
    **dict.fromkeys(("--build", "--build-version", "--version-name"), "--version"),
}
# Refused only as a switch: `--commit <sha>` names a commit
SWITCH_WORDS = dict.fromkeys(("--go", "--commit", "--confirm", "--yes", "--execute"), "--apply")
ACTS_AT_ONCE = re.compile(r"#[^\n]*acts at once: \w")
# A `case` branch or a comparison, not a command given the option (`$(aws ... --dry-run)`)
SHELL_DRY_RUN = re.compile(
    r"""^\s*(?:["']?-[\w-]+["']?\s*\|\s*)*["']?--dry-run["']?\s*(?:\|[^)]*)?\)|\s==?\s*["']?--dry-run\b"""
)
DRIVERS = {"psycopg", "psycopg2", "asyncpg"}
CONNECTS = re.compile(
    r"(?:\b(?:psycopg2?|asyncpg)|Connection)\.connect$"
    r"|(?<!redis\.)(?<!asyncio\.)\b(?:Async|Threaded|Simple)?(?:Null)?ConnectionPool$|create_pool$"
)


def _option_problem(call: ast.Call, source: str) -> str | None:
    words = [a.value for a in call.args if isinstance(a, ast.Constant) and isinstance(a.value, str)]
    switch = any(
        k.arg == "action"
        and ast.unparse(k.value).endswith(
            ("'store_true'", "'store_const'", "BooleanOptionalAction")
        )
        for k in call.keywords
    )
    for word in words:
        better = OPTION_WORDS.get(word) or (SWITCH_WORDS.get(word) if switch else None)
        if better:
            return f"{word} is {better} in every other script"
        if word == "--dry-run":
            lines = source.splitlines()[call.lineno - 1 : call.end_lineno]
            if not ACTS_AT_ONCE.search("\n".join(lines)):
                return (
                    "--dry-run means a bare command does the real thing: only preview until --apply,"
                    " or say why on the option (# acts at once: ...)"
                )
    return None


def _named_connection(call: ast.Call, named: set[str]) -> bool:
    text = ast.unparse(call)
    return "application_name" in text or any(
        isinstance(node, ast.Name | ast.Attribute) and ast.unparse(node) in named
        for node in ast.walk(call)
    )


def script_problems(root: Path) -> list[str]:
    """Return scripts unlike every other repo's, and calls that can't be traced or never end.

    The option words, a preview that has to be asked for, a Postgres connection with no
    ``application_name`` (the server's own list then shows a reader no one can place), and a
    ``urlopen`` with no timeout, which waits for good. Tests are left out.
    """
    problems = []
    tests = set(_names(root, *TEST_FILES, *HELPER_FILES))
    for name, tree in _tracked(root, ("*.py",)).items():
        if name in tests:
            continue
        source = (root / name).read_text(encoding="utf-8")
        named = {
            ast.unparse(target)
            for node in ast.walk(tree)
            if isinstance(node, ast.Assign | ast.AnnAssign)
            and node.value
            and "application_name" in ast.unparse(node.value)
            for target in (node.targets if isinstance(node, ast.Assign) else [node.target])
        }
        # A bare name's module and its name there: `from psycopg import connect as c`
        imported = {
            alias.asname or alias.name: (str(node.module).split(".")[0], alias.name)
            for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom)
            for alias in node.names
        }
        for call in (node for node in ast.walk(tree) if isinstance(node, ast.Call)):
            # `Connection[dict].connect` is `Connection.connect`
            called = re.sub(r"\[.*\]", "", ast.unparse(call.func))
            module, there = imported.get(called, ("", ""))
            connects = module != "redis" and (
                CONNECTS.search(called) or (module in DRIVERS and there == "connect")
            )
            problem = None
            if called.endswith("add_argument"):
                problem = _option_problem(call, source)
            elif connects and not _named_connection(call, named):
                problem = 'a database connection with no name: fallback_application_name="<repo>:<script>"'
            elif (
                re.search(r"(?:^|\.)urlopen$", called)
                and len(call.args) < 3
                and not any(
                    k.arg is None or (k.arg == "timeout" and ast.unparse(k.value) != "None")
                    for k in call.keywords
                )
            ):
                problem = "urlopen with no timeout waits for good"
            if problem:
                problems.append(f"{name}:{call.lineno}: {problem}")
    problems += [
        f"{name}:{number}: --dry-run means a bare command does the real thing: only preview until"
        " --apply, or say why on its line (# acts at once: ...)"
        for name in _names(root, "*.sh")
        for number, line in enumerate(
            (root / name).read_text(encoding="utf-8").splitlines(), start=1
        )
        if SHELL_DRY_RUN.search(line) and not ACTS_AT_ONCE.search(line)
    ]
    return problems


# TestClient's own host never leaves the process; the integration servers (Postgres, Redis, Azurite,
# a fake GCS, sshd) listen on loopback
LOCAL_NAMES = {"localhost", "testserver"}
GUARD = "refuse_network_beyond_this_machine"


class LeftThisMachine(OSError):
    """A test asked for a host beyond this machine."""


def _is_local(host: object) -> bool:
    name = host.decode() if isinstance(host, bytes) else host
    if name is None:
        return True
    name = str(name).strip("[]").rstrip(".").lower()
    if name in ("", *LOCAL_NAMES) or name.endswith(".localhost") or name.startswith("/"):
        return True  # an empty host or a path is a Unix socket on this machine
    try:
        address = ipaddress.ip_address(name)
    except ValueError:
        return False
    return address.is_loopback or address.is_unspecified


def _refuse(host: object) -> None:
    if not _is_local(host):
        raise LeftThisMachine(f"tests reach no host beyond this machine: {host!r}")


def _opens_a_stream(sock: socket.socket) -> bool:
    # A UDP connect only picks a route and sends nothing; a Unix socket is this machine
    return sock.family in (socket.AF_INET, socket.AF_INET6) and sock.type == socket.SOCK_STREAM


def refuse_network_beyond_this_machine(monkeypatch: Any) -> None:  # pytest's, not imported here
    """Refuse every lookup of, or connection to, a host that is not this machine.

    A local ``.env`` names production. Three guards stop a test that forgets a mock, or wakes a
    background loop, before a connection opens: a host name at ``socket.getaddrinfo``, which
    httpx, boto3, redis-py and psycopg look names up through; a literal address at a TCP
    ``socket.socket.connect``, which asyncio and httpx's async client use; and, where psycopg is
    installed, a connection string naming a literal address, which libpq opens in C. Clients
    written in C (DuckDB, pyarrow's S3, deltalake, Spark) are outside a Python guard. Each repo's
    ``conftest.py`` calls this from an autouse fixture, defined there: a function-scoped fixture
    runs after session, module and class fixtures and after import, and a thread that outlives its
    test runs unguarded, so none of those may reach a service.
    """
    lookup, connect, connect_ex = (
        socket.getaddrinfo,
        socket.socket.connect,
        socket.socket.connect_ex,
    )

    def local_only(host: Any, *args: Any, **kwargs: Any) -> Any:
        _refuse(host)
        return lookup(host, *args, **kwargs)

    def local_connect(sock: socket.socket, address: Any) -> Any:
        if _opens_a_stream(sock):
            _refuse(address[0])
        return connect(sock, address)

    def local_connect_ex(sock: socket.socket, address: Any) -> Any:
        if _opens_a_stream(sock):
            _refuse(address[0])
        return connect_ex(sock, address)

    monkeypatch.setattr(socket, "getaddrinfo", local_only)
    monkeypatch.setattr(socket.socket, "connect", local_connect)
    monkeypatch.setattr(socket.socket, "connect_ex", local_connect_ex)
    monkeypatch.delenv("PGHOSTADDR", raising=False)
    # libpq reads PGHOST in C, past every check here
    if not all(_is_local(one) for one in os.environ.get("PGHOST", "").split(",")):
        monkeypatch.delenv("PGHOST")
    if importlib.util.find_spec("psycopg") is None:
        return
    psycopg = importlib.import_module("psycopg")
    to_dict = importlib.import_module("psycopg.conninfo").conninfo_to_dict

    def local_conninfo(real: Any) -> Any:
        def checked(cls: Any, conninfo: str = "", *args: Any, **kwargs: Any) -> Any:
            params = {**to_dict(conninfo), **kwargs}
            # libpq falls back to PGHOST and PGHOSTADDR, which a test may set after the fixture ran
            for key in ("host", "hostaddr"):
                given = params.get(key) or os.environ.get(f"PG{key.upper()}")
                for host in str(given or "").split(","):
                    _refuse(host)
            return real.__func__(cls, conninfo, *args, **kwargs)

        return classmethod(checked)

    sync_connect = local_conninfo(psycopg.Connection.connect)
    monkeypatch.setattr(psycopg.Connection, "connect", sync_connect)
    # psycopg.connect is bound to the class method when psycopg loads
    monkeypatch.setattr(psycopg, "connect", sync_connect.__get__(None, psycopg.Connection))
    monkeypatch.setattr(
        psycopg.AsyncConnection, "connect", local_conninfo(psycopg.AsyncConnection.connect)
    )


def _autouse_guard(tree: ast.Module) -> bool:
    """Whether a module holds an autouse fixture that calls the guard."""
    for fn in _functions(tree):
        autouse = any(
            isinstance(one, ast.Call)
            and any(
                k.arg == "autouse" and isinstance(k.value, ast.Constant) and k.value.value is True
                for k in one.keywords
            )
            for one in fn.decorator_list
        )
        if autouse and GUARD in _called_names(fn):
            return True
    return False


TEST_NAME = re.compile(r"(test_.*|.*_test)\.py")
# Each turns random order off
FIXED_ORDER = re.compile(r"no:randomly|randomly-dont-reorganize|randomly-seed[= ]\S")
# Loads no conftest, so no guard
NO_CONFTEST = re.compile(r"--noconftest\b")
# A folder's own pytest settings outside pyproject.toml make it pytest's rootdir
OWN_SETTINGS = {
    "pytest.ini": "",
    ".pytest.ini": "",
    "tox.ini": "[pytest]",
    "setup.cfg": "[tool:pytest]",
}


def _normalized(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _requirements(project: dict) -> set[str]:
    """Every package a ``pyproject.toml`` names: dependencies, groups and extras, normalized."""
    meta = project.get("project", {})
    listed = [
        *meta.get("dependencies", []),
        *(one for group in project.get("dependency-groups", {}).values() for one in group),
        *(one for extra in meta.get("optional-dependencies", {}).values() for one in extra),
    ]
    return {_normalized(re.split(r"[^\w.-]", one)[0]) for one in listed if isinstance(one, str)}


def _guarded_folders(root: Path) -> set[Path]:
    trees = _tracked(root, ("conftest.py", "*/conftest.py"))
    return {Path(name).parent for name, tree in trees.items() if _autouse_guard(tree)}


def suite_setup_problems(root: Path) -> list[str]:
    """Return what keeps this repo's tests from running alone and in any order.

    Every test file needs a ``conftest.py`` in its folder or one above it, up to its project's
    folder (pytest reads none beyond), defining an autouse fixture that calls the guard; and its
    project (the nearest ``pyproject.toml``, with the root's when it is a uv workspace member)
    installs pytest-randomly, with nothing turning it off. Its pytest settings fail on a warning.
    """
    named = [one for one in _names(root, *TEST_FILES) if TEST_NAME.fullmatch(Path(one).name)]
    # A script named like a test holds none; a unittest class need not be named Test*
    tests = [
        Path(name)
        for name, tree in (_tracked(root, tuple(named)) if named else {}).items()
        if any(
            isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
            and node.name.startswith("test")
            for node in ast.walk(tree)
        )
    ]
    if not tests:
        return []
    projects = {
        Path(one).parent: tomllib.loads((root / one).read_text(encoding="utf-8"))
        for one in _names(root, "pyproject.toml", "*/pyproject.toml")
    }
    top = projects.get(Path("."), {})
    members = {
        folder.relative_to(root)
        for member in top.get("tool", {}).get("uv", {}).get("workspace", {}).get("members", [])
        for folder in root.glob(member)
    }
    guarded = _guarded_folders(root)
    unguarded: dict[Path, list[Path]] = {}
    unordered: set[Path] = set()
    ran_from: set[Path] = set()
    for test in tests:
        home = next((one for one in test.parents if one in projects), None)
        if home is None:
            continue
        # pytest's rootdir for a workspace member with no pytest settings of its own is the root's
        own = projects[home].get("tool", {}).get("pytest") or any(
            (root / home / name).is_file()
            and marker in (root / home / name).read_text(encoding="utf-8")
            for name, marker in OWN_SETTINGS.items()
        )
        stop = Path() if home in members and not own and Path() in projects else home
        ran_from.add(stop)
        reach = test.parents[: test.parents.index(stop) + 1]
        if not guarded & set(reach):
            unguarded.setdefault(home, []).append(test.parent)
        packages = _requirements(projects[home]) | (
            _requirements(top) if home in members else set()
        )
        if "pytest-randomly" not in packages:
            unordered.add(home)
    # One line for a folder and everything under it in its project: a guard there covers them all
    problems = [
        f"{folder.as_posix()}: no conftest.py at or above it defines an autouse fixture that calls "
        f"{GUARD}, so its tests can reach production"
        for found in (set(unguarded[home]) for home in sorted(unguarded))
        for folder in sorted(found)
        if not found & set(folder.parents)
    ]
    problems += [
        f"{(home / 'pyproject.toml').as_posix()}: pytest-randomly isn't a dev dependency, so its tests"
        " run in one order"
        for home in sorted(unordered)
    ]
    for home, project in sorted(projects.items()):
        pytest = project.get("tool", {}).get("pytest", {})
        options = [pytest.get("addopts", ""), pytest.get("ini_options", {}).get("addopts", "")]
        flat = " ".join(" ".join(one) if isinstance(one, list) else str(one) for one in options)
        if FIXED_ORDER.search(flat):
            problems.append(
                f"{(home / 'pyproject.toml').as_posix()}: addopts turns random order off"
            )
        if NO_CONFTEST.search(flat):
            problems.append(f"{(home / 'pyproject.toml').as_posix()}: addopts loads no conftest.py")
        # pytest reads one file of settings: its own ini, else pyproject.toml, else the other two
        own_file = next(
            (
                text
                for name, marker in OWN_SETTINGS.items()
                if (name.endswith("pytest.ini") or not pytest)
                and (root / home / name).is_file()
                and marker in (text := (root / home / name).read_text(encoding="utf-8"))
            ),
            None,
        )
        filters = pytest.get("filterwarnings") or pytest.get("ini_options", {}).get(
            "filterwarnings", []
        )
        lines = filters if isinstance(filters, list) else str(filters).splitlines()
        if own_file is not None:
            lines = [line.strip().removeprefix("filterwarnings") for line in own_file.splitlines()]
        fails_on = [line.strip(" =") for line in lines]
        if home in ran_from and "error" not in fails_on:
            problems.append(
                f'{(home / "pyproject.toml").as_posix()}: no "error" in filterwarnings, so a test'
                " that warns still passes"
            )
    settings = (
        "pytest.ini",
        "*/pytest.ini",
        ".pytest.ini",
        "*/.pytest.ini",
        "tox.ini",
        "*/tox.ini",
        "setup.cfg",
        "*/setup.cfg",
    )
    workflows = ("lefthook.yml", ".github/workflows/*.yml", ".github/workflows/*.yaml")
    for name in _names(root, *settings, *workflows):
        text = _uncommented(root / name)
        if FIXED_ORDER.search(text):
            problems.append(f"{name}: turns random order off")
        if NO_CONFTEST.search(text):
            problems.append(f"{name}: loads no conftest.py, so no guard")
    return problems
