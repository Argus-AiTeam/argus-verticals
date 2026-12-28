"""Shared mechanical comparisons. A missing observation is not a contradiction."""

from __future__ import annotations

import hashlib
import json
import unicodedata


def _distinct(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key {key!r}")
        result[key] = value
    return result


def read_json(text):
    return json.loads(text, object_pairs_hook=_distinct)


def encode(data):
    return json.dumps(
        data, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    )


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def digest(data) -> str:
    return sha256(encode(data).encode("utf-8"))


def title_key(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).replace("’", "'").split()).removesuffix(".")


def historical(text: str) -> str:
    """MATH_STATE v2 normalization. Interior spaces in Lean can be significant."""
    return "\n".join(line.rstrip() for line in text.strip().splitlines())


def math_hash(claim: dict) -> str:
    # Keep the digest compatible with existing MATH_STATE claim versions.
    return digest(
        dict(
            claim_id=claim["claim_id"],
            natural_statement=historical(claim["natural_statement"]),
            formal_statement=historical(claim["formal_statement"]),
            context_hash=claim["context"]["content_hash"],
        )
    )


def status(issues: list[dict]) -> str:
    if any(i["status"] == "fail" for i in issues):
        return "fail"
    return "cannot_verify" if issues else "pass"


class Findings:
    def __init__(self):
        self.issues = []

    def wrong(self, code: str, detail: str):
        self.issues.append(dict(code=code, status="fail", detail=detail))

    def missing(self, code: str, detail: str):
        self.issues.append(dict(code=code, status="cannot_verify", detail=detail))

    def compare(self, code: str, observed, expected):
        if observed != expected:
            self.wrong(code, f"Found {observed!r}, expected {expected!r}.")

    def legacy_credit(self, statement, speaker, stance):
        """Flag possible changes to old qualifications for comparison by a reader."""
        old_speaker, old_stance = legacy_speaker(statement)
        if not old_speaker:
            return False
        if old_speaker != speaker:
            self.missing(
                "speaker", f"Review historical wording for {old_speaker!r} vs {speaker!r}."
            )
        if old_stance != stance:
            self.missing("stance", f"Review historical wording for {old_stance!r} vs {stance!r}.")
        return True

    def independent(self, creator, publisher):
        if not creator or not publisher:
            self.missing(
                "creator_unknown", "Cannot establish who created the entry or who is citing it."
            )
        elif creator == publisher:
            self.missing(
                "self_support", f"{creator} created and cited this entry in the same task."
            )

    def result(self, success: str, **fields):
        reason = " ".join(f"{i['code']}: {i['detail']}" for i in self.issues) or success
        return dict(**fields, verdict=status(self.issues), reason=reason, defects=self.issues)


def legacy_speaker(statement: str):
    """Historical prose prefixes are review hints only, never proof of a conflict."""
    text = statement.casefold()
    if text.startswith("candidate shortcut, not a manuscript assertion:"):
        return "system", "candidate"
    if text.startswith("external source, not a staged manuscript assertion:"):
        return "external", "asserted"
    return None, None
