# ekodb-workflows-public

A reusable GitHub Actions workflow for ekoDB's public repositories: when a
version cap merges to the default branch, it cuts the tag and publishes the
GitHub Release. It runs with `github.token` only and shares nothing.

It also carries `prune-pr-caches.yml`, described under
[Deleting a closed pull request's caches](#deleting-a-closed-pull-requests-caches),
and `public-ref-check.yml`, described under
[Checking pull requests for non-public references](#checking-pull-requests-for-non-public-references).

## Development formatting

Run `make bootstrap`, then `make fmt` and `make lint`. Ruff is pinned once in
`requirements-dev.txt`; `ruff.toml` defines its formatting style. CI runs
`make fmt-check` without changing files.

## What a cap is

A commit whose subject is exactly `chore(<scope>): vX.Y.Z` (scope optional,
plain version, no pre-release suffix), containing the changelog collapse of
`## [Unreleased]` into `## [X.Y.Z] - YYYY-MM-DD` and the version bump. Any
other merge is a green no-op that says so in the run summary.

The cap must reach the default branch with its subject intact, either as the
tip of the push (rebase or fast-forward) or through at most 32 two-parent merge
wrappers. Each wrapper must have the same complete file tree as its second
parent. This includes a cap PR merged into a feature PR that is then merged
into the default branch. The tag always points to the pushed default-branch
commit. Detection fetches complete ancestry and fails if ancestry is missing
or the wrapper limit is exceeded.

A changed-tree wrapper, a squash that changes the cap subject, a cap behind an
ordinary commit, or an octopus merge is a green no-op. Detection never searches
arbitrary earlier history for an old cap. Content added above a cap needs a new
cap before release.

## Calling it

With a manifest (the version is cross-checked against it):

```yaml
name: release
on:
  push:
    branches: [main]
permissions:
  contents: write
jobs:
  auto-tag:
    uses: ekoDB/ekodb-workflows-public/.github/workflows/auto-tag.yml@main
    with:
      version-command: grep -m1 '^version' path/to/Cargo.toml | cut -d'"' -f2
      changelog: path/to/CHANGELOG.md
```

Without a manifest (a Go module is versioned by its tags; the newest
changelog heading is the second source), with a command to run afterwards:

```yaml
    uses: ekoDB/ekodb-workflows-public/.github/workflows/auto-tag.yml@main
    with:
      post-tag-command: make index-release VERSION="$TAG"
```

Inputs: `version-command`, `changelog` (default `CHANGELOG.md`),
`post-tag-command` (runs with `TAG` and `VERSION` in the environment),
`default-branch` (default `main`; pass `master` where that is the default, and
trigger the caller on that branch too). Outputs: `version` and `tag`, empty
when the commit was not a cap, so a later job in the caller can gate on
`needs.auto-tag.outputs.tag != ''`. The caller must declare
`permissions: contents: write`.

## Deleting a closed pull request's caches

`prune-pr-caches.yml` deletes the Actions caches of a pull request when it
closes. Only runs of that pull request can restore them, so afterwards they
only take up the repository's cache storage until retention expires them.
Default-branch caches and those of other pull requests are never touched.

```yaml
name: prune-pr-caches
on:
  pull_request_target:
    types: [closed]
permissions: {}
jobs:
  prune:
    permissions:
      actions: write
      contents: read
    uses: ekoDB/ekodb-workflows-public/.github/workflows/prune-pr-caches.yml@main
    with:
      pr-number: ${{ github.event.pull_request.number }}
```

`pull_request_target` is what lets a Dependabot-authored pull request delete
its caches. The job runs only this repository's script and never checks out
the pull request's code.

## Checking pull requests for non-public references

`public-ref-check.yml` checks pull request additions (or the committed tree)
in public repositories against an allow-list of the five public `ekoDB`
repositories (`ekodb-client`, `ekodb-client-go`, `anndists`, `hnswlib-rs`,
`ekodb-workflows-public`). It rejects bare org-level issue references
(`ekoDB#<n>`) and references to any unlisted `ekoDB/<name>` repository
(including `github.com/ekoDB/<name>`, `raw.githubusercontent.com/ekoDB/<name>`,
and `api.github.com/repos/ekoDB/<name>`). Released `CHANGELOG.md` blocks
(`## [X.Y.Z]` or `## X.Y.Z` and below) are excluded; `[Unreleased]` and header
lines above the first release heading remain checked.

```yaml
name: public-ref-check
on:
  pull_request:
permissions:
  contents: read
jobs:
  public-ref-check:
    uses: ekoDB/ekodb-workflows-public/.github/workflows/public-ref-check.yml@main
```

Optional input: `mode` (`auto` default, `diff`, or `tree`). In `auto` mode,
pull request events inspect only lines added by the pull request, push events
inspect lines added since `before` when reachable, and other events scan the
committed tree at `HEAD`. The workflow requires only `contents: read` and
executes its pinned script from a separate checkout directory so pull request
code cannot alter the check.

## What it refuses, and what each means

| Message | Meaning |
| --- | --- |
| `not a plain X.Y.Z release version` | the manifest or changelog version carries a pre-release suffix (a pre-release in the SUBJECT never reaches this: it is not a cap, and the run is a green no-op) |
| `the commit subject names vA but the manifest or changelog says B` | the cap was not applied coherently; fix the manifest or the subject and cap again |
| `notes are still under '## [Unreleased]'` | the cap did not collapse the block |
| `no date in that shape` | the heading is not `## [X.Y.Z] - YYYY-MM-DD` as the bump writes it (a link or another date form is not accepted) |
| `block is empty` | a release carries its notes or is not cut |
| `tag ... already exists` | a released version is immutable; release the next version |
| `could not check origin ... failing closed` | the remote could not be asked; nothing is tagged on a guess |
| `does not exist in <repo>` (release job) | the tag job did not push; look there, not here |

A tag that was pushed but whose Release failed to publish is recovered by
re-running the workflow: the tag step refuses (the tag exists) and the release
step, which runs on `!cancelled()`, publishes it.

## Versioning this workflow

Callers pin `@main`, the way every caller in the organization pins its release
workflow, so a change merged here reaches every caller on its next cap. Each
release of this repository is a `chore(*): vX.Y.Z` cap tagged by this workflow
itself; the tags are the record of what changed when, and nothing pins them.

## Developing

`make bootstrap` once (PyYAML and ruff into `.venv`), then `make test` (every
`scripts/*_test.sh` and `*_test.py`) and `make lint` (shellcheck, actionlint,
ruff). Every script has a test beside it that drives every refusal, and
`scripts/public-hygiene_test.sh` fails if any `ekoDB/<name>` token in the
tree names a repository that is not public.

## Shared Python baseline

The root [`.python-version`](.python-version) is the sole default version file.
Consumers can read it directly at the same ref as the action. The setup action
uses its own bundled file, even if the consumer has a different `.python-version`.

```yaml
- uses: actions/checkout@v7
- uses: ekoDB/ekodb-workflows-public/.github/actions/setup-python@main
  id: python
# Optional compatibility job only:
# with:
#   python-version: "3.11"
```

The optional `python-version` input takes precedence through `actions/setup-python`.
Outputs `python-version` and `python-path` report the actual installed interpreter.
No additional secrets or write permissions are required. Existing compatibility
jobs may retain an explicit version rather than following the stable baseline.

For local tooling, select the installed baseline interpreter with
`make bootstrap PYTHON=python3.15`. `PYTHON` defaults to `python3`; bootstrap
refuses to install into an existing virtual environment whose Python version
differs from that selection. Use a fresh `VENV` or recreate your own environment.
The tooling pin includes PyYAML wheels compatible with the shared baseline.
