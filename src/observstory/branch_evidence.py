"""Branch integration evidence (portfolio hygiene, REPORT-ONLY).

Classifies whether a branch's work is already on the default branch, using evidence strength in this order:
ancestry > patch equivalence (git cherry / patch-id) > identical file state > merged-PR head > title similarity.
Commit-title similarity alone NEVER marks a branch integrated or safe to clean up. Deployment references and
open-PR containment always block cleanup proposals. This module never deletes, pushes or mutates anything:
`collect_git_evidence` only runs read-only git plumbing in a local clone.
Ported from the mission-03 reference toolkit (portfolio-hygiene `branch_evidence`).
"""
import json
import subprocess
import sys

CLASSES = ["integrated-ancestry", "integrated-patch-equivalent", "integrated-file-state",
           "pending-in-open-pr", "likely-integrated-titles-only", "deployment-dependency",
           "partially-integrated", "unique-unintegrated", "insufficient-evidence"]


def _tri(v):
    return "unknown" if v is None else bool(v)


def gather_evidence(b):
    ev = {}
    ahead, mb = b.get("ahead_by"), b.get("merge_base_is_branch_head")
    if ahead is not None:
        ev["ancestry"] = ahead == 0
    elif mb is not None:
        ev["ancestry"] = bool(mb)
    else:
        ev["ancestry"] = "unknown"
    pb, pd = b.get("patch_ids_branch"), b.get("patch_ids_default")
    if pb is None or pd is None or len(pb) == 0:
        ev["patch_equivalence"] = "unknown"
    else:
        ev["patch_equivalence"] = set(pb) <= set(pd)
        ev["patch_overlap"] = len(set(pb) & set(pd)) / len(set(pb))
    ev["identical_file_state"] = _tri(b.get("files_identical_in_default"))
    prs = b.get("contained_in_open_pr")
    ev["included_in_open_pr"] = "unknown" if prs is None else len(prs) > 0
    tm, ut = b.get("title_matches_default"), b.get("unique_titles")
    if tm is None:
        ev["similar_titles"] = "unknown"
    else:
        ev["similar_titles"] = tm > 0 and (ut is None or tm >= ut)
    dr = b.get("deployment_refs")
    ev["deployment_reference"] = "unknown" if dr is None else len(dr) > 0
    heads, tip = b.get("merged_pr_heads") or [], b.get("tip_sha")
    # a merged PR only vouches for the commits it contained: the branch tip must equal the merged head when known
    ev["merged_pr_head"] = bool(heads) and (tip is None or tip in heads)
    ev["closed_pr_head"] = bool(b.get("closed_pr_heads"))
    ev["unique_unintegrated_work"] = (
        "unknown" if ev["ancestry"] == "unknown" and ev["patch_equivalence"] == "unknown"
        else (ev["ancestry"] is False and ev["patch_equivalence"] is False
              and ev["identical_file_state"] is not True and ev["included_in_open_pr"] is not True
              and not ev["merged_pr_head"]))
    return ev


def classify_branch(b):
    ev = gather_evidence(b or {})
    notes = []

    def out(cls, conf, safe_base=False):
        # safe only with strong integration evidence AND known-absent deployment refs and open PRs
        safe = (safe_base and ev["deployment_reference"] is False and ev["included_in_open_pr"] is False)
        return {"repo": (b or {}).get("repo"), "branch": (b or {}).get("branch"),
                "classification": cls, "confidence": conf, "evidence": ev,
                "notes": notes, "safe_to_propose_cleanup": bool(safe)}

    if not b:
        notes.append("empty input")
        return out("insufficient-evidence", "low")
    if ev["closed_pr_head"] and not ev["merged_pr_head"]:
        notes.append("closed (unmerged) PR head is not evidence of integration")
    if ev["deployment_reference"] is True:
        notes.append("deployment refs: %s" % ", ".join(b.get("deployment_refs")))
        return out("deployment-dependency", "high")
    if ev["included_in_open_pr"] is True:
        notes.append("contained in open PR(s): %s" % b.get("contained_in_open_pr"))
        return out("pending-in-open-pr", "high")
    if ev["ancestry"] is True:
        return out("integrated-ancestry", "high", True)
    if ev["patch_equivalence"] is True:
        return out("integrated-patch-equivalent", "high", True)
    if ev["identical_file_state"] is True:
        return out("integrated-file-state", "high", True)
    if ev.get("patch_overlap") and 0 < ev["patch_overlap"] < 1:
        notes.append("%d%% of branch patches already on default; remaining work is unique" % round(ev["patch_overlap"] * 100))
        return out("partially-integrated", "high")
    if ev["merged_pr_head"]:
        notes.append("merged PR head only (likely squash); no patch/file proof")
        return out("likely-integrated-merged-pr", "medium")
    if ev["patch_equivalence"] is False and ev["ancestry"] is False:
        if ev["similar_titles"] is True:
            notes.append("titles match default but patches differ: title match is NOT integration")
        return out("unique-unintegrated", "high" if ev["identical_file_state"] is False else "medium")
    if ev["similar_titles"] is True:
        notes.append("title match only; no patch/ancestry/file evidence")
        return out("likely-integrated-titles-only", "low")
    notes.append("missing evidence: " + ", ".join(k for k in ("ancestry", "patch_equivalence", "identical_file_state")
                                                  if ev[k] == "unknown"))
    return out("insufficient-evidence", "low")


def _git(repo, *args):
    p = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True)
    return p.returncode, p.stdout.strip()


def _ref(repo, name, remote):
    """Prefer the remote-tracking ref (fresh after a fetch, immune to unpushed local commits and tag clashes)."""
    if remote:
        candidate = "refs/remotes/%s/%s" % (remote, name)
        if _git(repo, "rev-parse", "--verify", "--quiet", candidate)[0] == 0:
            return candidate
    local = "refs/heads/%s" % name
    if _git(repo, "rev-parse", "--verify", "--quiet", local)[0] == 0:
        return local
    return None


def collect_git_evidence(repo, branch, default="main", open_pr_heads=None, deployment_refs=None, remote="origin"):
    """Read-only evidence from a local clone. Unknown stays None so the classifier can refuse to guess."""
    rec = {"repo": repo, "branch": branch, "default_branch": default,
           "contained_in_open_pr": None, "deployment_refs": deployment_refs}
    bref, dref = _ref(repo, branch, remote), _ref(repo, default, remote)
    if not bref or not dref:
        return rec  # missing branch or default => insufficient evidence
    rec["refs_used"] = [bref, dref]
    branch, default = bref, dref
    code, out = _git(repo, "rev-list", "--count", "%s..%s" % (default, branch))
    rec["ahead_by"] = int(out) if code == 0 and out.isdigit() else None
    # patch equivalence: `git cherry` marks commits whose patch-id exists upstream with '-'
    code, merges = _git(repo, "rev-list", "--merges", "--count", "%s..%s" % (default, branch))
    has_merges = code != 0 or (merges.isdigit() and int(merges) > 0)
    code, out = _git(repo, "cherry", default, branch)
    if code == 0 and not has_merges:  # merge commits can carry changes git cherry cannot see => leave unknown
        lines = [l for l in out.splitlines() if l.strip()]
        rec["patch_ids_branch"] = [l[2:] for l in lines]
        rec["patch_ids_default"] = [l[2:] for l in lines if l.startswith("-")]
    code, base = _git(repo, "merge-base", default, branch)
    if code == 0 and base:
        code, files = _git(repo, "diff", "--no-renames", "--name-only", base, branch)
        touched = [f for f in files.splitlines() if f]
        if code == 0 and touched:
            code, _ = _git(repo, "diff", "--quiet", default, branch, "--", *touched)
            rec["files_identical_in_default"] = (code == 0)
    code, branch_subjects = _git(repo, "log", "--format=%s", "%s..%s" % (default, branch))
    code2, default_subjects = _git(repo, "log", "--format=%s", "-n", "500", default)
    if code == 0 and code2 == 0:
        mine = [s for s in branch_subjects.splitlines() if s]
        theirs = set(default_subjects.splitlines())
        rec["unique_titles"] = len(mine)
        rec["title_matches_default"] = sum(1 for s in mine if s in theirs)
    if open_pr_heads is not None:
        heads_present = all(_git(repo, "cat-file", "-e", "%s^{commit}" % head)[0] == 0 for head in open_pr_heads.values())
        if heads_present:  # an unfetched PR head must not read as "not contained"
            rec["contained_in_open_pr"] = [pr for pr, head in open_pr_heads.items()
                                           if _git(repo, "merge-base", "--is-ancestor", branch, head)[0] == 0]
    return rec


def classify_branches(records):
    return [classify_branch(r) for r in records or []]


def main(argv=None):
    data = json.load(open((argv or sys.argv)[1]))
    print(json.dumps(classify_branches(data if isinstance(data, list) else [data]), indent=2))


if __name__ == "__main__":
    main()
