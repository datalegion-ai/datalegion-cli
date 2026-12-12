# Vendored from the shared test conventions, v0.4.196. Do not edit: re-copy it; the upgrade sweep diffs it.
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

Standard library only, and nothing else from datalegion_shared imports this or is imported here:
a consumer's standardization caches fingerprint every shared module its code imports, so this
module must stay outside that closure. Repos that don't depend on datalegion-shared vendor a
byte-identical copy of this file; the upgrade sweep diffs the copies against this one.
"""

from __future__ import annotations

import ast
import io
import json
import re
import subprocess
import tokenize
from collections.abc import Iterator
from pathlib import Path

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
        ["git", "ls-files", *patterns], cwd=root, capture_output=True, text=True, check=True
    ).stdout.split()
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
