"""The fleet's test conventions, from the vendored conventions module.

Every test can fail, no test swallows an exception, and no two tests share a body.
``_conventions.py`` is a byte-identical copy under a header naming the release it came from;
the copy itself is checked here.
"""

import re
import tomllib
from pathlib import Path

from tests import _conventions as conventions

REPO = Path(__file__).resolve().parents[1]
VENDORED = Path(conventions.__file__)


def test_every_test_can_fail() -> None:
    assert conventions.silent_tests(REPO) == []


def test_no_test_swallows_an_exception() -> None:
    assert conventions.swallowing_tests(REPO) == []


def test_no_two_tests_share_a_body() -> None:
    assert conventions.duplicate_test_bodies(REPO) == []


def test_checks_are_set_up_as_in_every_repo() -> None:
    assert conventions.lint_setup_problems(REPO) + conventions.security_setup_problems(REPO) == []


def test_no_file_holds_one_of_our_api_keys() -> None:
    assert conventions.raw_api_keys(REPO) == []


def test_comments_are_unsigned_and_json_parses() -> None:
    assert conventions.signed_comments(REPO) + conventions.broken_json(REPO) == []


def test_the_vendored_copy_carries_the_shared_header() -> None:
    header = VENDORED.read_text().splitlines()[0]
    assert re.fullmatch(
        r"# Vendored from the shared test conventions, v\d+\.\d+\.\d+\. Do not edit: re-copy it; the upgrade sweep diffs it\.",
        header,
    ), header


def test_uv_resolves_no_release_under_a_day_old():
    """A one-day cooldown: uv resolves no release under 24 hours old."""
    uv = tomllib.loads((REPO / "pyproject.toml").read_text())["tool"]["uv"]
    assert uv["required-version"] == ">=0.11.8"  # the first uv writing the lock's relative form
    assert uv["exclude-newer"] == "1 day"
    assert 'exclude-newer-span = "P1D"' in (REPO / "uv.lock").read_text()
