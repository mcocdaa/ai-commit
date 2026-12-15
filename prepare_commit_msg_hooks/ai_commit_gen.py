"""
AI-powered Git commit message generator hook for pre-commit.

Zero external dependencies - uses only Python standard library.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import dataclass

from .util import api, config, diff_processor, git_util, gitignore


@dataclass(frozen=True)
class PreparedDiff:
    """Filtered and abbreviated staged diff context ready for API submission."""

    branch_name: str
    file_summary: str
    processed_diff: str


def prepare_diff_context() -> PreparedDiff | None:
    """Collect, filter, and abbreviate staged git changes."""
    raw_diff = git_util.get_staged_diff()
    if not raw_diff:
        config._debug("No staged changes found")
        return None

    config._debug(f"Raw diff ({len(raw_diff)} chars)")
    if len(raw_diff) < 5000:
        config._debug(f"\n=== RAW DIFF ===\n{raw_diff}\n=== END RAW DIFF ===")

    patterns = config.read_ignore_patterns()
    config._debug(f"Ignore patterns: {patterns}")

    spec = gitignore.compile_patterns(patterns)

    filtered_diff = diff_processor.filter_diff_by_ignore(raw_diff, spec)
    if not filtered_diff:
        config._debug(f"All files ignored by {config.cfg_get('ignore_file')}")
        return None

    config._debug(f"Filtered diff ({len(filtered_diff)} chars)")

    stats = git_util.get_staged_file_stats()
    file_summary = diff_processor.build_file_summary(stats, spec)

    processed_diff = diff_processor.abbreviate_diff(filtered_diff, config.cfg_get("max_diff_lines"))

    config._debug(f"Processed diff length: {len(processed_diff)}")
    if len(processed_diff) < 5000:
        config._debug(f"\n=== PROCESSED DIFF ===\n{processed_diff}\n=== END PROCESSED DIFF ===")
    if file_summary:
        config._debug(f"File summary:\n{file_summary}")

    branch_name = git_util.get_branch_name()
    return PreparedDiff(
        branch_name=branch_name,
        file_summary=file_summary,
        processed_diff=processed_diff,
    )


def generate_commit_message(*, load_cfg: bool = True) -> str | None:
    if load_cfg:
        config.load_config()

    api_key = str(config.cfg_get("api_key") or "")
    api_base_url = str(config.cfg_get("api_base_url") or "")
    if not api_key and not api.is_local_api_url(api_base_url):
        config._error(
            "API key not configured. Set AI_COMMIT_API_KEY env var or add 'api_key' to "
            ".ai-commit.json (not required for local servers such as Ollama/vLLM)."
        )
        config._error("Project config: .ai-commit.json | Global config: ~/.ai-commit.json")
        return None

    prepared = prepare_diff_context()
    if prepared is None:
        return None

    try:
        return api.call_ai_api(
            prepared.processed_diff,
            prepared.file_summary,
            branch_name=prepared.branch_name,
        )
    except Exception as exc:
        config._debug(f"AI API call failed: {exc}")
        return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="ai-commit-gen",
        description="Generate AI-powered Conventional Commits messages for pre-commit prepare-commit-msg hook",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {config.__version__}")
    parser.add_argument(
        "--stdout",
        action="store_true",
        help="Print the generated commit message to stdout without modifying COMMIT_EDITMSG",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the prepared API request JSON to stdout without calling the API or writing files",
    )
    parser.add_argument(
        "commit_msg_file",
        nargs="?",
        default="",
        help="Path to the commit message file (COMMIT_EDITMSG)",
    )
    parser.add_argument(
        "commit_source",
        nargs="?",
        default="",
        help="Commit source: message, template, merge, squash, commit, amend, or empty",
    )
    parser.add_argument(
        "commit_sha",
        nargs="?",
        default="",
        help="Commit SHA-1 (passed by git for commit/amend)",
    )
    args = parser.parse_args(argv)

    config.load_config()

    if args.dry_run:
        prepared = prepare_diff_context()
        if prepared is None:
            config._error("No staged changes to preview (or all changes ignored)")
            return 1
        endpoint, payload, _ = api.build_chat_payload(
            prepared.processed_diff,
            prepared.file_summary,
            branch_name=prepared.branch_name,
        )
        preview = {
            "endpoint": endpoint,
            "branch": prepared.branch_name,
            "file_summary": prepared.file_summary,
            "payload": payload,
        }
        print(json.dumps(preview, indent=2, ensure_ascii=False))
        return 0

    if args.stdout:
        ai_msg = generate_commit_message(load_cfg=False)
        if not ai_msg:
            config._error("AI generation failed or no staged changes")
            return 1
        print(ai_msg)
        return 0

    commit_msg_file = args.commit_msg_file
    commit_source = args.commit_source

    if not commit_msg_file:
        commit_msg_file = git_util.find_commit_msg_file()
        if not commit_msg_file:
            config._error("Usage: ai-commit-gen <commit-msg-file> [commit-source] [commit-sha]")
            config._error("Auto-detection failed - no COMMIT_EDITMSG found")
            return 1
        config._debug(f"Auto-detected commit msg file: {commit_msg_file}")
        if not commit_source:
            commit_source = git_util.detect_commit_source(commit_msg_file)

    if not os.path.isfile(commit_msg_file):
        config._error(f"Commit message file not found: {commit_msg_file}")
        return 1

    if commit_source in ("merge", "squash", "commit", "amend"):
        config._debug(f"Skipping for {commit_source} commit")
        return 0

    ai_msg = generate_commit_message(load_cfg=False)
    if not ai_msg:
        config._log("AI generation failed or no changes, proceeding without AI message")
        return 0

    try:
        with open(commit_msg_file, "r", encoding="utf-8") as f:
            existing_msg = f.read()
    except OSError:
        existing_msg = ""

    existing_msg_clean, comment_block = git_util.parse_commit_editmsg(existing_msg)

    if existing_msg_clean and commit_source == "message":
        final_msg = f"{existing_msg_clean}\n\n{ai_msg}"
        log_msg = "AI message appended after your -m message"
    elif existing_msg_clean and not commit_source:
        final_msg = f"{existing_msg_clean}\n\n{ai_msg}"
        log_msg = "AI message appended after existing message"
    else:
        final_msg = ai_msg
        log_msg = "AI message generated (edit in editor to adjust)"

    output = f"{final_msg}\n\n{comment_block}\n" if comment_block else f"{final_msg}\n"
    with open(commit_msg_file, "w", encoding="utf-8") as f:
        f.write(output)
    config._log(log_msg)

    return 0


if __name__ == "__main__":
    sys.exit(main())
