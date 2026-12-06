## What and why

<!-- One or two sentences. Link the issue: Closes #123 -->

## Checklist

- [ ] Commits follow Conventional Commits (`feat:`, `fix:`, `docs:`, `refactor:`, `test:`).
- [ ] `uv run pytest`, `uv run ruff check .`, `uv run mypy` and `uv run lint-imports` pass.
- [ ] New public code has type hints and NumPy-style docstrings, with units.
- [ ] Tests added or updated.
- [ ] Docs updated (theory, how-to or reference), if behaviour changed.
- [ ] Structural decision? An ADR was added in `docs/adr/`.
- [ ] New or changed physics? Verification benchmarks (MMS + analytical) pass.
