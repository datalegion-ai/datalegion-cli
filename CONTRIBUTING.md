# Contributing

Thank you for your interest in contributing to the Data Legion CLI.

## Getting Started

1. Fork the repository
2. Clone your fork and create a new branch
3. Install dependencies: `uv sync`
4. Make your changes

## Development

```bash
uv sync                           # Install dependencies
uv run lefthook install           # Arm the git hooks (pre-commit lint)
uv run ruff check src/ tests/     # Lint
uv run ty check                   # Check types
uv run ruff format src/ tests/    # Format
uv run pytest                     # Run tests (the live ones need DATALEGION_API_KEY)
uv build                          # Build the package
```

## Pull Requests

- Keep changes focused and scoped to a single feature or fix
- Ensure linting and build pass before submitting
- Write a clear PR description explaining the change and motivation

## Code Style

- Follow existing patterns in the codebase
- Add a dependency only when the standard library or an existing one cannot do the job

## Reporting Issues

Use the [issue templates](https://github.com/datalegion-ai/datalegion-cli/issues/new/choose) to report bugs or request features.

## Security

Please see [SECURITY.md](SECURITY.md) for reporting vulnerabilities.
