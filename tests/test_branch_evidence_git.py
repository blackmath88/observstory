"""Branch integration evidence against REAL local git histories built in a temp dir (synthetic content only)."""
import os
import subprocess
import tempfile
import unittest

from observstory.branch_evidence import classify_branch, collect_git_evidence
from observstory.branch_hygiene import run_branch_checks

ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="t",
           GIT_COMMITTER_EMAIL="t@example.invalid", GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")


class GitHistories(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = self.tmp.name
        self.git("init", "-q", "-b", "main")
        self.commit("base.txt", "base\n", "initial")

    def tearDown(self):
        self.tmp.cleanup()

    def git(self, *args):
        return subprocess.run(["git", "-C", self.repo, *args], check=True, capture_output=True, text=True, env=ENV).stdout.strip()

    def commit(self, path, content, msg):
        with open(os.path.join(self.repo, path), "w") as fh:
            fh.write(content)
        self.git("add", path)
        self.git("commit", "-q", "-m", msg)

    def branch_with(self, name, changes):
        self.git("checkout", "-q", "-b", name, "main")
        for path, content, msg in changes:
            self.commit(path, content, msg)
        self.git("checkout", "-q", "main")

    def classify(self, branch, **kw):
        return classify_branch(collect_git_evidence(self.repo, branch, "main", **kw))

    def test_regular_merge_is_ancestry(self):
        self.branch_with("feat", [("a.txt", "a\n", "add a")])
        self.git("merge", "-q", "--no-ff", "-m", "merge feat", "feat")
        r = self.classify("feat", open_pr_heads={}, deployment_refs=[])
        self.assertEqual(r["classification"], "integrated-ancestry")
        self.assertTrue(r["safe_to_propose_cleanup"])

    def test_squash_merge_is_file_state(self):
        self.branch_with("feat", [("a.txt", "a\n", "add a"), ("b.txt", "b\n", "add b")])
        self.git("merge", "-q", "--squash", "feat")
        self.git("commit", "-q", "-m", "feat (#1)")
        r = self.classify("feat", open_pr_heads={}, deployment_refs=[])
        self.assertEqual(r["classification"], "integrated-file-state")

    def test_rebase_and_cherry_pick_are_patch_equivalent(self):
        self.commit("main2.txt", "m\n", "main moves")
        self.branch_with("feat", [("a.txt", "a\n", "add a")])
        sha = self.git("rev-parse", "feat")
        self.commit("main3.txt", "m3\n", "main moves again")
        self.git("cherry-pick", sha)
        self.commit("a.txt", "a changed later\n", "later edit of a")  # file state now differs, patch-id still matches
        r = self.classify("feat", open_pr_heads={}, deployment_refs=[])
        self.assertEqual(r["classification"], "integrated-patch-equivalent")

    def test_same_title_different_content_is_not_integrated(self):
        self.branch_with("feat", [("a.txt", "branch version\n", "add a")])
        self.commit("a.txt", "different main version\n", "add a")
        r = self.classify("feat", open_pr_heads={}, deployment_refs=[])
        self.assertEqual(r["classification"], "unique-unintegrated")
        self.assertFalse(r["safe_to_propose_cleanup"])
        self.assertTrue(r["evidence"]["similar_titles"])

    def test_partially_integrated(self):
        self.branch_with("feat", [("a.txt", "a\n", "add a"), ("b.txt", "b\n", "add b")])
        first = self.git("rev-list", "--reverse", "main..feat").splitlines()[0]
        self.commit("main2.txt", "m\n", "main moves")  # different parent => cherry-pick creates a new commit
        self.git("cherry-pick", first)
        r = self.classify("feat", open_pr_heads={}, deployment_refs=[])
        self.assertEqual(r["classification"], "partially-integrated")
        self.assertFalse(r["safe_to_propose_cleanup"])

    def test_unique_commits_after_merged_pr(self):
        self.branch_with("feat", [("a.txt", "a\n", "add a")])
        self.git("merge", "-q", "--no-ff", "-m", "merge feat", "feat")
        self.git("checkout", "-q", "feat")
        self.commit("c.txt", "c\n", "follow-up after merge")
        self.git("checkout", "-q", "main")
        r = self.classify("feat", open_pr_heads={}, deployment_refs=[])
        self.assertEqual(r["classification"], "unique-unintegrated")

    def test_production_branch_never_safe(self):
        self.branch_with("deploy/prod", [])
        r = self.classify("deploy/prod", open_pr_heads={}, deployment_refs=["worker:production"])
        self.assertEqual(r["classification"], "deployment-dependency")
        self.assertFalse(r["safe_to_propose_cleanup"])

    def test_branch_contained_in_open_pr(self):
        self.branch_with("part", [("a.txt", "a\n", "add a")])
        self.git("checkout", "-q", "-b", "pr-head", "part")
        self.commit("b.txt", "b\n", "more")
        self.git("checkout", "-q", "main")
        r = self.classify("part", open_pr_heads={"#7": "pr-head"}, deployment_refs=[])
        self.assertEqual(r["classification"], "pending-in-open-pr")

    def test_missing_branch_is_insufficient_evidence(self):
        r = self.classify("does-not-exist", open_pr_heads={}, deployment_refs=[])
        self.assertEqual(r["classification"], "insufficient-evidence")
        self.assertFalse(r["safe_to_propose_cleanup"])

    def test_unknown_deployment_blocks_cleanup_even_with_ancestry(self):
        self.branch_with("feat", [("a.txt", "a\n", "add a")])
        self.git("merge", "-q", "--no-ff", "-m", "merge", "feat")
        r = self.classify("feat", open_pr_heads={}, deployment_refs=None)
        self.assertEqual(r["classification"], "integrated-ancestry")
        self.assertFalse(r["safe_to_propose_cleanup"])


class ReviewRegressions(GitHistories):
    def test_unfetched_pr_head_is_unknown_not_safe(self):
        self.branch_with("feat", [("a.txt", "a\n", "add a")])
        self.git("merge", "-q", "--no-ff", "-m", "merge", "feat")
        r = self.classify("feat", open_pr_heads={"#9": "0123456789abcdef0123456789abcdef01234567"}, deployment_refs=[])
        self.assertFalse(r["safe_to_propose_cleanup"])
        self.assertEqual(r["evidence"]["included_in_open_pr"], "unknown")

    def test_rename_on_branch_checks_both_paths(self):
        self.commit("old.txt", "x\n", "add old")
        self.branch_with("feat", [])
        self.git("checkout", "-q", "feat")
        self.git("mv", "old.txt", "new.txt")
        self.git("commit", "-q", "-m", "rename")
        self.git("checkout", "-q", "main")
        self.commit("new.txt", "x\n", "add new (old still present)")
        r = self.classify("feat", open_pr_heads={}, deployment_refs=[])
        self.assertNotEqual(r["classification"], "integrated-file-state")  # old.txt still exists on main

    def test_merge_commit_on_branch_makes_patch_equivalence_unknown(self):
        self.branch_with("side", [("s.txt", "s\n", "side work")])
        self.branch_with("feat", [("a.txt", "a\n", "add a")])
        self.git("checkout", "-q", "feat")
        self.git("merge", "-q", "--no-ff", "-m", "merge side into feat", "side")
        self.git("checkout", "-q", "main")
        ev = collect_git_evidence(self.repo, "feat", "main", open_pr_heads={}, deployment_refs=[])
        self.assertNotIn("patch_ids_branch", ev)

    def test_merged_pr_head_must_match_tip(self):
        r = classify_branch({"branch": "feat", "ahead_by": 3, "merged_pr_heads": ["aaa"], "tip_sha": "bbb",
                             "patch_ids_branch": ["p"], "patch_ids_default": [], "contained_in_open_pr": [], "deployment_refs": []})
        self.assertEqual(r["classification"], "unique-unintegrated")


class BranchHygieneChecks(unittest.TestCase):
    def repo(self, **kw):
        base = {"name": "secret-client-app", "private": True, "archived": False, "default_branch": "main",
                "open_prs": [], "branches": [], "depends_on": []}
        base.update(kw)
        return base

    def rules(self, repos, **kw):
        return run_branch_checks(repos, today="2026-12-17", **kw)

    def test_private_names_redacted_by_default(self):
        out = self.rules([self.repo(default_branch="claude/tmp-123")])
        text = repr(out)
        self.assertNotIn("secret-client-app", text)
        self.assertIn("BH-TEMP-DEFAULT-BRANCH", out["counts"])

    def test_private_branch_names_redacted(self):
        br = {"branch": "client-acme-secret", "ahead_by": 3, "patch_ids_branch": ["p1"], "patch_ids_default": [],
              "files_identical_in_default": False, "contained_in_open_pr": [], "deployment_refs": []}
        out = self.rules([self.repo(branches=[br], default_branch="codex/acme-thing")])
        self.assertNotIn("acme", repr(out))

    def test_alias_is_keyed_not_plain_sha256(self):
        import hashlib
        from observstory.branch_hygiene import alias
        self.assertNotIn(hashlib.sha256(b"secret-client-app").hexdigest()[:8], alias("secret-client-app", True, True))

    def test_owner_can_disable_redaction_locally(self):
        out = self.rules([self.repo(default_branch="codex/x")], redact_private=False)
        self.assertIn("secret-client-app", repr(out))

    def test_stale_draft_and_overlapping_prs(self):
        prs = [{"number": 1, "draft": True, "created_at": "2026-10-01", "files": ["src/a.ts"]},
               {"number": 2, "draft": False, "created_at": "2026-12-10", "files": ["src/a.ts", "b"]}]
        out = self.rules([self.repo(open_prs=prs)])
        self.assertEqual(out["counts"].get("BH-STALE-DRAFT"), 1)
        self.assertEqual(out["counts"].get("BH-OVERLAPPING-PRS"), 1)

    def test_archived_and_public_to_private_references(self):
        repos = [self.repo(name="pub", private=False, depends_on=["old", "priv"]),
                 self.repo(name="old", archived=True, private=False), self.repo(name="priv")]
        out = self.rules(repos)
        self.assertEqual(out["counts"].get("BH-ARCHIVED-REFERENCE"), 1)
        self.assertEqual(out["counts"].get("BH-PUBLIC-TO-PRIVATE"), 1)
        self.assertNotIn("'priv'", repr(out))

    def test_title_only_match_reported_as_misleading_not_integrated(self):
        br = {"branch": "feat", "ahead_by": 2, "title_matches_default": 2, "unique_titles": 2,
              "contained_in_open_pr": [], "deployment_refs": []}
        out = self.rules([self.repo(branches=[br])])
        self.assertIn("BH-MISLEADING-TITLE-MATCH", out["counts"])
        self.assertNotIn("BH-INTEGRATED-BRANCH", out["counts"])

    def test_recovery_candidate_and_no_mutation_fields(self):
        br = {"branch": "feat", "ahead_by": 3, "patch_ids_branch": ["p1"], "patch_ids_default": [],
              "files_identical_in_default": False, "contained_in_open_pr": [], "deployment_refs": []}
        out = self.rules([self.repo(branches=[br])])
        self.assertIn("BH-RECOVERY-CANDIDATE", out["counts"])
        self.assertTrue(all(f["action"] == "report-only" and f["auto_fix_safe"] is False for f in out["findings"]))


if __name__ == "__main__":
    unittest.main()
