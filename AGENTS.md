# Working on QProbe

- Use Python 3.12 and run `uv sync --locked` from the repository root.
- Keep reusable code under `src/qprobe/` and tests under `tests/`.
- Manage dependency changes with uv and include the updated lockfile.
- Keep smoke tests local and deterministic. Record seeds when introducing randomness.
- Run `uv run --locked pytest` and `uv run --locked ruff check .` after changes.
- Keep generated experiment outputs under `results/`.
