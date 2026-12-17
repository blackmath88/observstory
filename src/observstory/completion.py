"""agent-completion/v1: executor-agnostic completion record + independent validation.
Worker self-report is never sufficient; observed_facts must come from an
independent source (e.g. GitHub API)."""
import json
import re
import sys

SCHEMA_ID = "agent-completion/v1"
# Executor-neutral: any lowercase slug (e.g. "manual", or the name of an orchestration runtime).
EXECUTOR_KIND = re.compile(r"^[a-z0-9][a-z0-9._-]{0,40}$")
RESULTS = ("pass", "fail", "skipped")
PRODUCERS = ("worker", "independent")
INTEGRATION = ("not-integrated", "pr-open", "merged", "deployed")
REQUIRED = ("task_id", "executor", "repository", "base_revision", "intended_outcome", "observed_revision",
            "changed_files", "verification", "integration_status", "remaining_work", "evidence_refs")


def _f(rule, sev, msg):
    return {"rule_id": rule, "severity": sev, "message": msg}


def _sha_match(a, b):
    if not isinstance(a, str) or not isinstance(b, str):
        return False
    a, b = a.lower(), b.lower()
    return len(a) >= 7 and len(b) >= 7 and (a.startswith(b) or b.startswith(a))


def _structure(rec):
    out = []
    for k in REQUIRED:
        if k not in rec or rec[k] is None or rec[k] == "":
            out.append(_f("CMP-REQUIRED", "error", "missing field '%s'" % k))
    ex = rec.get("executor")
    if ex is not None:
        if not isinstance(ex, dict) or not isinstance(ex.get("kind"), str) or not EXECUTOR_KIND.match(ex["kind"]):
            out.append(_f("CMP-ENUM", "error", "executor.kind must be a lowercase slug (e.g. manual)"))
        elif not ex.get("run_id"):
            out.append(_f("CMP-REQUIRED", "warn", "executor.run_id missing"))
    if rec.get("integration_status") is not None and rec["integration_status"] not in INTEGRATION:
        out.append(_f("CMP-ENUM", "error", "integration_status invalid"))
    for k in ("changed_files", "remaining_work", "evidence_refs", "verification"):
        if rec.get(k) is not None and not isinstance(rec[k], list):
            out.append(_f("CMP-TYPE", "error", "%s must be a list" % k))
    for i, v in enumerate(rec.get("verification") or []):
        if not isinstance(v, dict):
            out.append(_f("CMP-VERIFICATION", "error", "verification[%d] not an object" % i)); continue
        if v.get("result") not in RESULTS or v.get("produced_by") not in PRODUCERS:
            out.append(_f("CMP-ENUM", "error", "verification[%d] result/produced_by invalid" % i))
        if not v.get("name") or not v.get("command_or_method"):
            out.append(_f("CMP-VERIFICATION", "error", "verification[%d] needs name and command_or_method" % i))
    if rec.get("integration_status") in ("pr-open", "merged", "deployed") and not rec.get("pr_ref"):
        out.append(_f("CMP-PR-REF", "error", "integration_status=%s requires pr_ref" % rec["integration_status"]))
    if rec.get("remaining_work") and not rec.get("owner_next_decision"):
        out.append(_f("CMP-NEXT-DECISION", "error", "remaining_work is non-empty but owner_next_decision is missing"))
    return out


def validate_completion(record, observed_facts):
    """-> {status: accepted|unverified|rejected, findings: [...]}.
    observed_facts: {repository, head_sha, pr: {state: open|merged|closed, head_sha, ref},
                     ci: {conclusion}, deployed: bool}"""
    if not isinstance(record, dict):
        return {"status": "rejected", "findings": [_f("CMP-NOT-OBJECT", "error", "record is not an object")]}
    facts = observed_facts if isinstance(observed_facts, dict) else {}
    findings = _structure(record)
    structural_bad = any(f["severity"] == "error" and f["rule_id"] in ("CMP-REQUIRED", "CMP-ENUM", "CMP-TYPE", "CMP-VERIFICATION", "CMP-PR-REF") for f in findings)
    rejected = structural_bad
    unverified = False
    pr = facts.get("pr") if isinstance(facts.get("pr"), dict) else {}
    observed_head = pr.get("head_sha") or facts.get("head_sha")

    if facts.get("repository") and record.get("repository") and facts["repository"] != record["repository"]:
        findings.append(_f("CMP-REPO-MISMATCH", "error", "claimed repository differs from observed"))
        rejected = True
    if not observed_head:
        findings.append(_f("CMP-NO-OBSERVATION", "warn", "no independently observed head sha; cannot confirm revision"))
        unverified = True
    elif not _sha_match(record.get("observed_revision"), observed_head):
        findings.append(_f("CMP-SHA-MISMATCH", "error", "claimed observed_revision %s != observed head %s"
                           % (record.get("observed_revision"), observed_head)))
        rejected = True

    status = record.get("integration_status")
    pstate = pr.get("state")
    if status in ("pr-open", "merged", "deployed") and observed_head:
        want = "open" if status == "pr-open" else "merged"
        if not pr:
            findings.append(_f("CMP-PR-UNCONFIRMED", "warn", "no observed PR facts to confirm %s" % status)); unverified = True
        elif pstate != want:
            findings.append(_f("CMP-PR-STATE-MISMATCH", "error", "claims %s but observed PR state is %r" % (status, pstate)))
            rejected = True
    if status == "deployed" and facts.get("deployed") is not True:
        findings.append(_f("CMP-DEPLOY-UNCONFIRMED", "warn", "deployment not independently observed")); unverified = True
    ci = facts.get("ci", {}).get("conclusion") if isinstance(facts.get("ci"), dict) else None
    if ci in ("failure", "failed", "cancelled", "timed_out"):
        findings.append(_f("CMP-CI-FAILED", "error", "observed CI conclusion is %s" % ci)); rejected = True

    ver = [v for v in (record.get("verification") or []) if isinstance(v, dict)]
    indep = [v for v in ver if v.get("produced_by") == "independent"]
    if any(v.get("result") == "fail" for v in indep):
        findings.append(_f("CMP-INDEPENDENT-FAIL", "error", "an independent verification failed")); rejected = True
    good = [v for v in indep if v.get("result") == "pass" and v.get("evidence_ref")]
    if not good:
        findings.append(_f("CMP-WORKER-ONLY", "warn", "no passing independent verification with evidence_ref; worker claims are unverified"))
        unverified = True

    if rejected:
        result = "rejected"
    elif unverified or any(f["severity"] == "error" for f in findings):
        result = "unverified"
    else:
        result = "accepted"
    return {"status": result, "findings": findings}
