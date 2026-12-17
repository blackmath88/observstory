"""Pre-archive checklist evaluator. Never returns 'archive'; at best it clears a
repo for HUMAN approval. Missing or None evidence can never produce clearance."""
import json
import sys

UNRESOLVED_BRANCH = ("unique-unintegrated", "partially-integrated", "deployment-dependency", "pending-in-open-pr",
                     "insufficient-evidence", "likely-integrated-merged-pr", "likely-integrated-titles-only")
SAFE_BRANCH = ("integrated", "merged", "patch-equivalent", "duplicate", "empty", "obsolete",
               "default-branch", "fully-integrated")
CHECKS = ("open_prs", "unique_branches", "active_deployments", "external_consumers", "pages_enabled",
          "data_retention_concern", "credential_remediation_open", "owner_missing")
_KNOWN_KEYS = set(CHECKS) | {"owner", "branch_classifications"}


def _c(check, status, detail):
    return {"check": check, "status": status, "detail": detail}


def _count(v):
    """int count from int/list; None if unusable (bool excluded)."""
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, int):
        return v if v >= 0 else None
    if isinstance(v, (list, tuple)):
        return len(v)
    return None


def _count_check(facts, key, label):
    if key not in facts:
        return _c(key, "unknown", "no evidence for %s" % label)
    n = _count(facts[key])
    if n is None:
        return _c(key, "unknown", "%s evidence unusable (%r)" % (label, facts[key]))
    return _c(key, "fail" if n else "pass", "%d %s" % (n, label))


def _bool_check(facts, key, label):
    if key not in facts or not isinstance(facts[key], bool):
        return _c(key, "unknown", "no boolean evidence for %s" % label)
    return _c(key, "fail" if facts[key] else "pass", "%s=%s" % (label, facts[key]))


def _branches(facts):
    src = facts.get("unique_branches", facts.get("branch_classifications"))
    if src is None:
        return _c("unique_branches", "unknown", "no branch evidence classifications")
    if not isinstance(src, (list, tuple)):
        return _c("unique_branches", "unknown", "branch evidence unusable")
    unresolved, unknown = [], []
    for b in src:
        cls = b.get("classification") if isinstance(b, dict) else b
        if isinstance(b, dict) and isinstance(cls, str) and cls.startswith("integrated") and b.get("safe_to_propose_cleanup") is not True:
            unknown.append("%s (deployment/open-PR evidence unknown)" % cls)
            continue
        if isinstance(cls, str) and cls in UNRESOLVED_BRANCH:
            unresolved.append(cls)
        elif isinstance(cls, str) and (cls in SAFE_BRANCH or cls.startswith("integrated")):
            continue
        else:
            unknown.append(repr(cls))
    if unresolved:
        return _c("unique_branches", "fail", "%d unresolved branches (%s)" % (len(unresolved), ", ".join(sorted(set(unresolved)))))
    if unknown:
        return _c("unique_branches", "unknown", "unrecognised classifications: " + ", ".join(unknown))
    return _c("unique_branches", "pass", "%d branches, none unresolved" % len(src))


def _owner(facts):
    if "owner_missing" in facts:
        return _bool_check(facts, "owner_missing", "owner_missing")
    if facts.get("owner") is None:
        return _c("owner_missing", "unknown", "no owner evidence")
    o = facts["owner"]
    if isinstance(o, str) and o.strip():
        return _c("owner_missing", "pass", "owner named")
    return _c("owner_missing", "fail", "owner is empty")


def evaluate_prearchive(repo_facts):
    facts = repo_facts if isinstance(repo_facts, dict) else {}
    checks = [
        _count_check(facts, "open_prs", "open PRs"),
        _branches(facts),
        _count_check(facts, "active_deployments", "active deployments"),
        _count_check(facts, "external_consumers", "inbound references/consumers"),
        _bool_check(facts, "pages_enabled", "pages_enabled"),
        _bool_check(facts, "data_retention_concern", "data_retention_concern"),
        _bool_check(facts, "credential_remediation_open", "credential_remediation_open"),
        _owner(facts),
    ]
    for k, v in facts.items():
        if k not in _KNOWN_KEYS and v is None:
            checks.append(_c("extra:" + str(k), "unknown", "value is None"))
    statuses = {c["status"] for c in checks}
    if "fail" in statuses:
        decision = "blocked"
    elif "unknown" in statuses or not checks:
        decision = "needs-evidence"
    else:
        decision = "clear-for-human-approval"
    return {"decision": decision, "checks": checks}
