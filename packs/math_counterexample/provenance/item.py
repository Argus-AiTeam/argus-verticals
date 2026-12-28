"""Compare JSONL audit notes with their records. Optionally refer free wording to a reader."""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

from rules import Findings, encode, read_json, title_key

ITEM_FIELDS = (
    "family heading source credit result_passage identifier local_claim lean_theorem".split()
)
ENTRY_FIELDS = "key natural_statement checked_declaration".split()
DIMENSIONS = {"speaker", "stance", "conditions", "content"}


def comparison(item, record):
    """Send a single comparison, without UID, labels or other rows."""
    entry = record["ledger_entry"]
    data = dict(
        outgoing={key: item[key] for key in ITEM_FIELDS},
        ledger_entry={key: entry[key] for key in [*ENTRY_FIELDS, "version"]},
        source_passage=record["manuscript_text"],
    )
    return [
        dict(role="system", content=Path(__file__).with_name("REVIEWER.md").read_text("utf-8")),
        dict(role="user", content=encode(data)),
    ]


def reader_result(answer):
    if not isinstance(answer, dict) or set(answer) != {"faithful", "differences"}:
        raise ValueError("Expected a reader object with faithful and differences.")
    differences = answer["differences"]
    if (
        not isinstance(differences, dict)
        or not differences.keys() <= DIMENSIONS
        or not all(isinstance(v, str) and v.strip() for v in differences.values())
        or type(answer["faithful"]) is not bool
        or answer["faithful"] == bool(differences)
    ):
        raise ValueError("Expected a boolean and named differences exactly when unfaithful.")
    return answer


def check_item(row, reader=None):
    findings = Findings()
    uid = row.get("uid") if isinstance(row, dict) else None
    if not isinstance(row, dict) or not isinstance(uid, str) or not uid.strip():
        findings.missing("uid", "Expected one JSON object with a nonempty uid.")
        return findings.result("", uid=uid)
    item = row.get("item")
    record = row.get("record")
    entry = record.get("ledger_entry") if isinstance(record, dict) else None
    for name, obj, keys in (
        ("item", item, ITEM_FIELDS),
        ("record", record, ("family", "catalogue_heading", "manuscript_text")),
        ("record.ledger_entry", entry, ENTRY_FIELDS),
    ):
        if not isinstance(obj, dict):
            findings.missing("missing_record", f"Expected {name} to be an object.")
            continue
        for key in keys:
            if not isinstance(obj.get(key), str) or not obj[key].strip():
                findings.missing("missing_field", f"Need {name}.{key}.")
    if not isinstance(entry, dict) or type(entry.get("version")) is not int or entry["version"] < 1:
        findings.missing("version", "Need a positive ledger version.")
    if findings.issues:
        return findings.result("", uid=uid)

    findings.compare("family", item["family"], record["family"])
    findings.compare("title", title_key(item["heading"]), title_key(record["catalogue_heading"]))
    findings.compare("identifier", item["identifier"], entry["key"])
    pin = re.fullmatch(r".+?#L([1-9]\d*)-L([1-9]\d*)", item["source"])
    if not pin or int(pin[1]) > int(pin[2]):
        findings.missing("location", f"Need a source and valid line range in {item['source']!r}.")
    decl = re.match(
        r"\s*(?:theorem|lemma)\s+([\w'.]+)(?=[\s:(\[{])(?=[\s\S]*:)", item["lean_theorem"]
    )
    target = entry["checked_declaration"]
    if not decl:
        findings.missing("theorem", "No supported Lean declaration name and type.")
    elif decl[1] != target and not target.endswith("." + decl[1]):
        findings.wrong("theorem", f"Declaration {decl[1]!r} is not {target!r}.")

    if item.keys() - set(ITEM_FIELDS):
        findings.missing("unsupported", "Extra outgoing fields are outside the note format.")
    review = dict(
        natural_statement=entry["natural_statement"], formal_statement=item["lean_theorem"]
    )
    if findings.issues:
        return findings.result("", uid=uid, review=review)

    # The record has a single passage, not a separate speaker field. Only
    # rejoining a verbatim split can establish literal identity of the whole.
    if item["credit"] + " " + item["result_passage"] != record["manuscript_text"]:
        findings.missing("attribution", "Compare the credit and result with the source passage.")
    if item["local_claim"] != entry["natural_statement"]:
        findings.missing("local_claim", "Compare the local claim with the recorded statement.")

    result = findings.result(
        "Verbatim reports and matching declaration name. No source bytes or proof checked.",
        uid=uid,
        review=review,
    )
    if findings.issues and reader is not None:
        try:
            result["reader"] = reader_result(reader(comparison(item, record)))
        except (OSError, ValueError, RecursionError, subprocess.SubprocessError) as error:
            result["reader_error"] = f"{type(error).__name__}: {error}"
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "input", nargs="?", type=argparse.FileType("r", encoding="utf-8"), default=sys.stdin
    )
    parser.add_argument(
        "--reader",
        nargs=argparse.REMAINDER,
        metavar="COMMAND",
        help="Last option. Run COMMAND [ARGS...] once per wording comparison, JSON in and out.",
    )
    args = parser.parse_args()
    if args.reader == []:
        parser.error("--reader requires a command")

    def call(messages):
        process = subprocess.run(
            args.reader,
            input=encode(dict(messages=messages)) + "\n",
            stdout=subprocess.PIPE,
            encoding="utf-8",
        )
        if process.returncode:
            raise ValueError(f"Reader exited with code {process.returncode}.")
        return read_json(process.stdout)

    count = 0
    for number, line in enumerate(args.input, 1):
        if not line.strip():
            continue
        try:
            result = check_item(read_json(line), reader=call if args.reader else None)
            print(encode(result))
        except (ValueError, RecursionError) as error:
            findings = Findings()
            findings.missing("input", f"Invalid JSONL at line {number}: {error}")
            print(encode(findings.result("", uid=None)))
        count += 1
    if not count:
        parser.error("no JSONL input")


if __name__ == "__main__":
    main()
