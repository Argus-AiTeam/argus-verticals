"""Register, render, check and release claims in the math pack. Run in the project root."""

from __future__ import annotations

import argparse
import csv
import html
import io
import os
import re
import sys
import tempfile
from pathlib import Path

from decisions import accepted, inventory, objective, review
from ledger import DECLARATION, EXTERNAL, REGISTRY, actor, inspect, load, register
from rules import Findings, encode, read_json, sha256, status

# The rendered text *is* the attribution. No second manifest can vouch for altered prose.
FIELDS = (
    "claim_id",
    "statement",
    "statement_hash",
    "kind",
    "verdicts",
    "speaker",
    "stance",
    "conditions",
    "title",
    "location",
    "quote",
    "formal",
    "math_state",
    "content_hash",
    "creator",
    "created_at",
    "cited_by",
    "checks",
)
HEADERS = {".md": "# Mathematical claims", ".lean": "-- Mathematical claims"}
BODY = "\n\n-- BEGIN LEAN SOURCE\n"
ERRORS = (OSError, ValueError, KeyError, TypeError, AttributeError, csv.Error, RecursionError)


def card(row, publisher):
    key = row["claim_id"]
    source = row.get("source", {})
    if source:
        location = encode({k: v for k, v in source.items() if k not in ("title", "quote")})
    else:
        location = f"{REGISTRY} /nodes/{key}/statement revision {row['revision']}"
    checks = ["provenance: ledger identity and fields"]
    if source:
        checks.append("source bytes, title and quote")
    if "formal" in row:
        checks.append("Lean module bytes and declaration name")
    checks.append("meaning and proof unchecked by this guard")
    return dict(
        claim_id=key,
        statement=row["statement"],
        statement_hash=row["statement_hash"],
        kind=row["kind"],
        verdicts=encode(row["verdicts"]),
        speaker=row["speaker"],
        stance=row["stance"],
        conditions=encode(row["conditions"]),
        title=source.get("title", "Ledger"),
        location=location,
        quote=source.get("quote", row["statement"]),
        formal=encode(row.get("formal")),
        math_state=encode(row.get("math_state")),
        content_hash=row["content_hash"],
        creator=encode(row["creator"]),
        created_at=row["created_at"],
        cited_by=encode(publisher),
        checks=", ".join(checks),
    )


def display(field, value, ext):
    if ext == ".tsv":
        return value
    if field == "claim_id":
        return ("## " if ext == ".md" else "-- Claim ") + value
    label = field.replace("_", " ").capitalize()
    literal = encode(value) if "\r" in value or "\n" in value else value
    if ext == ".lean":
        return f"-- {label}  {literal}"
    # Fence even a quoted Markdown heading, HTML comment or embedded backtick as data.
    fence = "`"
    while fence in literal:
        fence += "`"
    return f"- **{label}** {fence} {literal} {fence}"


def render(rows, ext, publisher, body=None):
    cards = [card(row, publisher) for row in rows]
    if ext == ".tsv":
        stream = io.StringIO(newline="")
        writer = csv.DictWriter(stream, FIELDS, delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows(cards)
        return stream.getvalue()
    if ext not in HEADERS:
        raise ValueError("Use .md, .tsv or .lean.")
    header = HEADERS[ext]
    blocks = ["\n".join(display(k, c[k], ext) for k in FIELDS) for c in cards]
    result = "\n\n".join([header, *blocks])
    if ext == ".lean":
        if not body:
            raise ValueError("A Lean artifact requires a bound module.")
        return result + BODY + body
    return result + "\n"


def parse(text, ext):
    """Return visible fields, keeping the actual outgoing Lean bytes separate."""
    if ext == ".tsv":
        reader = csv.reader(io.StringIO(text, newline=""), delimiter="\t", strict=True)
        if next(reader, None) != list(FIELDS):
            raise ValueError("Missing guarded table header.")
        return [cells(values) for values in reader], None
    if ext not in HEADERS or not text.startswith(HEADERS[ext] + "\n\n"):
        raise ValueError(
            "Untracked artifact. A report, table or Lean module needs guarded claim rows."
        )
    if ext == ".lean":
        text, separator, body = text.partition(BODY)
        if not separator:
            raise ValueError("Missing Lean module boundary.")
    else:
        text, body = text.removesuffix("\n"), None
    blocks = text.split("\n\n")[1:]
    cards = []
    for block in blocks:
        lines = block.split("\n")
        current = cells(lines)
        current["claim_id"] = lines[0].removeprefix("## " if ext == ".md" else "-- Claim ")
        cards.append(current)
    return cards, body


def cells(values):
    if len(values) != len(FIELDS):
        return dict(claim_id=values[0] if values else "", field_count=len(values))
    return dict(zip(FIELDS, values, strict=True))


def review_pair(row, formal):
    return dict(
        required=True,
        claim_id=row["claim_id"],
        content_hash=row["content_hash"],
        speaker=row["speaker"],
        stance=row["stance"],
        quote=row.get("source", {}).get("quote"),
        conditions=row["conditions"],
        natural_statement=row["statement"],
        formal_statement=formal,
    )


def review_table(result):
    """Render the same review pairs for a human reading the frozen candidate."""

    def cell(value):
        return html.escape(str(value or "—")).replace("|", "&#124;").replace("\n", "<br>")

    print(f"**{result['verdict']}**  {result['reason']}")
    print(
        "\n| ID and content hash | Source quote | Speaker, stance, statement and conditions | Lean text |"
    )
    print("|---|---|---|---|")
    for item in result.get("items", []):
        pair = item["review"]
        if pair:
            claim = "\n".join(
                [pair["speaker"], pair["stance"], pair["natural_statement"], *pair["conditions"]]
            )
            print(
                "| "
                + " | ".join(
                    map(
                        cell,
                        (
                            pair["claim_id"] + "\n" + pair["content_hash"],
                            pair["quote"],
                            claim,
                            pair["formal_statement"],
                        ),
                    )
                )
                + " |"
            )
    for item in result.get("items", []):
        if item["defects"]:
            print(f"\nRow {item['row']} ({item['claim_id']}) {item['reason']}")
    for issue in result.get("defects", []):
        print(f"\n{issue['code']} {issue['detail']}")


def problem(error):
    result = Findings()
    result.missing("input", f"{type(error).__name__}: {error}")
    return result.result("")


def check(root: Path, data: bytes, ext: str, publisher: dict | None = None):
    """Check a frozen byte string. The release command writes this same string only on pass."""
    try:
        records, state = load(root)
        text = data.decode("utf-8")
        cards, body = parse(text, ext)
    except ERRORS as error:
        return problem(error)
    outer = Findings()
    if not cards:
        outer.missing("empty", "No claim rows.")
    items, rows, names = [], [], set()
    author = None
    for index, actual in enumerate(cards, 1):
        findings = Findings()
        key = actual["claim_id"]
        row = records.get(key)
        review = None
        if "field_count" in actual:
            findings.missing(
                "row_shape",
                f"Expected {len(FIELDS)} fields, found {actual['field_count']}. Check for untracked text or a missing field.",
            )
        elif row is None:
            if not records:
                findings.missing("ledger_missing", f"No records in {REGISTRY}.")
            else:
                findings.wrong("unknown_id", f"Claim ID {key!r} does not resolve in {REGISTRY}.")
        else:
            rows.append(row)
            try:
                cited = actual["cited_by"]
                if ext == ".md":
                    cited = cited.removeprefix("- **Cited by** ` ").removesuffix(" `")
                elif ext == ".lean":
                    cited = cited.removeprefix("-- Cited by  ")
                by = read_json(cited)
                if set(by) != {"agent", "task"} or not all(
                    isinstance(v, str) and v.strip() for v in by.values()
                ):
                    raise ValueError("Missing citing agent or task.")
                author = author or by
                findings.compare("cited_by", by, publisher or author)
                if publisher is not None:
                    accepted(row, findings)
                if row["speaker"] in EXTERNAL:
                    findings.independent(row["creator"], by)
                expected = card(row, by)
                for field in FIELDS[1:]:
                    findings.compare(field, actual[field], display(field, expected[field], ext))
                registered, excerpt = inspect(root, row, state, findings)
                if registered or "source" in row or row["kind"] == "research":
                    review = review_pair(row, excerpt)
                if ext == ".lean":
                    if body != registered:
                        findings.wrong(
                            "formal_binding", f"The actual module is not the one bound to {key}."
                        )
                    if row.get("formal"):
                        names.update(row["formal"]["declarations"])
            except ERRORS as error:
                findings.missing("evidence", f"{type(error).__name__}: {error}")
        items.append(
            findings.result("Mechanical checks passed.", row=index, claim_id=key, review=review)
        )

    if body is not None:
        found = DECLARATION.findall(body)
        declarations = set(found)
        if len(found) != len(re.findall(r"\b(?:theorem|lemma|axioms?|example)\b", body)):
            outer.missing(
                "unsupported_declaration",
                "Only plain named theorem and lemma declarations can be covered.",
            )
        if declarations - names:
            outer.missing(
                "unbound_declarations", f"Unbound declarations: {sorted(declarations - names)}."
            )
        if "--" in body or "/-" in body:
            outer.missing(
                "untracked_comment",
                "Use a code-only publication module. Put credit in the claim rows.",
            )
    if len(rows) == len(cards) and author and not any(i["defects"] for i in items):
        if render(rows, ext, author, body) != text:
            outer.wrong("untracked_content", "Artifact differs from the guarded rendering.")
    issues = [issue for item in items for issue in item["defects"]] + outer.issues
    return dict(
        verdict=status(issues),
        artifact_sha256=sha256(data),
        items=items,
        defects=outer.issues,
        reason="See per-row and artifact defects."
        if issues
        else "Mechanical checks passed. Review meaning separately.",
    )


def write_new(destination: Path, data: bytes):
    """Publish the complete checked bytes without overwriting a prior artifact."""
    with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as tmp:
        try:
            tmp.write(data)
            tmp.close()
            os.link(tmp.name, destination)
        finally:
            Path(tmp.name).unlink(missing_ok=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for command in ("add", "list", "verify", "review", "objective", "draft", "check", "release"):
        cmd = sub.add_parser(command)
        cmd.add_argument(
            "--root",
            type=Path,
            default=Path.cwd(),
            help="Project root for ledger and evidence paths.",
        )
        if command not in ("check", "list", "verify"):
            cmd.add_argument("--agent")
            cmd.add_argument("--task")
        if command == "add":
            cmd.add_argument("spec", help="JSON record or - for stdin")
            cmd.add_argument("--revise", action="store_true")
        elif command in ("list", "verify"):
            cmd.add_argument("ids", nargs="*")
        elif command in ("review", "objective"):
            cmd.add_argument("id")
            cmd.add_argument("hash")
            if command == "review":
                cmd.add_argument("--events", type=Path, required=True)
            else:
                cmd.add_argument("argv", nargs=argparse.REMAINDER)
        elif command == "draft":
            cmd.add_argument("ids", nargs="+")
        else:
            cmd.add_argument("artifact", type=Path)
        if command in ("draft", "release"):
            cmd.add_argument("-o", "--output", type=Path, required=True)
        if command == "check":
            cmd.add_argument(
                "--review", action="store_true", help="Display the Reviewer comparison in Markdown."
            )
    args = parser.parse_args(argv)
    try:
        by = None if args.command in ("check", "list", "verify") else actor(args.agent, args.task)
        if args.command == "add":
            raw = sys.stdin.buffer.read() if args.spec == "-" else Path(args.spec).read_bytes()
            result = register(args.root, read_json(raw), by, args.revise)
        elif args.command in ("list", "verify"):
            result = inventory(args.root, args.ids, args.command == "verify")
        elif args.command == "review":
            result = review(args.root, args.id, args.hash, args.events, by)
        elif args.command == "objective":
            command = args.argv[1:] if args.argv[:1] == ["--"] else args.argv
            result = objective(args.root, args.id, args.hash, command, by)
        elif args.command == "draft":
            records, state = load(args.root)
            rows = [records[key] for key in args.ids]
            body = None
            if args.output.suffix == ".lean":
                body, _ = inspect(args.root, rows[0], state, Findings())
            data = render(rows, args.output.suffix, by, body).encode("utf-8")
            write_new(args.output, data)
            result = dict(draft=str(args.output), reason="Draft only. Run check and release.")
        else:
            data = args.artifact.read_bytes()
            result = check(args.root, data, args.artifact.suffix, by)
            if args.command == "release" and result["verdict"] == "pass":
                if args.output.suffix != args.artifact.suffix:
                    raise ValueError("The destination must have the same artifact type.")
                write_new(args.output, data)
                result["released"] = str(args.output)
    except ERRORS as error:
        result = problem(error)
    if args.command == "check" and args.review:
        review_table(result)
    else:
        print(encode(result))
    return {"pass": 0, "fail": 1, "cannot_verify": 2}[result.get("verdict", "pass")]


if __name__ == "__main__":
    raise SystemExit(main())
