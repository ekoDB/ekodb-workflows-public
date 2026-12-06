#!/usr/bin/env python3
"""Scan a public repository's PR diff or committed tree for non-public ekoDB refs.

Public-safe allow-list enforcement for ekodb-workflows-public:
  - Refuses bare org-level issue references (`ekoDB#<n>`).
  - Refuses org repository references (`ekoDB/<name>`, `github.com/ekoDB/<name>`,
    `raw.githubusercontent.com/ekoDB/<name>`, `api.github.com/repos/ekoDB/<name>`)
    unless `<name>` is one of the five public repositories.
  - Excludes released CHANGELOG blocks (from the first `## [X.Y.Z]` or
    `## X.Y.Z` heading to EOF). `[Unreleased]` and header lines above the first
    release heading are still checked.

Never embeds a deny-list of private repository names.

Exit codes:
  0  clean (0 findings)
  1  findings reported
  2  usage error or unreadable repository / ref / diff (fail closed)
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys

PUBLIC_REPOS = frozenset(
    {
        "ekodb-client",
        "ekodb-client-go",
        "anndists",
        "hnswlib-rs",
        "ekodb-workflows-public",
    }
)

BARE_ORG_ISSUE_RE = re.compile(r"(?:^|[^A-Za-z0-9_/-])ekoDB#[0-9]+\b", re.IGNORECASE)
ORG_REPO_REF_RE = re.compile(
    r"(?:(?:github\.com|raw\.githubusercontent\.com)[/:]|api\.github\.com/repos/|(?:^|[^A-Za-z0-9_./-]))ekoDB/([A-Za-z0-9._-]+)",
    re.IGNORECASE,
)
RELEASED_HEADING_RE = re.compile(r"^##\s+\[?[0-9]+\.[0-9]+\.[0-9]+")
HUNK_RE = re.compile(r"^@@ -([0-9]+)(?:,([0-9]+))? \+([0-9]+)(?:,([0-9]+))? @@")


def clean_git_env() -> dict[str, str]:
    """Return environment without inherited GIT_DIR/GIT_WORK_TREE/GIT_INDEX_FILE."""
    env = os.environ.copy()
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        env.pop(key, None)
    return env


def run_git(
    repo_dir: str, args: list[str], env: dict[str, str]
) -> subprocess.CompletedProcess[bytes]:
    """Run a git command against repo_dir with isolated git env."""
    try:
        return subprocess.run(
            ["git", "-C", repo_dir, *args],
            capture_output=True,
            env=env,
            check=False,
        )
    except OSError as exc:
        raise RuntimeError(f"cannot execute git: {exc}") from exc


def validate_ref(repo_dir: str, ref: str, env: dict[str, str]) -> str:
    """Validate and resolve ref to a commit SHA, raising RuntimeError if invalid."""
    if not ref or ref.strip() != ref or ref.startswith("-"):
        raise RuntimeError(f"invalid git ref: {ref!r}")
    res = run_git(
        repo_dir,
        ["rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}"],
        env,
    )
    if res.returncode != 0:
        err = res.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"cannot resolve git ref {ref!r}: {err}")
    return res.stdout.decode("utf-8", errors="replace").strip()


def split_raw_lines(raw: bytes) -> list[str]:
    """Split raw bytes on LF only, preserving exact 1-based line numbers."""
    if not raw:
        return []
    if raw.endswith(b"\n"):
        raw = raw[:-1]
    return [
        chunk.decode("utf-8", errors="replace").rstrip("\r")
        for chunk in raw.split(b"\n")
    ]


def is_binary_blob(raw: bytes) -> bool:
    """Return True if raw contains NUL bytes in its leading 8 KiB."""
    return b"\x00" in raw[:8192]


def is_changelog_path(rel: str) -> bool:
    """Return True when rel is a CHANGELOG.md file."""
    return os.path.basename(rel).lower() == "changelog.md"


def first_released_changelog_line(lines: list[str]) -> int | None:
    """Return 1-based line number of first released heading, or None."""
    for idx, line in enumerate(lines, 1):
        if RELEASED_HEADING_RE.match(line):
            return idx
    return None


def scan_line(line: str) -> list[str]:
    """Return list of rule violation messages for one text line."""
    hits: list[str] = []
    if BARE_ORG_ISSUE_RE.search(line):
        hits.append("bare org issue reference (ekoDB#<n>)")

    for match in ORG_REPO_REF_RE.finditer(line):
        target_base = match.group(1).rstrip(".,;:)]}\"'_*")
        low_base = target_base.lower()
        for ext in (".git", ".svg", ".png"):
            if low_base.endswith(ext):
                target_base = target_base[: -len(ext)]
                low_base = target_base.lower()
                break
        if not target_base or low_base in PUBLIC_REPOS:
            continue
        msg = f"non-public org repo reference (ekoDB/{target_base})"
        if msg not in hits:
            hits.append(msg)

    return hits


def read_blob(repo_dir: str, ref: str, rel: str, env: dict[str, str]) -> bytes:
    """Read raw blob contents at ref:rel, raising RuntimeError on failure."""
    res = run_git(repo_dir, ["show", f"{ref}:{rel}"], env)
    if res.returncode != 0:
        err = res.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"cannot read {ref}:{rel}: {err}")
    return res.stdout


def scan_tree(
    repo_dir: str, ref: str, env: dict[str, str]
) -> tuple[int, int, list[tuple[str, int, list[str]]]]:
    """Scan all non-binary tracked files in the committed tree at ref."""
    ref_sha = validate_ref(repo_dir, ref, env)
    ls = run_git(repo_dir, ["ls-tree", "-r", "-z", ref_sha], env)
    if ls.returncode != 0:
        err = ls.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"cannot list tree at {ref}: {err}")

    entries = [p for p in ls.stdout.split(b"\x00") if p]
    if not entries:
        raise RuntimeError(
            f"tree at {ref} has no tracked files; refusing to report clean"
        )

    paths: list[str] = []
    for entry in entries:
        meta, _, path_bytes = entry.partition(b"\t")
        if not path_bytes:
            raise RuntimeError(f"unexpected ls-tree entry: {entry!r}")
        parts = meta.decode("utf-8", errors="replace").split()
        if len(parts) >= 2 and parts[1] == "commit":
            continue  # submodule gitlink has no blob in this repository
        paths.append(path_bytes.decode("utf-8", errors="surrogateescape"))

    if not paths:
        raise RuntimeError(
            f"tree at {ref} has no tracked blobs; refusing to report clean"
        )

    findings: list[tuple[str, int, list[str]]] = []
    scanned_files = 0
    scanned_lines = 0
    for rel in paths:
        raw = read_blob(repo_dir, ref_sha, rel, env)
        if is_binary_blob(raw):
            continue
        scanned_files += 1
        lines = split_raw_lines(raw)
        changelog = is_changelog_path(rel)
        for lineno, line in enumerate(lines, 1):
            if changelog and RELEASED_HEADING_RE.match(line):
                break
            scanned_lines += 1
            reasons = scan_line(line)
            if reasons:
                findings.append((rel, lineno, reasons))

    return scanned_files, scanned_lines, findings


def scan_diff(
    repo_dir: str, base: str, head: str, env: dict[str, str]
) -> tuple[int, int, list[tuple[str, int, list[str]]]]:
    """Scan lines added between merge-base(base, head) and head."""
    base_sha = validate_ref(repo_dir, base, env)
    head_sha = validate_ref(repo_dir, head, env)

    mb = run_git(repo_dir, ["merge-base", base_sha, head_sha], env)
    if mb.returncode != 0:
        err = mb.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"cannot find merge-base between {base} and {head}: {err}")
    merge_base = mb.stdout.decode("utf-8", errors="replace").strip()

    names_res = run_git(
        repo_dir,
        [
            "-c",
            "core.quotepath=false",
            "diff",
            "-M",
            "--ignore-submodules=all",
            "--name-only",
            "-z",
            "--diff-filter=ACMRT",
            merge_base,
            head_sha,
        ],
        env,
    )
    if names_res.returncode != 0:
        err = names_res.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"cannot list changed files: {err}")
    valid_head_paths = {
        p.decode("utf-8", errors="surrogateescape")
        for p in names_res.stdout.split(b"\x00")
        if p
    }

    diff_res = run_git(
        repo_dir,
        [
            "-c",
            "core.quotepath=false",
            "diff",
            "-M",
            "-U0",
            "--no-color",
            "--no-ext-diff",
            "--no-textconv",
            "--ignore-submodules=all",
            "--src-prefix=a/",
            "--dst-prefix=b/",
            merge_base,
            head_sha,
        ],
        env,
    )
    if diff_res.returncode != 0:
        err = diff_res.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"cannot compute diff {merge_base}..{head_sha}: {err}")

    diff_lines = split_raw_lines(diff_res.stdout)

    changelog_limits: dict[str, int | None] = {}
    binary_cache: dict[str, bool] = {}

    def get_file_meta(rel: str) -> tuple[bool, int | None]:
        if rel not in binary_cache:
            raw = read_blob(repo_dir, head_sha, rel, env)
            is_bin = is_binary_blob(raw)
            binary_cache[rel] = is_bin
            if not is_bin and is_changelog_path(rel):
                changelog_limits[rel] = first_released_changelog_line(
                    split_raw_lines(raw)
                )
            else:
                changelog_limits[rel] = None
        return binary_cache[rel], changelog_limits[rel]

    current_file: str | None = None
    skip_file = False
    remaining_old = 0
    remaining_new = 0
    new_lineno = 0
    changed_files: set[str] = set()
    scanned_lines = 0
    findings: list[tuple[str, int, list[str]]] = []

    for line in diff_lines:
        if remaining_old > 0 or remaining_new > 0:
            if line.startswith("+"):
                if not skip_file and current_file is not None:
                    is_bin, release_line = get_file_meta(current_file)
                    if not is_bin and (
                        release_line is None or new_lineno < release_line
                    ):
                        changed_files.add(current_file)
                        scanned_lines += 1
                        reasons = scan_line(line[1:])
                        if reasons:
                            findings.append((current_file, new_lineno, reasons))
                new_lineno += 1
                remaining_new -= 1
            elif line.startswith("-"):
                remaining_old -= 1
            elif line.startswith("\\"):
                continue
            else:
                raise RuntimeError(f"unexpected diff hunk line: {line!r}")
            continue

        if line.startswith("diff --git "):
            current_file = None
            skip_file = False
        elif line.startswith("+++ "):
            target = line[4:]
            if target == "/dev/null":
                current_file = None
                skip_file = True
            elif target.startswith("b/"):
                candidate = target[2:]
                if (
                    candidate.endswith("\t")
                    and candidate not in valid_head_paths
                    and candidate[:-1] in valid_head_paths
                ):
                    candidate = candidate[:-1]
                current_file = candidate
            else:
                raise RuntimeError(f"unexpected diff file header: {line!r}")
        elif line.startswith("Binary files "):
            skip_file = True
        elif line.startswith("@@ "):
            match = HUNK_RE.match(line)
            if not match:
                raise RuntimeError(f"cannot parse diff hunk header: {line!r}")
            remaining_old = int(match.group(2) or "1")
            new_lineno = int(match.group(3))
            remaining_new = int(match.group(4) or "1")

    if remaining_old != 0 or remaining_new != 0:
        raise RuntimeError("truncated diff hunk output")

    return len(changed_files), scanned_lines, findings


def parse_args(argv: list[str]) -> argparse.Namespace:
    """Parse CLI arguments, enforcing mutually exclusive mode flags."""
    parser = argparse.ArgumentParser(
        description="Check a public repository PR diff or committed tree for non-public ekoDB references."
    )
    parser.add_argument(
        "--repo-dir",
        default=".",
        help="Path to the git repository to inspect (default: current directory).",
    )
    parser.add_argument(
        "--ref",
        default=None,
        help="Committed git ref to scan (mutually exclusive with --base/--head).",
    )
    parser.add_argument(
        "--base",
        default=None,
        help="Base git ref for PR diff mode (scans lines added toward --head).",
    )
    parser.add_argument(
        "--head",
        default=None,
        help="Head git ref for PR diff mode (default: HEAD; requires --base).",
    )
    args = parser.parse_args(argv)
    if args.ref is not None and (args.base is not None or args.head is not None):
        parser.error("--ref cannot be combined with --base or --head")
    if args.head is not None and args.base is None:
        parser.error("--head requires --base")
    return args


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    try:
        args = parse_args(sys.argv[1:] if argv is None else argv)
    except SystemExit as exc:
        return 2 if exc.code != 0 else 0

    if not args.repo_dir or not os.path.isdir(args.repo_dir):
        print(
            f"public-ref-check: repository directory not found: {args.repo_dir!r}",
            file=sys.stderr,
        )
        return 2

    env = clean_git_env()
    try:
        if args.base is not None:
            head = "HEAD" if args.head is None else args.head
            file_count, line_count, findings = scan_diff(
                args.repo_dir, args.base, head, env
            )
            scope = f"{line_count} added line(s) across {file_count} changed file(s)"
        else:
            ref = "HEAD" if args.ref is None else args.ref
            file_count, line_count, findings = scan_tree(args.repo_dir, ref, env)
            scope = f"{line_count} line(s) across {file_count} file(s) at {ref}"
    except RuntimeError as exc:
        print(f"public-ref-check: {exc}", file=sys.stderr)
        return 2

    in_actions = os.environ.get("GITHUB_ACTIONS") == "true"
    for rel, lineno, reasons in findings:
        detail = "; ".join(reasons)
        print(f"{rel}:{lineno}: {detail}")
        if in_actions:
            print(f"::error file={rel},line={lineno}::{detail}")

    if findings:
        print(
            f"public-ref-check: FAIL -- {len(findings)} finding(s) across {scope}.",
            file=sys.stderr,
        )
        return 1

    print(f"public-ref-check: ok -- 0 findings across {scope}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
