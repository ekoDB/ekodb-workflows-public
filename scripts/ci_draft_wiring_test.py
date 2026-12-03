#!/usr/bin/env python3
"""A draft cannot allocate this repository's CI job; promotion can reach it."""

import copy
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def check_policy(doc):
    events = doc.get("on", doc.get(True))
    assert isinstance(events.get("pull_request"), dict), "Declare PR event types"
    types = events["pull_request"]["types"]
    assert set(types) == {"opened", "synchronize", "reopened", "ready_for_review"}
    for job in doc["jobs"].values():
        guard = str(job.get("if", "")).replace(" ", "")
        assert guard == "${{!github.event.pull_request.draft}}"


class DraftPolicy(unittest.TestCase):
    def setUp(self):
        self.doc = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text())

    def test_draft_and_ready_paths_are_wired(self):
        check_policy(self.doc)

    def test_missing_promotion_event_is_rejected(self):
        check_policy(self.doc)
        broken = copy.deepcopy(self.doc)
        events = broken.get("on", broken.get(True))
        events["pull_request"]["types"].remove("ready_for_review")
        with self.assertRaises(AssertionError):
            check_policy(broken)

    def test_a_new_unguarded_job_is_rejected(self):
        check_policy(self.doc)
        broken = copy.deepcopy(self.doc)
        broken["jobs"]["unguarded"] = {"runs-on": "ubuntu-latest", "steps": []}
        with self.assertRaises(AssertionError):
            check_policy(broken)


if __name__ == "__main__":
    unittest.main()
