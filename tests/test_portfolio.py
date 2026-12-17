"""Synthetic fixtures only; no network, no real repositories."""
import unittest

from observstory.portfolio import run_checks
from observstory.prearchive import evaluate_prearchive


def card(name, **kw):
    base = {"name": name, "archived": False, "pushedAt": "2026-12-01T00:00:00Z", "portfolioMeta": None}
    base.update(kw)
    return base


META_OK = {"lifecycle": "active", "owner": "owner-a", "reviewBy": "2027-03-01", "successor": None}


class PortfolioChecks(unittest.TestCase):
    def rules(self, cards, **kw):
        return {(f["rule"], f["repo"]) for f in run_checks(cards, today="2026-12-17", **kw)["findings"]}

    def test_report_only_and_missing_meta(self):
        report = run_checks([card("alpha")], today="2026-12-17")
        self.assertEqual(report["phase"], "report-only")
        self.assertIn(("PF-META-MISSING", "alpha"), {(f["rule"], f["repo"]) for f in report["findings"]})
        self.assertTrue(all(f["auto_fix_safe"] is False for f in report["findings"]))

    def test_clean_repo_has_no_findings(self):
        self.assertEqual(self.rules([card("alpha", portfolioMeta=META_OK)]), set())

    def test_overdue_dangling_successor_and_archived_mismatch(self):
        meta = dict(META_OK, reviewBy="2026-01-01", successor="ghost")
        got = self.rules([card("alpha", portfolioMeta=meta, archived=True)])
        for rule in ("PF-REVIEW-OVERDUE", "PF-SUCCESSOR-DANGLING", "PF-ARCHIVED-STATE-MISMATCH"):
            self.assertIn((rule, "alpha"), got)

    def test_stale_active_prefers_substantive_date(self):
        c = card("alpha", portfolioMeta=META_OK, pushedAt="2026-12-10T00:00:00Z", lastSubstantiveAt="2026-03-01T00:00:00Z")
        self.assertIn(("PF-STALE-ACTIVE", "alpha"), self.rules([c]))

    def test_name_variants_are_heuristic_hints(self):
        report = run_checks([card("tool", portfolioMeta=META_OK), card("tool-v2", portfolioMeta=META_OK)], today="2026-12-17")
        hits = [f for f in report["findings"] if f["rule"] == "PF-NAME-VARIANT"]
        self.assertEqual(len(hits), 2)
        self.assertTrue(all(f["basis"] == "heuristic" and f["confidence"] == "low" for f in hits))

    def test_registry_fallback_and_truncation_flag(self):
        reg = {"alpha": {"lifecycle": "maintained", "owner": "o", "review_by": "2027-03-01"}}
        report = run_checks([card("alpha")], summary={"truncatedByLimit": True}, registry=reg, today="2026-12-17")
        rules = {f["rule"] for f in report["findings"]}
        self.assertIn("PF-INVENTORY-INCOMPLETE", rules)
        self.assertNotIn("PF-META-MISSING", rules)


class PreArchive(unittest.TestCase):
    CLEAR = {"open_prs": 0, "unique_branches": ["integrated"], "active_deployments": 0, "external_consumers": 0,
             "pages_enabled": False, "data_retention_concern": False, "credential_remediation_open": False, "owner": "o"}

    def test_clear_means_only_human_approval_possible(self):
        self.assertEqual(evaluate_prearchive(self.CLEAR)["decision"], "clear-for-human-approval")

    def test_unknown_and_open_pr_block(self):
        self.assertEqual(evaluate_prearchive({})["decision"], "needs-evidence")
        self.assertEqual(evaluate_prearchive(dict(self.CLEAR, open_prs=1))["decision"], "blocked")
        self.assertEqual(evaluate_prearchive(dict(self.CLEAR, pages_enabled=None))["decision"], "needs-evidence")


if __name__ == "__main__":
    unittest.main()


class InventoryCompleteness(unittest.TestCase):
    def test_incomplete_listing_and_missing_repos_reported(self):
        out = run_checks([], summary={"inventoryComplete": False, "missingFromListing": 2, "notChecked": 0}, today="2026-12-17")
        rules = {f["rule"] for f in out["findings"]}
        self.assertIn("PF-INVENTORY-INCOMPLETE", rules)
        self.assertIn("PF-INVENTORY-MISSING", rules)

    def test_complete_listing_no_inventory_findings(self):
        out = run_checks([], summary={"inventoryComplete": True, "missingFromListing": 0, "notChecked": 0}, today="2026-12-17")
        self.assertEqual(out["findings"], [])

    def test_successor_as_full_name_or_repo_id_is_not_dangling(self):
        meta = {"lifecycle": "superseded", "owner": "owner-a", "reviewBy": "2027-03-01", "successor": "owner-a/new-app"}
        cards = [card("old-app", portfolioMeta=meta), card("new-app", fullName="owner-a/new-app", repoId="R_9")]
        rules = {f["rule"] for f in run_checks(cards, today="2026-12-17")["findings"]}
        self.assertNotIn("PF-SUCCESSOR-DANGLING", rules)
        meta2 = dict(meta, successor="R_9")
        rules2 = {f["rule"] for f in run_checks([card("old-app", portfolioMeta=meta2), cards[1]], today="2026-12-17")["findings"]}
        self.assertNotIn("PF-SUCCESSOR-DANGLING", rules2)


class PrearchiveBranchClasses(unittest.TestCase):
    def test_weak_or_partial_branch_evidence_blocks(self):
        base = {"open_prs": 0, "active_deployments": 0, "external_consumers": 0, "pages_enabled": False,
                "data_retention_concern": False, "credential_remediation_open": False, "owner": "owner-a"}
        for cls in ("partially-integrated", "likely-integrated-titles-only", "likely-integrated-merged-pr"):
            self.assertEqual(evaluate_prearchive(dict(base, unique_branches=[cls]))["decision"], "blocked", cls)
        self.assertEqual(evaluate_prearchive(dict(base, unique_branches=["integrated-file-state"]))["decision"], "clear-for-human-approval")

    def test_integrated_branch_with_unknown_safety_is_not_clear(self):
        base = {"open_prs": 0, "active_deployments": 0, "external_consumers": 0, "pages_enabled": False,
                "data_retention_concern": False, "credential_remediation_open": False, "owner": "owner-a"}
        b = {"classification": "integrated-ancestry", "safe_to_propose_cleanup": False}
        self.assertEqual(evaluate_prearchive(dict(base, unique_branches=[b]))["decision"], "needs-evidence")
        b2 = dict(b, safe_to_propose_cleanup=True)
        self.assertEqual(evaluate_prearchive(dict(base, unique_branches=[b2]))["decision"], "clear-for-human-approval")

