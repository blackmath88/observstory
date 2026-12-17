"""Portfolio checks over a portfolio inventory (public/data/repos.json). REPORT-ONLY.

Reads sanitized per-repo cards (name, archived, pushedAt, lastSubstantiveAt, portfolioMeta) and an optional
registry of declared metadata. Emits `portfolio.findings/v1`. Never fails a build on findings, never writes
to GitHub, never reads file contents. Heuristic findings carry basis=heuristic and are never promoted to fact.
Rule ids are provisional (PF-*); align them with the LINT-* ids of the linting specification before use.
"""
from __future__ import annotations

import datetime as dt
import re

SCHEMA = "portfolio.findings/v1"
ACTIVE_STATES = ("incubating", "active", "maintained")
STALE_DAYS = 180
_VARIANT = re.compile(r"[-_. ]?(v\d+|copy|old|test|prototype|prototyp|backup|new|\d+)$", re.I)


def _finding(rule, repo, severity, basis, confidence, evidence, message):
    return {"id": f"{rule}:{repo}", "rule": rule, "repo": repo, "severity": severity, "basis": basis,
            "confidence": confidence, "evidence": evidence, "message": message, "executor": "script",
            "lane": "L0", "auto_fix_safe": False, "status": "open"}


def _date(value):
    if not isinstance(value, str):
        return None
    try:
        return dt.date.fromisoformat(value[:10])
    except ValueError:
        return None


def _get(meta, *keys):
    for k in keys:
        if meta.get(k) not in (None, ""):
            return meta[k]
    return None


def _meta(card, registry):
    """-> (normalized dict or None, source). Repo-declared metadata wins over registry."""
    declared = card.get("portfolioMeta")
    if isinstance(declared, dict) and any(declared.get(k) for k in ("lifecycle", "owner", "reviewBy", "successor")):
        return declared, "repo"
    entry = (registry or {}).get(card.get("name"))
    if isinstance(entry, dict):
        return entry, "registry"
    return (declared if isinstance(declared, dict) else None), ("repo" if declared else None)


def _base_name(name):
    base = name.lower()
    while True:
        new = _VARIANT.sub("", base)
        if new == base:
            return base
        base = new


def run_checks(cards, summary=None, registry=None, today=None):
    today = _date(today) or dt.date.today()
    names = {c.get("name") for c in cards if isinstance(c, dict)}
    # successors may be declared as short name, owner/name or stable repo id (inventory repoId)
    known_refs = names | {c.get(k) for c in cards if isinstance(c, dict) for k in ("fullName", "repoId") if c.get(k)}
    findings = []
    if isinstance(summary, dict) and (summary.get("truncatedByLimit") or summary.get("deferred")
                                      or summary.get("inventoryComplete") is False or summary.get("notChecked")):
        findings.append(_finding("PF-INVENTORY-INCOMPLETE", "(portfolio)", "medium", "derived", "high",
                                 [{"kind": "field", "ref": "summary.truncatedByLimit/deferred/inventoryComplete/notChecked",
                                   "value": [summary.get("truncatedByLimit"), summary.get("deferred"),
                                             summary.get("inventoryComplete"), summary.get("notChecked")]}],
                                 "inventory is capped, incomplete or has deferred repos; absence of a finding is not evidence"))
    if isinstance(summary, dict) and summary.get("missingFromListing"):
        findings.append(_finding("PF-INVENTORY-MISSING", "(portfolio)", "medium", "derived", "high",
                                 [{"kind": "field", "ref": "summary.missingFromListing", "value": summary.get("missingFromListing")}],
                                 "repos from the previous inventory were not listed (deleted, transferred or access lost); kept, not removed"))
    for card in cards:
        if not isinstance(card, dict) or not card.get("name"):
            continue
        name = card["name"]
        meta, src = _meta(card, registry)
        life = (_get(meta or {}, "lifecycle") or "").lower() or None
        owner = _get(meta or {}, "owner")
        review = _date(_get(meta or {}, "reviewBy", "review_by"))
        succ = _get(meta or {}, "successor")
        if isinstance(succ, dict):
            succ = succ.get("repo_id")
        if meta is None or not life:
            findings.append(_finding("PF-META-MISSING", name, "info", "derived", "high",
                                     [{"kind": "field", "ref": "portfolioMeta.lifecycle", "value": None}],
                                     "no declared lifecycle (project.json or registry); treat as undecided"))
        else:
            missing = [k for k, v in (("owner", owner), ("review_by", review)) if not v]
            if missing:
                findings.append(_finding("PF-META-INCOMPLETE", name, "low", "declared", "high",
                                         [{"kind": "field", "ref": "missing", "value": missing, "source": src}],
                                         "declared lifecycle but missing " + ", ".join(missing)))
            if review and review < today and life in ACTIVE_STATES:
                findings.append(_finding("PF-REVIEW-OVERDUE", name, "medium", "declared", "high",
                                         [{"kind": "field", "ref": "review_by", "value": review.isoformat()}],
                                         "review_by is in the past for a %s repo" % life))
            if life == "superseded" and not succ:
                findings.append(_finding("PF-SUPERSEDED-NO-SUCCESSOR", name, "medium", "declared", "high",
                                         [{"kind": "field", "ref": "successor", "value": None}],
                                         "lifecycle superseded but no successor named"))
            if succ and succ not in known_refs:
                findings.append(_finding("PF-SUCCESSOR-DANGLING", name, "medium", "derived", "high",
                                         [{"kind": "field", "ref": "successor", "value": succ}],
                                         "successor is not in the scanned inventory (renamed, private, or scan incomplete)"))
            if card.get("archived") and life in ACTIVE_STATES:
                findings.append(_finding("PF-ARCHIVED-STATE-MISMATCH", name, "medium", "derived", "high",
                                         [{"kind": "field", "ref": "archived", "value": True},
                                          {"kind": "field", "ref": "lifecycle", "value": life}],
                                         "repo is archived on GitHub but declared %s" % life))
            activity = _date(card.get("lastSubstantiveAt")) or _date(card.get("pushedAt"))
            if life == "active" and activity and (today - activity).days > STALE_DAYS:
                basis = "substantive" if card.get("lastSubstantiveAt") else "pushedAt"
                findings.append(_finding("PF-STALE-ACTIVE", name, "low", "heuristic", "medium" if basis == "substantive" else "low",
                                         [{"kind": "field", "ref": basis, "value": activity.isoformat()}],
                                         "declared active but no recent %s activity" % basis))
    groups = {}
    for n in names:
        if n:
            groups.setdefault(_base_name(n), []).append(n)
    for base, members in groups.items():
        if len(members) > 1 and len(base) >= 4:
            for n in sorted(members):
                findings.append(_finding("PF-NAME-VARIANT", n, "low", "heuristic", "low",
                                         [{"kind": "cluster", "ref": base, "value": sorted(members)}],
                                         "name resembles other repos; this is a hint, not a duplicate verdict"))
    findings.sort(key=lambda f: (f["rule"], f["repo"]))
    counts = {}
    for f in findings:
        counts[f["rule"]] = counts.get(f["rule"], 0) + 1
    return {"schema": SCHEMA, "phase": "report-only", "as_of": today.isoformat(),
            "repo_count": len(cards), "counts": counts, "findings": findings}
