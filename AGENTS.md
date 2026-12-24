# AGENTS.md

Zero-dependency Python 3.9+ Git `prepare-commit-msg` hook and CLI (`ai-commit-gen`) for generating Conventional Commits messages via any OpenAI-compatible API.

Before cross-repo integration or release work inside a nested checkout, inspect any parent `AGENTS.md` via `git rev-parse --show-superproject-working-tree` (or ancestor directories).

## Architecture & Module Map

```
prepare_commit_msg_hooks/
├── __init__.py               # Single source of truth for __version__
├── ai_commit_gen.py          # CLI (--stdout, --dry-run, --version) & hook orchestration
└── util/
    ├── api.py                # Generic OpenAI-compatible urllib client & local-URL check
    ├── providers.py          # Vendor adapters (OpenAICompatibleProvider, DeepSeekProvider)
    ├── config.py             # Layered config (ENV > ./.ai-commit.json > ~/.ai-commit.json)
    ├── diff_processor.py     # Diff header parsing, ignore filtering, line/char budgeting
    ├── git_util.py           # Git subprocess wrappers (staged diff uses --diff-filter=ACDMR)
    └── gitignore.py          # Stdlib regex compiler for .gitignore/.opencommitignore rules
```

## Non-Negotiable Invariants

1. **Zero runtime dependencies**: Use Python 3.9+ standard library only (`json`, `urllib`, `subprocess`, `re`, `ipaddress`).
2. **Provider & transport separation**: `util/api.py` must stay generic — no vendor-specific branches (`deepseek`, etc.) and no `git_util` imports; pass `branch_name` explicitly and isolate provider quirks inside `util/providers.py`.
3. **Deleted files & local LLMs**: `git_util.get_staged_diff()` must include `D` (`--diff-filter=ACDMR`). Empty `api_key` is allowed for local/LAN servers (`api.is_local_api_url`) and omits the `Authorization` header.
4. **Hook safety vs CLI exit codes**: In Git hook mode, API/network failures degrade gracefully (`return 0`) so commits are never blocked. In `--stdout` / `--dry-run` modes, emit clean stdout, diagnostics to stderr, and return non-zero on failure.
5. **`.gitignore` fidelity**: Directory-only patterns (`dist/`) must match paths inside the directory (`dist/...`), never a regular file named `dist`; preserve leading spaces and escaped `\#`/`\!`; skip invalid regex syntax safely.
6. **Cross-platform UTF-8**: All git subprocess calls set explicit `encoding="utf-8", errors="replace"`.
7. **Single version source**: Update `__version__` only in `prepare_commit_msg_hooks/__init__.py` (`pyproject.toml` reads it dynamically; pin released tags like `rev: v1.0.4` in `.pre-commit-config.yaml`).

## Provider Quirks (`util/providers.py`)

- `OpenAICompatibleProvider` merges optional `extra_body` without injecting proprietary fields.
- `DeepSeekProvider` (selected for `api.deepseek.com` or `deepseek` models) sends `{"thinking": {"type": "enabled"|"disabled"}}` on `api.deepseek.com` (or `{"thinking": {"type": "enabled"}}` when `thinking=true` on a DeepSeek model elsewhere) and falls back to `reasoning_content` if `content` is empty.

## Verification Commands

```bash
pytest tests/ -v
ruff check .
ruff format --check .
mypy --strict prepare_commit_msg_hooks
```

Direct CLI smoke checks:

```bash
python -m prepare_commit_msg_hooks.ai_commit_gen --version
python -m prepare_commit_msg_hooks.ai_commit_gen --dry-run
```
