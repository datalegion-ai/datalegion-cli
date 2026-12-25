# Contributing

Thank you for your interest in contributing to the Data Legion CLI.

## Getting Started

1. Fork the repository
1. Clone your fork and create a new branch
1. Install dependencies: `uv sync`
1. Make your changes

## Development

```bash
uv sync                           # Install dependencies
uv run lefthook install           # Arm the git hooks (pre-commit lint)
uv run python scripts/lint.py     # Lint, format and check types
uv run pytest                     # Run tests (the live ones need DATALEGION_API_KEY)
uv build                          # Build the package
```

Tests run in a random order and reach no host beyond your machine (`tests/conftest.py`). A test that calls the real API is marked `live`, which lets it through; without `DATALEGION_API_KEY` it skips.

## Pull Requests

- Keep changes focused and scoped to a single feature or fix
- Ensure linting and build pass before submitting
- Write a clear PR description explaining the change and motivation
- Start the PR title with its kind, since it becomes the changelog line and decides the next version: `fix: ...` for a fix, `feat: ...` for something new, `feat!: ...` for a change that breaks existing code, and `docs:`, `test:`, `ci:`, `build:`, `refactor:` or `chore:` for work users don't notice, which makes no release ([Conventional Commits](https://www.conventionalcommits.org/))

## Code Style

- Follow existing patterns in the codebase
- Add a dependency only when the standard library or an existing one cannot do the job

## Reporting Issues

Use the [issue templates](https://github.com/datalegion-ai/datalegion-cli/issues/new/choose) to report bugs or request features.

## Security

Please see [SECURITY.md](SECURITY.md) for reporting vulnerabilities.
