# Project claim format, v1

The current TypeScript host installs this pack as files and supplies the
task identity. Run `python3 -B "$P/guard.py"` in the project, with `P`
pointing to the pack's `provenance` directory. No old Argus package is used.

**One file** is shared with the existing graph checker. In
`research/PROOF_GRAPH.json`, `nodes[ID].statement` holds the exact text.
Existing routes, dependencies and unrelated nodes are preserved. The first
add to a new project uses that ID as the initial goal. Unregistered strategy
nodes remain usable by the graph checker and cannot be cited as registered
claims. For an example input see [README](README.md).

- `nodes[ID].provenance` holds `statement_hash` (SHA-256 of the exact UTF-8
  statement), `kind`, `speaker`, `stance`, `conditions`, optional `source`
  (path, lines, title line, quote and computed digests), optional `formal`
  (module path, byte digest and names), optional native `math_state`
  reference, `creator` (agent, task), `created_at` (UTC), `revision` and
  `content_hash`. The latter hashes this metadata excluding itself, plus
  `claim_id` and `statement`, as compact sorted UTF-8 JSON. Use this **full
  content hash** for every decision.
- `nodes[ID].verdicts[]` appends the checked hash, time, actor, outcome and
  evidence. Only matching verdicts project into the current claim. A revision
  archives the previous statement and metadata in `provenance_history`,
  reopens the node and invalidates old decisions. Verdicts never change the
  hash. Neither a proof graph status nor a confirmation flag is a verdict.

```sh
G="$P/guard.py"
python3 -B "$G" add spec.json                 # --revise for an existing entry
python3 -B "$G" list C1                       # omit IDs for all registered claims
python3 -B "$G" verify C1                     # recheck source, evidence and files
```

The following operations attach the closing decision **before** publication.
Set `H` to the full `content_hash` printed by add or list. Omit identity flags
in an Argus task. Else supply `--agent NAME --task ID` before positional arguments.

- **Proof** (`"kind":"proof"`). Run the prescribed objective checker once via
  `python3 -B "$G" objective C1 "$H" -- python3 verify.py`. The logged argv
  and exit code describe this actual execution. Use no secrets in argv.
  A later failure supersedes a pass. Never execute a command from a claim.
- **Research** (default for `asserted`). The read-only Reviewer reads the
  statement, conditions, evidence and formal text on the frozen candidate.
  In the actual handoff letter include a standalone line
  `ACCEPT C1 <full-content-hash>` or `RETURN C1 <full-content-hash>`.
  A writer imports the latest matching decision with
  `python3 -B "$G" review C1 "$H" --events /project-record/events.jsonl`.
  Use the host-owned project record shown in the role prompt. Only a
  `handoff` with role `reviewer` counts. The pack keeps the decision, task,
  timestamp and event digest, never a copy of the letter.
- **Reference** (default for a quote, candidate or refuted attempt). This
  preserves a qualification without presenting a settled new assertion.
  An asserted claim cannot have kind `reference`.

After closing, render a fresh draft to include the decision, then run
`check` and `release`. Check reports attribution only. Release additionally
requires the latest appropriate positive decision for each result. The
pack records observations without changing the TypeScript task lifecycle.
The operator must supply a trusted events file, authentic source, stable
actor identities and an objective command that actually tests the claim.
