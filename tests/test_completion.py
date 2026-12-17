"""Synthetic fixtures only. Observed facts must come from GitHub, never from the agent's record."""
import copy
import unittest

from observstory.completion import validate_completion

RECORD = {
    "task_id": "T-0001", "executor": {"kind": "weavr", "run_id": "run-1"}, "repository": "acme/alpha",
    "base_revision": "1111111aaaa", "intended_outcome": "add docs", "observed_revision": "abcdef1234567890",
    "changed_files": ["README.md"],
    "verification": [{"name": "ci", "command_or_method": "github checks", "result": "pass",
                      "evidence_ref": "checks/1", "produced_by": "independent"}],
    "integration_status": "pr-open", "pr_ref": "acme/alpha#7", "remaining_work": [],
    "owner_next_decision": None, "evidence_refs": ["pr/7"],
}
FACTS = {"repository": "acme/alpha", "head_sha": "abcdef1234567890",
         "pr": {"state": "open", "head_sha": "abcdef1234567890", "ref": "acme/alpha#7"}, "ci": {"conclusion": "success"}}


class Completion(unittest.TestCase):
    def test_accepted(self):
        self.assertEqual(validate_completion(RECORD, FACTS)["status"], "accepted")

    def test_sha_mismatch_rejected(self):
        facts = copy.deepcopy(FACTS)
        facts["pr"]["head_sha"] = "ffffffffffff"
        self.assertEqual(validate_completion(RECORD, facts)["status"], "rejected")

    def test_worker_only_is_unverified(self):
        rec = copy.deepcopy(RECORD)
        rec["verification"][0]["produced_by"] = "worker"
        self.assertEqual(validate_completion(rec, FACTS)["status"], "unverified")

    def test_missing_observation_is_unverified_not_accepted(self):
        self.assertEqual(validate_completion(RECORD, {})["status"], "unverified")

    def test_remaining_work_needs_owner_decision(self):
        rec = copy.deepcopy(RECORD)
        rec["remaining_work"] = ["write tests"]
        result = validate_completion(rec, FACTS)
        self.assertNotEqual(result["status"], "accepted")
        self.assertIn("CMP-NEXT-DECISION", {f["rule_id"] for f in result["findings"]})


if __name__ == "__main__":
    unittest.main()
