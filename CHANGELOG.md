# Changelog

All notable changes to ekodb-workflows-public are documented here. The format
is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/), and the
version lives in `version.json`.

## [0.4.1] - 2026-12-19

### Changed

- Update the shared Python baseline to 3.15.3 and check the selected runtime
  and setup outputs against the canonical version file in CI (#16).
- Group weekly GitHub Actions updates and reject mixed pins for the same action.

## [0.4.0] - 2026-12-06

### Added

- `public-ref-check.yml` and `scripts/public_ref_check.py`, a reusable pull
  request check that enforces the five-repo public allow-list (`ekodb-client`,
  `ekodb-client-go`, `anndists`, `hnswlib-rs`, `ekodb-workflows-public`) and
  rejects bare `ekoDB#<n>` references outside released `CHANGELOG.md` blocks
  (#20).

## [0.3.0] - 2026-12-04

### Added

- Publish one Python baseline file and setup action with an explicit compatibility
  override; use it in CI with compatible PyYAML tooling and selected-interpreter
  virtual environment bootstrap (#16).

### Fixed

- Defer the CI runner while a pull request is a draft and include the promotion
  event so ready pull requests still receive checks (#6).
- Add pinned Python formatting and a read-only CI check; normalize two existing
  harnesses without changing their syntax trees (#15).

## [0.2.0] - 2026-11-10

### Added

- `prune-pr-caches.yml`, a reusable workflow that deletes a pull request's
  Actions caches when it closes, so closed pull requests stop filling the
  repository's cache storage (#12).

### Fixed

- Detect final release caps through bounded chains of content-identical merge
  wrappers, including a cap PR merged into a feature PR before main. Fetch full
  ancestry and fail closed on missing history or excessive nesting (#9).

## [0.1.1] - 2026-10-08

### Fixed

- Detect a release cap at the second parent of a two-parent merge commit and
  tag the merged commit on the default branch, while retaining the direct-cap
  path and exact cap subject rule.

### Changed

- **Callers pin `@main`.** The README and the workflow header said callers pin
  a `v1` alias moved by hand after each release; every caller in the
  organization pins its release workflow at `main`, and this repository now
  says the same. No alias exists and none is moved.

## [0.1.0] - 2026-09-11

### Added

- **`auto-tag.yml`, a reusable workflow that turns a version cap merged to the default branch into a tag and a GitHub Release.** A commit whose subject is exactly `chore(<scope>): vX.Y.Z` is detected, asserted to be on the default branch, gated (plain semver; the subject's version equals the manifest's or the changelog heading's; a dated `## [X.Y.Z]` block with content; the tag absent locally and on origin, failing closed), tagged with `github.token`, and its Release published from the changelog block, idempotently. An optional `post-tag-command` runs after the Release. Inputs `version-command`, `changelog`, `post-tag-command`, `default-branch`; outputs `version` and `tag` from `detect`, empty on a non-cap merge. The scripts under `scripts/`, each with a test beside it, a public-hygiene allow-list test, and a wiring test over the workflow and this repository's own caller.
