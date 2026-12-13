"""Run every check (`uv run python scripts/lint.py`)."""

import sys

from _lint import run_lint


def main() -> int:
    """Run the shared checks."""
    return run_lint("src/", vulture_whitelist=False)


if __name__ == "__main__":
    sys.exit(main())
