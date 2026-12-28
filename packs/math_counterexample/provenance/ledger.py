"""Versioned publication metadata beside MATH_STATE, also usable by the standalone pack."""

from __future__ import annotations

import os
import re
import sys
import tempfile
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path

from rules import (
    Findings,
    digest,
    historical,
    math_hash,
    read_json,
    sha256,
    title_key,
)

# Reuse the installed pack's existing proof DAG. Keep unrelated routes and fields.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from proof_graph import GRAPH_RELPATH

REGISTRY = "/".join(GRAPH_RELPATH)
STATE = "research/MATH_STATE.json"
EXTERNAL = {"document", "external"}
STANCES = {"asserted", "quoted", "candidate", "refuted_attempt"}
DECLARATION = re.compile(r"^[ \t]*(?:theorem|lemma)[ \t]+([^\s:({\[]+)", re.M)
IDENTIFIER = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.'-]*")


def actor(agent: str | None, task: str | None) -> dict:
    # packages/core/src/flow.ts author() supplies this to the role's process.
    host = re.fullmatch(r"([a-z]+)\.([^@]+)@argus\.local", os.getenv("GIT_AUTHOR_EMAIL", ""))
    if host:
        if (agent and agent != host[1]) or (task and task != host[2]):
            raise ValueError("The supplied agent/task differs from the Argus environment.")
        agent, task = host.groups()
    if not all(isinstance(s, str) and re.fullmatch(r"[^\s`]+", s) for s in (agent, task)):
        raise ValueError("Need --agent and --task outside an Argus task.")
    return dict(agent=agent, task=task)


def project_file(root: Path, name: str) -> Path:
    if not isinstance(name, str) or not name or Path(name).is_absolute():
        raise ValueError(f"Need a project-relative file path, got {name!r}.")
    path = (root / name).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError(f"{name} is outside the project.")
    return path


def string(data, key):
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Need nonempty text in {key}.")
    return value


def latest(rows, key, target):
    candidates = [r for r in rows if r[key] == target]
    if not candidates:
        raise ValueError(f"No {key} {target!r} in {STATE}.")
    if any(type(r["version"]) is not int or r["version"] < 1 for r in candidates):
        raise ValueError(f"Invalid version for {target}.")
    if len({r["version"] for r in candidates}) != len(candidates):
        raise ValueError(f"Ambiguous version for {target}.")
    return max(candidates, key=lambda r: r["version"])


def state_claim(state: dict, key: str):
    """Resolve only the current statement, context and evidence about that exact subject."""
    claim = latest(state["claims"], "claim_id", key)
    context = claim["context"]
    ctx = latest(state["contexts"], "context_id", context["subject_id"])
    ctx_hash = digest(
        dict(
            context_id=ctx["context_id"],
            statement=historical(ctx["statement"]),
            definitions={k: historical(v) for k, v in ctx["definitions"].items()},
        )
    )
    if (
        context["kind"] != "context"
        or context["content_hash"] != ctx_hash
        or ctx["content_hash"] != ctx_hash
    ):
        raise ValueError(f"Superseded or changed context for {key}.")
    if math_hash(claim) != claim["content_hash"]:
        raise ValueError(f"Invalid MATH_STATE content hash for {key}.")
    subject = dict(kind="claim", subject_id=key, content_hash=claim["content_hash"])
    evidence = [
        {k: row[k] for k in ("evidence_id", "tier", "verdict", "produced_by")}
        for row in state["evidence"]
        if row["subject"] == subject
    ]
    binding = dict(
        version=claim["version"],
        content_hash=claim["content_hash"],
        assumptions=claim.get("external_assumptions", []),
        evidence=evidence,
    )
    return claim, binding


def at_lines(text, start, end, quote):
    """An exact continuous substring spanning both endpoints, with LF line endings."""
    return (
        1 <= start <= end <= len(text)
        and quote.count("\n") == end - start
        and quote in "\n".join(text[start - 1 : end])
    )


def check_source(root: Path, source: dict, findings: Findings, *, recording=False):
    """Pin the complete document, its exact inclusive line range, and one title line."""
    name = string(source, "path")
    title = string(source, "title")
    quote = string(source, "quote")
    start, end = source["lines"]
    title_line = source["title_line"]
    if any(type(n) is not int or n < 1 for n in (start, end, title_line)) or end < start:
        raise ValueError("Need positive, ordered 1-based source and title lines.")
    raw = project_file(root, name).read_bytes()
    if recording:
        source["sha256"] = sha256(raw)
    findings.compare("source_hash", sha256(raw), source["sha256"])
    text = raw.decode("utf-8").replace("\r\n", "\n").split("\n")
    if not at_lines(text, start, end, quote):
        findings.wrong("quote", f"Verbatim quote does not match {name} lines {start}–{end}.")
    title_name = source.get("title_path", name)
    if title_name != name:
        raw = project_file(root, title_name).read_bytes()
        if recording:
            source["title_sha256"] = sha256(raw)
        findings.compare("title_hash", sha256(raw), source["title_sha256"])
        text = raw.decode("utf-8").replace("\r\n", "\n").split("\n")
        master = project_file(root, title_name).parent
        inputs = re.findall(r"^\s*\\(?:input|include)\{([^}]+)\}", "\n".join(text), re.M)
        if not any(
            (master / (s if s.endswith(".tex") else s + ".tex")).resolve()
            == project_file(root, name)
            for s in inputs
        ):
            findings.missing("title_link", f"{title_name} does not directly include {name}.")
    if title_line > len(text):
        findings.wrong("title", f"No title line {title_line} in {title_name}.")
    else:
        actual = re.sub(r"^#+\s+", "", text[title_line - 1].strip())
        tex = re.fullmatch(r"\\title\{(.*)\}", actual)
        findings.compare("title", title_key(title), title_key(tex[1] if tex else actual))


def check_formal(root: Path, formal: dict, findings: Findings, *, recording=False):
    name = string(formal, "path")
    names = formal["declarations"]
    if (
        not isinstance(names, list)
        or not names
        or not all(isinstance(s, str) and s.strip() for s in names)
        or len(names) != len(set(names))
    ):
        raise ValueError("Need one or more distinct Lean names in formal.declarations.")
    data = project_file(root, name).read_bytes()
    if recording:
        formal["sha256"] = sha256(data)
    findings.compare("formal_hash", sha256(data), formal["sha256"])
    text = data.decode("utf-8")
    declarations = list(DECLARATION.finditer(text))
    excerpts = []
    for declaration in names:
        matches = [i for i, match in enumerate(declarations) if match[1] == declaration]
        if len(matches) != 1:
            findings.missing(
                "declaration",
                f"Need one plain declaration {declaration} in {name}, found {len(matches)}.",
            )
            continue
        i = matches[0]
        stop = declarations[i + 1].start() if i + 1 < len(declarations) else len(text)
        excerpts.append(text[declarations[i].start() : stop].strip())
    return text, "\n\n".join(excerpts)


def inspect(root: Path, row: dict, state: dict | None, findings: Findings, *, recording=False):
    """Re-read the evidence. Never use outgoing text as the reference."""
    key = string(row, "claim_id")
    if not IDENTIFIER.fullmatch(key):
        raise ValueError(f"Unsupported claim ID {key!r}.")
    if row["speaker"] not in EXTERNAL | {"system", "unknown"} or row["stance"] not in STANCES:
        raise ValueError(f"Unknown speaker or stance for {key}.")
    if not isinstance(row["conditions"], list) or any(
        not isinstance(c, str) or not c.strip() for c in row["conditions"]
    ):
        raise ValueError("conditions must be a list of nonempty strings. Use [] for no conditions.")

    claim = None
    if state is not None:
        claim, binding = state_claim(state, key)
        if recording:
            row["math_state"] = binding
            row.setdefault("statement", claim["natural_statement"])
        findings.compare("state_binding", row.get("math_state"), binding)
        findings.compare("statement", row.get("statement"), claim["natural_statement"])
    elif row.get("math_state") is not None:
        findings.missing("state_missing", f"{STATE} was present when {key} was recorded.")

    statement = string(row, "statement")
    findings.legacy_credit(statement, row["speaker"], row["stance"])
    if row["speaker"] in EXTERNAL:
        if not isinstance(row.get("source"), dict):
            findings.missing("location", f"{key} needs a pinned source, title and verbatim quote.")
        else:
            check_source(root, row["source"], findings, recording=recording)
    elif "source" in row:
        findings.wrong("source", "Only document and external claims may name a source.")
    if row["speaker"] == "unknown" and not recording:
        findings.missing("speaker", f"{key} has no known speaker.")

    body = excerpt = None
    if "formal" in row:
        body, excerpt = check_formal(root, row["formal"], findings, recording=recording)
    if claim is not None and historical(body or "") != historical(claim["formal_statement"]):
        findings.wrong(
            "formal_binding", f"The Lean module is not the formal text bound to {key} in {STATE}."
        )
    return body, excerpt


def graph_at(root):
    path = project_file(root, REGISTRY)
    if not path.exists():
        return {"nodes": {}, "routes": []}
    graph = read_json(path.read_bytes())
    if not isinstance(graph, dict) or not isinstance(graph.get("nodes"), dict):
        raise ValueError(f"Expected nodes keyed by ID in {REGISTRY}.")
    return graph


@contextmanager
def edit(root):
    """Serialize pack writers and replace atomically. Do not overwrite a concurrent editor."""
    path = project_file(root, REGISTRY)
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = path.with_name(path.name + ".lock")
    with lock.open("x"):
        try:
            before = path.read_bytes() if path.exists() else None
            graph = graph_at(root)
            yield graph
            if (path.read_bytes() if path.exists() else None) != before:
                raise ValueError(f"{REGISTRY} changed during the update.")
            with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
                try:
                    import json

                    stream.write(
                        (
                            json.dumps(graph, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
                        ).encode()
                    )
                    stream.close()
                    os.replace(stream.name, path)
                finally:
                    Path(stream.name).unlink(missing_ok=True)
        finally:
            lock.unlink()


def load(root: Path, graph=None):
    state_path = project_file(root, STATE)
    state = read_json(state_path.read_bytes()) if state_path.exists() else None
    if graph is None:
        graph = graph_at(root)
    records = {}
    for key, node in graph["nodes"].items():
        if not isinstance(node, dict):
            raise ValueError(f"Expected node object for {key}.")
        if "provenance" not in node:
            continue
        row = dict(node["provenance"], claim_id=key, statement=node["statement"])
        content_hash = row.pop("content_hash")
        if (
            digest(row) != content_hash
            or sha256(row["statement"].encode()) != row["statement_hash"]
        ):
            raise ValueError(f"Invalid content_hash for {key} in {REGISTRY}.")
        if row["revision"] != len(node.get("provenance_history", [])) + 1:
            raise ValueError(f"Ambiguous revision for {key}.")
        for field in ("agent", "task"):
            string(row["creator"], field)
        if datetime.fromisoformat(row["created_at"]).tzinfo is None:
            raise ValueError(f"Unzoned creation time for {key}.")
        verdicts = [v for v in node.get("verdicts", []) if v["content_hash"] == content_hash]
        records[key] = dict(row, content_hash=content_hash, verdicts=verdicts)
    return records, state


def register(root: Path, spec: dict, creator: dict, revise=False):
    # Validate first. An unsuccessful add must not create a new graph.
    graph = graph_at(root)
    records, state = load(root, graph)
    key = string(spec, "claim_id")
    if (key in records) != revise:
        raise ValueError(f"Use --revise only to supersede an existing ID ({key}).")
    for data, allowed in (
        (spec, "claim_id statement conditions speaker stance source formal kind"),
        (spec.get("source", {}), "path title title_line title_path lines quote"),
        (spec.get("formal", {}), "path declarations"),
    ):
        if not isinstance(data, dict) or set(data) - set(allowed.split()):
            raise ValueError(f"Expected an object using only these fields: {allowed}.")
    # The spec cannot set the author, the clock, the observed digests or the evidence.
    row = dict(
        deepcopy(spec),
        revision=records.get(key, {}).get("revision", 0) + 1,
        creator=creator,
        created_at=datetime.now(timezone.utc).isoformat(),
    )
    old = graph["nodes"].get(key, {})
    if not revise and old.get("statement"):
        row.setdefault("statement", old["statement"])
        if row["statement"] != old["statement"]:
            raise ValueError(f"Claim differs from existing graph node {key}.")
    row.setdefault("kind", "research" if row["stance"] == "asserted" else "reference")
    if row["kind"] not in ("research", "proof", "reference") or (
        row["kind"] == "reference" and row["stance"] == "asserted"
    ):
        raise ValueError("An asserted result requires kind research or proof.")
    findings = Findings()
    inspect(root, row, state, findings, recording=True)
    if findings.issues:
        return findings.result("", claim_id=key)
    row["statement_hash"] = sha256(row["statement"].encode())
    row["content_hash"] = digest(row)
    with edit(root) as current:
        if current["nodes"].get(key, {}) != old:
            raise ValueError(f"{key} changed before registration.")
        current.setdefault("goal", key)
        node = current["nodes"].setdefault(
            key, dict(status="open", depends_on=[], reviewer_confirmed=False)
        )
        if revise:
            node.setdefault("provenance_history", []).append(
                dict(node["provenance"], statement=node["statement"])
            )
            node.update(status="open", reviewer_confirmed=False)
        node["statement"] = row["statement"]
        node["provenance"] = {k: v for k, v in row.items() if k not in ("claim_id", "statement")}
    return findings.result(
        "Registered.",
        claim_id=key,
        content_hash=row["content_hash"],
        statement_hash=row["statement_hash"],
    )


def attach(root, key, expected, verdict):
    with edit(root) as graph:
        records, state = load(root, graph)
        row = records[key]
        if row["content_hash"] != expected:
            raise ValueError(f"Verdict names a different revision of {key}.")
        findings = Findings()
        inspect(root, row, state, findings)
        if findings.issues:
            raise ValueError(findings.result("")["reason"])
        graph["nodes"][key].setdefault("verdicts", []).append(
            dict(verdict, content_hash=expected, recorded_at=datetime.now(timezone.utc).isoformat())
        )
    return dict(claim_id=key, content_hash=expected, attached=verdict)
