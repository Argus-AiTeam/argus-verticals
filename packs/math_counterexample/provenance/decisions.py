"""Attach objective results or the read-only Reviewer's own handoff to a frozen graph entry."""

from __future__ import annotations

import subprocess
import sys
from datetime import datetime, timezone

from ledger import attach, inspect, load
from rules import Findings, read_json, sha256


def accepted(row, findings):
    if row["kind"] == "reference":
        return
    kind, verdict = ("objective", "pass") if row["kind"] == "proof" else ("review", "accept")
    decisions = [v for v in row["verdicts"] if v["kind"] == kind]
    if not decisions:
        findings.missing(
            "closure", f"Need {kind} {verdict} on {row['claim_id']} {row['content_hash']}."
        )
    elif decisions[-1]["verdict"] != verdict:
        findings.wrong("closure", f"Latest {kind} outcome is {decisions[-1]['verdict']}.")
    elif kind == "review":
        reviewer = decisions[-1]["by"]
        if reviewer["agent"] != "reviewer":
            findings.missing("reviewer", "Expected a Reviewer handoff.")
        findings.independent(row["creator"], reviewer)


def review(root, key, expected, events, by):
    # Import only a matching decision, never the letter or other event payloads.
    selected = None
    with events.open("rb") as stream:
        for line in stream:
            if b"reviewer" not in line or expected.encode() not in line:
                continue
            event = read_json(line)
            if (
                event.get("type") != "handoff"
                or event.get("role") != "reviewer"
                or not event.get("task")
            ):
                continue
            for text in event["letter"].splitlines():
                if text.strip() not in (f"ACCEPT {key} {expected}", f"RETURN {key} {expected}"):
                    continue
                selected = dict(
                    kind="review",
                    verdict=text.split()[0].lower(),
                    recorded_by=by,
                    by=dict(agent="reviewer", task=event["task"]),
                    at=event["ts"],
                    event_sha256=sha256(line),
                )
    if not selected:
        raise ValueError(f"No Reviewer decision for {key} {expected} in the supplied events.")
    return attach(root, key, expected, selected)


def objective(root, key, expected, command, by):
    # The operator supplies argv on this invocation. Never execute ledger or artifact text.
    if not command:
        raise ValueError("Specify an objective command after --.")
    records, state = load(root)
    row = records[key]
    if row["content_hash"] != expected:
        raise ValueError(f"Stale hash for {key}.")
    findings = Findings()
    inspect(root, row, state, findings)
    if findings.issues:
        return findings.result("", claim_id=key)
    result = subprocess.run(command, cwd=root, stdout=sys.stderr)
    passed = result.returncode == 0
    evidence = dict(
        kind="objective",
        verdict="pass" if passed else "fail",
        by=by,
        command=command,
        exit_code=result.returncode,
        at=datetime.now(timezone.utc).isoformat(),
    )
    attached = attach(root, key, expected, evidence)
    if not passed:
        findings.wrong("objective", f"Objective command exited {result.returncode}.")
    return findings.result("Objective passed.", **attached)


def inventory(root, ids, verify):
    records, state = load(root)
    items = []
    for key in ids or list(records):
        findings = Findings()
        row = records.get(key)
        if row is None:
            findings.missing("not_registered", f"Graph node {key} has no claim record.")
        elif verify:
            try:
                inspect(root, row, state, findings)
            except (OSError, ValueError, KeyError, TypeError) as error:
                findings.missing("evidence", str(error))
        items.append(
            findings.result("Entry checked." if verify else "Registered.", claim_id=key, entry=row)
        )
    summary = Findings()
    for item in items:
        summary.issues.extend(item["defects"])
    if verify and not items:
        summary.missing("empty", "No registered claims in the proof graph.")
    return summary.result("OK", items=items)
