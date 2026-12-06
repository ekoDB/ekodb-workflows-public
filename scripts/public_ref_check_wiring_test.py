#!/usr/bin/env python3
"""Structural assertions on public-ref-check.yml and its caller in ci.yml.

Every public repository calls this reusable workflow on pull requests, so each
assertion pins a contract or security invariant that prevents silent breakage or
untrusted PR code from overriding the pinned check script.
"""

from __future__ import annotations

import pathlib
import sys

import yaml

DIR = pathlib.Path(__file__).resolve().parent
WF = DIR.parent / ".github" / "workflows" / "public-ref-check.yml"
CI = DIR.parent / ".github" / "workflows" / "ci.yml"
FAILURES: list[str] = []


def check(cond: bool, msg: str, detail: str = "") -> None:
    """One assertion: prints ok or FAIL, never both, and records a failure."""
    if cond:
        print(f"ok: {msg}")
    else:
        print(f"FAIL: {msg}" + (f" -- {detail}" if detail else ""))
        FAILURES.append(msg)


with open(WF, encoding="utf-8") as f:
    wf = yaml.safe_load(f)

# PyYAML reads the bare key `on` as boolean True.
on = wf.get("on", wf.get(True))
check(
    set(on) == {"workflow_call"},
    "is only reusable, with no trigger of its own",
    f"triggers are {set(on)}",
)
check(
    set(on["workflow_call"]) == {"inputs"},
    "workflow_call declares inputs only: no secrets or outputs reach the job",
    f"workflow_call keys are {sorted(on['workflow_call'])}",
)
inputs = on["workflow_call"].get("inputs", {})
check(
    set(inputs) == {"mode"},
    "declares exactly the optional mode input",
    f"inputs are {set(inputs)}",
)
check(inputs["mode"].get("required") is False, "mode is optional")
check(inputs["mode"].get("type") == "string", "mode is typed as a string")
check(inputs["mode"].get("default") == "auto", "mode defaults to auto")

check(
    wf.get("permissions") == {"contents": "read"},
    "declares only contents: read",
    str(wf.get("permissions")),
)
check("secrets." not in yaml.dump(wf), "no secret is referenced anywhere")

jobs = wf["jobs"]
check(
    set(jobs) == {"public-ref-check"},
    "has the one public-ref-check job",
    f"jobs are {set(jobs)}",
)
steps = jobs["public-ref-check"]["steps"]

checkouts = [s for s in steps if str(s.get("uses", "")).startswith("actions/checkout@")]
check(
    len(checkouts) == 2,
    "has target checkout and pinned scripts checkout",
    f"found {len(checkouts)}",
)

target_checkouts = [s for s in checkouts if not (s.get("with") or {}).get("repository")]
script_checkouts = [s for s in checkouts if (s.get("with") or {}).get("repository")]
check(len(target_checkouts) == 1, "has one caller target checkout")
check(len(script_checkouts) == 1, "has one workflow scripts checkout")

if target_checkouts:
    t_args = target_checkouts[0].get("with", {})
    check(t_args.get("path") == "target", "target checks out into target/", str(t_args))
    check(t_args.get("fetch-depth") == 0, "target fetches full history", str(t_args))
    check(
        t_args.get("persist-credentials") is False,
        "target leaves no token in the checkout",
        str(t_args),
    )
    check(
        "refs/pull/{0}/head" in str(t_args.get("ref", "")),
        "target checks out PR head ref on pull requests",
        str(t_args),
    )

if script_checkouts:
    s_args = script_checkouts[0].get("with", {})
    check(
        s_args.get("repository") == "ekoDB/ekodb-workflows-public",
        "scripts checkout reads ekoDB/ekodb-workflows-public",
        str(s_args),
    )
    check(
        s_args.get("ref") == "${{ job.workflow_sha }}",
        "scripts checkout pins to job.workflow_sha",
        str(s_args),
    )
    check(
        s_args.get("path") == ".ekodb-workflows-public",
        "scripts checkout is isolated in .ekodb-workflows-public/",
        str(s_args),
    )
    check(
        s_args.get("persist-credentials") is False,
        "scripts checkout leaves no token",
        str(s_args),
    )

idx_script = next(
    (
        i
        for i, s in enumerate(steps)
        if (s.get("with") or {}).get("repository") == "ekoDB/ekodb-workflows-public"
    ),
    None,
)
nxt = (
    steps[idx_script + 1]
    if idx_script is not None and idx_script + 1 < len(steps)
    else {}
)
check(
    (nxt.get("env") or {}).get("PIN") == "${{ job.workflow_sha }}"
    and '[ -n "$PIN" ]' in nxt.get("run", "")
    and "rev-parse HEAD" in nxt.get("run", ""),
    "asserts the scripts checkout is non-empty and at the pinned SHA",
)

runs = [s for s in steps if "run" in s]
check_steps = [s for s in runs if "public_ref_check.py" in s["run"]]
check(
    len(check_steps) == 1, "runs public_ref_check.py once", f"found {len(check_steps)}"
)
if check_steps:
    step = check_steps[0]
    check(
        "${{" not in step["run"],
        "passes values through env, never interpolated into the shell",
        step["run"],
    )
    env = step.get("env", {})
    check(env.get("MODE") == "${{ inputs.mode }}", "passes mode through env", str(env))
    check(
        env.get("PR_BASE_SHA") == "${{ github.event.pull_request.base.sha }}",
        "passes PR base SHA through env",
        str(env),
    )
    check(
        env.get("PR_HEAD_SHA") == "${{ github.event.pull_request.head.sha }}",
        "passes PR head SHA through env",
        str(env),
    )
    check("python3 -I" in step["run"], "runs python3 in isolated mode (-I)")

with open(CI, encoding="utf-8") as f:
    ci = yaml.safe_load(f)

ci_jobs = ci.get("jobs", {})
caller = ci_jobs.get("public-ref-check")
check(isinstance(caller, dict), "ci.yml wires a public-ref-check job")
if isinstance(caller, dict):
    check(
        caller.get("uses") == "./.github/workflows/public-ref-check.yml",
        "ci.yml calls the local public-ref-check.yml workflow",
        str(caller),
    )
    check(
        set(caller.get("with") or {}) <= set(inputs),
        "ci.yml passes only declared inputs",
        str(caller),
    )
    check(
        str(caller.get("if", "")).replace(" ", "")
        == "${{!github.event.pull_request.draft}}",
        "ci.yml guards public-ref-check on non-draft PRs",
        str(caller),
    )

if FAILURES:
    print(f"{len(FAILURES)} failure(s)")
    sys.exit(1)
print("all public_ref_check_wiring tests passed")
