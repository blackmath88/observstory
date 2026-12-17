"""Branch and PR hygiene checks over sanitized portfolio metadata. REPORT-ONLY.

Input: a list of repo records
    {name, private, archived, default_branch, depends_on: [names],
     open_prs: [{number, draft, created_at, files: [paths], head}],
     branches: [branch evidence records, see branch_evidence.collect_git_evidence / gather_evidence]}
Output: `portfolio.branch-findings/v1`. Never deletes branches, closes PRs, archives repos or calls GitHub.
Private repository names are replaced by a stable alias unless redact_private=False (local owner use only).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import os
import re
import secrets

from observstory.branch_evidence import classify_branch

SCHEMA = "portfolio.branch-findings/v1"
STALE_DRAFT_DAYS = 30
TEMP_BRANCH = re.compile(r"^(claude|codex|copilot|cursor|ccr-|tmp|temp|wip|agent)[/-]", re.I)


# Keyed aliases: an unsalted hash of a guessable repo name is reversible by dictionary. The key comes from
# OBSERVSTORY_ALIAS_KEY (keep it out of the repository) or, if unset, a random per-process key (aliases then
# differ between runs but cannot be linked back to names).
_ALIAS_KEY = (os.environ.get("OBSERVSTORY_ALIAS_KEY") or secrets.token_hex(32)).encode()


def alias(name, private, redact, kind="private"):
    if not redact or not private:
        return name
    return "%s-%s" % (kind, hmac.new(_ALIAS_KEY, str(name).encode(), hashlib.sha256).hexdigest()[:12])


def _date(value):
    try:
        return dt.date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _f(rule, repo, severity, basis, evidence, message):
    return {"rule": rule, "repo": repo, "severity": severity, "basis": basis, "evidence": evidence,
            "message": message, "auto_fix_safe": False, "action": "report-only"}


def run_branch_checks(repos, today=None, redact_private=True):
    today = _date(today) or dt.date.today()
    by_name = {r.get("name"): r for r in repos if isinstance(r, dict)}
    findings = []
    for repo in repos:
        if not isinstance(repo, dict) or not repo.get("name"):
            continue
        is_private = repo.get("private", True)
        name = alias(repo["name"], is_private, redact_private)
        hide = redact_private and is_private  # branch names / file paths of private repos can name clients or products
        default = repo.get("default_branch") or ""
        if TEMP_BRANCH.match(default):
            findings.append(_f("BH-TEMP-DEFAULT-BRANCH", name, "medium", "derived",
                               {"default_branch": alias(default, True, True, "branch") if hide else default},
                               "default branch looks like a temporary agent/experiment branch"))
        for dep in repo.get("depends_on") or []:
            target = by_name.get(dep)
            if target and target.get("archived"):
                findings.append(_f("BH-ARCHIVED-REFERENCE", name, "low", "derived",
                                   {"references": alias(dep, target.get("private", True), redact_private)},
                                   "references an archived repository"))
            if target and not repo.get("private", True) and target.get("private", True):
                findings.append(_f("BH-PUBLIC-TO-PRIVATE", name, "medium", "derived",
                                   {"references": alias(dep, True, redact_private)},
                                   "public repository references a private repository"))
        prs = repo.get("open_prs") or []
        for pr in prs:
            created = _date(pr.get("created_at"))
            if pr.get("draft") and created and (today - created).days > STALE_DRAFT_DAYS:
                findings.append(_f("BH-STALE-DRAFT", name, "low", "derived",
                                   {"pr": pr.get("number"), "age_days": (today - created).days},
                                   "draft PR older than %d days" % STALE_DRAFT_DAYS))
        for i, a in enumerate(prs):
            for b in prs[i + 1:]:
                overlap = sorted(set(a.get("files") or []) & set(b.get("files") or []))
                if overlap:
                    findings.append(_f("BH-OVERLAPPING-PRS", name, "medium", "derived",
                                       {"prs": [a.get("number"), b.get("number")], "shared_files": len(overlap)},
                                       "open PRs change the same files; review order matters"))
        for br in repo.get("branches") or []:
            c = classify_branch(br)
            bname = br.get("branch")
            ev = {"branch": alias(bname, True, True, "branch") if hide else bname,
                  "classification": c["classification"], "confidence": c["confidence"]}
            cls = c["classification"]
            if cls.startswith("integrated-"):
                findings.append(_f("BH-INTEGRATED-BRANCH", name, "info", "derived", dict(ev, safe_to_propose_cleanup=c["safe_to_propose_cleanup"]),
                                   "branch work is on the default branch (%s); cleanup may be PROPOSED to a human" % cls))
            elif cls == "likely-integrated-titles-only":
                findings.append(_f("BH-MISLEADING-TITLE-MATCH", name, "medium", "heuristic", ev,
                                   "commit titles match the default branch but no ancestry/patch/file evidence; NOT integrated"))
            elif cls == "deployment-dependency":
                findings.append(_f("BH-DEPLOYMENT-DEPENDENCY", name, "high", "derived", ev,
                                   "branch is referenced by a deployment; never clean up"))
            elif cls in ("unique-unintegrated", "partially-integrated") and not br.get("contained_in_open_pr"):
                findings.append(_f("BH-RECOVERY-CANDIDATE", name, "medium", "derived", ev,
                                   "unique unintegrated work with no open PR; candidate for recovery review"))
            elif cls == "insufficient-evidence":
                findings.append(_f("BH-INSUFFICIENT-EVIDENCE", name, "low", "derived", ev,
                                   "cannot determine integration; treat as unique until evidence exists"))
    findings.sort(key=lambda f: (f["rule"], f["repo"]))
    counts = {}
    for f in findings:
        counts[f["rule"]] = counts.get(f["rule"], 0) + 1
    return {"schema": SCHEMA, "phase": "report-only", "as_of": today.isoformat(), "redacted": redact_private,
            "counts": counts, "findings": findings}
