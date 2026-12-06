#!/usr/bin/env python3
"""Tests and red controls for scripts/public_ref_check.py.

All disallowed tokens used in fixtures are constructed dynamically at runtime so
this file never commits a non-public repository token or bare org issue ref.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SUT = ROOT / "scripts" / "public_ref_check.py"

ORG = "ekoDB"
PUBLIC_NAMES = (
    "ekodb-client",
    "ekodb-client-go",
    "anndists",
    "hnswlib-rs",
    "ekodb-workflows-public",
)


def init_repo(path: Path) -> None:
    """Initialize an isolated git repo with local test identity."""
    subprocess.run(["git", "-C", str(path), "init", "-q", "-b", "main"], check=True)
    subprocess.run(
        ["git", "-C", str(path), "config", "user.email", "test@example.com"],
        check=True,
    )
    subprocess.run(
        ["git", "-C", str(path), "config", "user.name", "Test"],
        check=True,
    )


def commit_all(path: Path, message: str) -> str:
    """Stage all changes, commit, and return the commit SHA."""
    subprocess.run(["git", "-C", str(path), "add", "-A"], check=True)
    subprocess.run(
        ["git", "-C", str(path), "commit", "-q", "--allow-empty", "-m", message],
        check=True,
    )
    res = subprocess.run(
        ["git", "-C", str(path), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
    )
    return res.stdout.strip()


def run_check(
    *args: str, env_overrides: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    """Run public_ref_check.py with clean git env."""
    env = os.environ.copy()
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GITHUB_ACTIONS"):
        env.pop(key, None)
    if env_overrides:
        env.update(env_overrides)
    return subprocess.run(
        [sys.executable, str(SUT), *args],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )


class PublicRefCheckTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="public-ref-check-")
        self.addCleanup(self.tmp.cleanup)
        self.work = Path(self.tmp.name)

    def test_clean_tree_allows_public_refs_and_released_changelog(self) -> None:
        repo = self.work / "clean"
        repo.mkdir()
        init_repo(repo)
        (repo / "README.md").write_text(
            "\n".join(
                [
                    "# Public repo",
                    f"Uses {ORG}/ekodb-client and {ORG.lower()}/ekodb-client-go.",
                    f"Clone https://github.com/{ORG}/anndists.git",
                    f"Badge https://pkg.go.dev/badge/github.com/{ORG}/hnswlib-rs.svg",
                    f"Workflow {ORG}/ekodb-workflows-public/.github/workflows/ci.yml@main",
                    f"Docs: _see {ORG}/ekodb-client-go._ and `{ORG}/...`",
                    f"Package path: python/{ORG.lower()}/__init__.py",
                    f"Maven coordinate: https://img.shields.io/maven-central/v/io.{ORG.lower()}/artifact-name",
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        disallowed_repo = f"{ORG}/sample-private"
        bare_issue = f"{ORG}#123"
        (repo / "CHANGELOG.md").write_text(
            "\n".join(
                [
                    "# Changelog",
                    "",
                    "## [Unreleased]",
                    "",
                    f"- Document public link ({ORG}/ekodb-client#438).",
                    "",
                    "## [0.1.0] - 2026-10-01",
                    "",
                    f"- Historical note naming {bare_issue} and {disallowed_repo}#400.",
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        commit_all(repo, "initial clean tree")

        res = run_check("--repo-dir", str(repo), "--ref", "HEAD")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("ok -- 0 findings", res.stdout)

    def test_red_control_tree_rejects_bare_issue_and_non_public_repo_forms(
        self,
    ) -> None:
        repo = self.work / "bad-tree"
        repo.mkdir()
        init_repo(repo)
        bare_issue = f"{ORG}#999"
        non_public = "sample-private"
        (repo / "doc.md").write_text(
            "\n".join(
                [
                    f"Tracked in {bare_issue}",
                    f"Plain ref {ORG}/{non_public}#400",
                    f"URL https://github.com/{ORG.lower()}/{non_public}/issues/1",
                    f"SSH git@github.com:{ORG}/{non_public}.git",
                    f"Raw https://raw.githubusercontent.com/{ORG}/{non_public}/main/a.txt",
                    f"API https://api.github.com/repos/{ORG}/{non_public}/pulls",
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        commit_all(repo, "bad refs")

        res = run_check("--repo-dir", str(repo))
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn("doc.md:1: bare org issue reference", res.stdout)
        for lineno in range(2, 7):
            self.assertIn(
                f"doc.md:{lineno}: non-public org repo reference ({ORG}/{non_public})",
                res.stdout,
            )

    def test_pr_diff_red_control_flags_only_added_lines_outside_released_changelog(
        self,
    ) -> None:
        repo = self.work / "pr-diff"
        repo.mkdir()
        init_repo(repo)

        preexisting = f"{ORG}/legacy-private"
        bare_issue = f"{ORG}#42"
        added_private = f"{ORG}/added-private"

        (repo / "existing.md").write_text(
            f"Pre-existing ref {preexisting} on base branch.\n",
            encoding="utf-8",
        )
        (repo / "CHANGELOG.md").write_text(
            "\n".join(
                [
                    "# Changelog",
                    "",
                    "## [Unreleased]",
                    "",
                    f"- Clean entry ({ORG}/ekodb-client#1).",
                    "",
                    "## [0.2.0] - 2026-11-01",
                    "",
                    f"- Released entry ({bare_issue}).",
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        base_sha = commit_all(repo, "base commit")

        # Branch advances on main after PR forks (merge-base must isolate PR changes).
        (repo / "main-only.txt").write_text(
            f"Main added {preexisting}\n", encoding="utf-8"
        )
        main_sha = commit_all(repo, "main moved")

        subprocess.run(
            ["git", "-C", str(repo), "checkout", "-q", "-b", "pr-branch", base_sha],
            check=True,
        )

        # Clean PR: edits released block only and touches unrelated file cleanly.
        (repo / "CHANGELOG.md").write_text(
            "\n".join(
                [
                    "# Changelog",
                    "",
                    "## [Unreleased]",
                    "",
                    f"- Clean entry ({ORG}/ekodb-client#1).",
                    "",
                    "## [0.2.0] - 2026-11-01",
                    "",
                    f"- Released entry ({bare_issue}).",
                    f"- Backfilled released note ({added_private}).",
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        (repo / "notes.md").write_text(
            f"Public link {ORG}/ekodb-workflows-public\n", encoding="utf-8"
        )
        clean_pr_sha = commit_all(repo, "clean PR")

        clean_res = run_check(
            "--repo-dir", str(repo), "--base", main_sha, "--head", clean_pr_sha
        )
        self.assertEqual(clean_res.returncode, 0, clean_res.stdout + clean_res.stderr)

        # Red control 1: PR adds bare org issue ref in [Unreleased] CHANGELOG block.
        (repo / "CHANGELOG.md").write_text(
            "\n".join(
                [
                    "# Changelog",
                    "",
                    "## [Unreleased]",
                    "",
                    f"- Clean entry ({ORG}/ekodb-client#1).",
                    f"- Bad unreleased entry ({bare_issue}).",
                    "",
                    "## [0.2.0] - 2026-11-01",
                    "",
                    f"- Released entry ({bare_issue}).",
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        bad_cl_sha = commit_all(repo, "bad unreleased changelog")
        bad_cl_res = run_check(
            "--repo-dir", str(repo), "--base", main_sha, "--head", bad_cl_sha
        )
        self.assertEqual(
            bad_cl_res.returncode, 1, bad_cl_res.stdout + bad_cl_res.stderr
        )
        self.assertIn("CHANGELOG.md:6: bare org issue reference", bad_cl_res.stdout)
        self.assertNotIn("CHANGELOG.md:10:", bad_cl_res.stdout)

        # Red control 2: PR adds non-public repo ref in a source/doc file.
        (repo / "src.txt").write_text(
            f"see https://github.com/{added_private}\n", encoding="utf-8"
        )
        bad_src_sha = commit_all(repo, "bad added file")
        bad_src_res = run_check(
            "--repo-dir", str(repo), "--base", main_sha, "--head", bad_src_sha
        )
        self.assertEqual(
            bad_src_res.returncode, 1, bad_src_res.stdout + bad_src_res.stderr
        )
        self.assertIn(
            f"src.txt:1: non-public org repo reference ({added_private})",
            bad_src_res.stdout,
        )

    def test_pr_diff_handles_spaces_literal_plus_headers_and_deletions(self) -> None:
        repo = self.work / "edge-diff"
        repo.mkdir()
        init_repo(repo)
        (repo / "remove me.txt").write_text("to delete\n", encoding="utf-8")
        base_sha = commit_all(repo, "base")

        (repo / "remove me.txt").unlink()
        del_sha = commit_all(repo, "pure deletion")
        del_res = run_check(
            "--repo-dir", str(repo), "--base", base_sha, "--head", del_sha
        )
        self.assertEqual(del_res.returncode, 0, del_res.stdout + del_res.stderr)

        # File with spaces in name + literal '++ b/fake' line + diff.noprefix=true
        subprocess.run(
            ["git", "-C", str(repo), "config", "diff.noprefix", "true"], check=True
        )
        bad_token = f"{ORG}/space-private"
        (repo / "file with spaces.md").write_text(
            f"++ b/decoy.md\nref {bad_token}\n", encoding="utf-8"
        )
        (repo / "blob.bin").write_bytes(f"{bad_token}\x00binary".encode())
        head_sha = commit_all(repo, "edge additions")

        res = run_check(
            "--repo-dir",
            str(repo),
            "--base",
            base_sha,
            "--head",
            head_sha,
            env_overrides={"GITHUB_ACTIONS": "true"},
        )
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn(
            f"file with spaces.md:2: non-public org repo reference ({bad_token})",
            res.stdout,
        )
        self.assertIn(
            f"::error file=file with spaces.md,line=2::non-public org repo reference ({bad_token})",
            res.stdout,
        )
        self.assertNotIn("blob.bin", res.stdout)

    def test_unbracketed_released_changelog_heading_is_excluded(self) -> None:
        repo = self.work / "cl-unbracketed"
        repo.mkdir()
        init_repo(repo)
        bare_issue = f"{ORG}#77"
        (repo / "sub").mkdir()
        (repo / "sub" / "CHANGELOG.md").write_text(
            "\n".join(
                [
                    "## 1.0.0 - 2026-10-01",
                    "",
                    f"- Legacy note ({bare_issue})",
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        commit_all(repo, "unbracketed release heading")
        res = run_check("--repo-dir", str(repo))
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

    def test_changelog_without_release_heading_checks_all_lines_and_crlf_line_numbers(
        self,
    ) -> None:
        repo = self.work / "cl-no-release"
        repo.mkdir()
        init_repo(repo)
        (repo / "CHANGELOG.md").write_bytes(
            b"# Changelog\r\n\r\n## [Unreleased]\r\n\r\n- Clean note\r\n"
        )
        base_sha = commit_all(repo, "base")

        bad_ref = f"{ORG}/private-crlf"
        (repo / "CHANGELOG.md").write_bytes(
            b"# Changelog\r\n\r\n## [Unreleased]\r\n\r\n- Clean note\r\n"
            + f"- Added {bad_ref}\r\n".encode()
        )
        head_sha = commit_all(repo, "add unreleased bad line")
        res = run_check("--repo-dir", str(repo), "--base", base_sha, "--head", head_sha)
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn(
            f"CHANGELOG.md:6: non-public org repo reference ({bad_ref})",
            res.stdout,
        )

    def test_empty_initial_commit_tree_fails_closed_with_exit_2(self) -> None:
        repo = self.work / "empty-commit"
        repo.mkdir()
        init_repo(repo)
        commit_all(repo, "empty initial commit")
        res = run_check("--repo-dir", str(repo), "--ref", "HEAD")
        self.assertEqual(res.returncode, 2, res.stdout + res.stderr)

    def test_fails_closed_with_exit_2_on_invalid_inputs_or_unreadable_refs(
        self,
    ) -> None:
        # Missing directory
        res = run_check("--repo-dir", str(self.work / "does-not-exist"))
        self.assertEqual(res.returncode, 2)

        # Empty git repo with no commits
        empty = self.work / "empty"
        empty.mkdir()
        init_repo(empty)
        self.assertEqual(run_check("--repo-dir", str(empty)).returncode, 2)

        # Valid repo, bad refs / leading dash / conflicting flags / missing --base
        repo = self.work / "valid"
        repo.mkdir()
        init_repo(repo)
        (repo / "ok.txt").write_text("clean\n", encoding="utf-8")
        commit_all(repo, "ok")

        for bad_args in (
            ("--repo-dir", str(repo), "--ref", "nonexistent-ref"),
            ("--repo-dir", str(repo), "--ref", ""),
            ("--repo-dir", str(repo), "--ref", " main"),
            ("--repo-dir", str(repo), "--ref", "--all"),
            ("--repo-dir", str(repo), "--ref", "HEAD", "--base", "HEAD"),
            ("--repo-dir", str(repo), "--head", "HEAD"),
            ("--repo-dir", str(repo), "--base", "nonexistent", "--head", "HEAD"),
        ):
            r = run_check(*bad_args)
            self.assertEqual(
                r.returncode, 2, f"expected 2 for {bad_args}, got {r.returncode}"
            )

        # Unrelated histories (no merge-base) fails closed with exit 2
        subprocess.run(
            ["git", "-C", str(repo), "checkout", "--orphan", "orphan-branch"],
            check=True,
        )
        (repo / "orphan.txt").write_text("orphan\n", encoding="utf-8")
        orphan_sha = commit_all(repo, "orphan")
        r = run_check("--repo-dir", str(repo), "--base", "main", "--head", orphan_sha)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)

    def test_inherited_git_env_cannot_hijack_scan(self) -> None:
        clean = self.work / "clean-env"
        clean.mkdir()
        init_repo(clean)
        (clean / "ok.txt").write_text("clean\n", encoding="utf-8")
        commit_all(clean, "ok")

        bad = self.work / "bad-env"
        bad.mkdir()
        init_repo(bad)
        (bad / "bad.txt").write_text(f"{ORG}#555\n", encoding="utf-8")
        commit_all(bad, "bad")

        res = run_check(
            "--repo-dir",
            str(clean),
            env_overrides={"GIT_DIR": str(bad / ".git"), "GIT_WORK_TREE": str(bad)},
        )
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

    def test_real_repository_tree_is_clean(self) -> None:
        res = run_check("--repo-dir", str(ROOT), "--ref", "HEAD")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)


if __name__ == "__main__":
    unittest.main()
