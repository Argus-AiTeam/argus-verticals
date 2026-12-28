# Mathematics release guard v2

**Prefer ledger-rendered releases.** Register the statement, speaker, stance and
conditions once. Let `guard.py draft` print those fields and `release` check
the exact output. No agent rewrites the attribution. For an existing
free-form note, use [audit-note comparison](#compare-audit-notes).
An independent reader can assess its meaning. That assessment has no
publication authority.

Use Python 3.11+ from the project root. The installed pack is read-only. Set
`P` to its `provenance` directory. No package installation, network, model,
proof compiler or Argus server is required for mechanical checks.
See [the project claim format and closing commands](CLAIMS.md).

The guard releases claims in a controlled Markdown report, TSV table or Lean
module. It reads the actual display fields and module bytes. Untracked prose,
arbitrary headers and old releases without these fields cannot pass. This is a
local publication command. It does not intercept Git, operator messages or
other direct file writes. Keep drafts out of delivery directories.

## From a primary source to a release

Use this example in a fresh working directory. Here two task IDs simulate an
independent source entry and a later citation. Under Argus, omit both identity
flags and use the respective tasks. The role and task come from the host's
`GIT_AUTHOR_EMAIL`. Outside Argus give the actual stable identities. Never
change the task or role to make a check pass.

```sh
P=/path/to/math_counterexample/provenance
printf '# Natural numbers\nEvery natural number equals itself.\n' > paper.md
printf 'theorem reflNat (n : Nat) : n = n := rfl\n' > Proof.lean
python3 -B "$P/guard.py" add --agent engineer --task read - <<'JSON'
{
  "claim_id": "C1",
  "statement": "Every natural number equals itself.",
  "speaker": "document",
  "stance": "quoted",
  "conditions": ["n is a natural number"],
  "source": {
    "path": "paper.md", "title": "Natural numbers", "title_line": 1,
    "lines": [2, 2], "quote": "Every natural number equals itself."
  },
  "formal": {"path": "Proof.lean", "declarations": ["reflNat"]}
}
JSON

python3 -B "$P/guard.py" draft C1 --agent engineer --task write -o draft.md
python3 -B "$P/guard.py" check draft.md --review
python3 -B "$P/guard.py" release draft.md --agent engineer --task write -o final.md
```

Use `.tsv` or `.lean` at both ends for those formats. Give `draft` one or
more IDs. Reviewers run `check --review` on the frozen draft and read the
cited passage and module. Compare the registered speaker, stance, quantifiers,
domain, side conditions and conclusion. Return any discrepancy to the writer.
Use plain `check` for JSON with per-row defects, a required comparison when
there is a source or formal text, and the artifact digest. A mechanical pass does not establish mathematical entailment.
Reviewer decisions are attached separately to the exact hash. Run the project's real Lean and proof checks separately.

`release` verifies the citing identity, rechecks the frozen bytes and current
evidence, and writes those same bytes to a **new** local path only on pass.
Its JSON names the output. Exit 0 means success, 1 a contradiction, 2
insufficient evidence or unusable input. Any contradiction takes precedence
over uncertainty. Both block release of the whole file. A changed
speaker cell in a draft contradicts the exact rendering. Interpreting a
speaker from free prose is a separate review question. A failed command
leaves an existing destination alone. Drafts have no release receipt.

## What is bound

- The [claim record](CLAIMS.md) extends `research/PROOF_GRAPH.json`.
  Use `add --revise` to correct a claim. Only its latest revision resolves.
  A creator citing their own registration in the same task cannot use it as
  independent support. Digests detect drift. They cannot authenticate forged
  history or a dishonest host. After closing a proof or research result,
  regenerate the release draft with the verdict attached.
- With `research/MATH_STATE.json`, the existing ID must resolve there too.
  Omit `statement` to import it. The guard recomputes the v2 context and
  claim digests, checks the latest version and formal text, and carries
  assumptions and evidence for that exact claim reference. The original
  claim hash is under `math_state.content_hash`. The outer hash binds the
  publication metadata too. The creator is the person registering this
  attribution. Old ledger authorship is not inferred from a verdict or
  `reviewer_confirmed`. With no MATH_STATE the pack works standalone and
  uses the graph statement or requires an explicit statement.
- Speakers are `document`, `external` (the external paper itself), `system`
  and `unknown`. Stances are `asserted`, `quoted`, `candidate` and
  `refuted_attempt`. Use an explicit list of conditions, possibly empty.
  Include any qualification in the statement. Unknown credit blocks release.
- For either outside speaker, pin the actual document. Source files must be
  UTF-8 inside the project. The exact substring must span the first and last
  specified lines, inclusive, starting at 1. Use LF inside a multiline
  quotation. The guard pins all bytes of the source and checks a plain,
  Markdown or one-line TeX title. A separate `title_path` is supported for
  a TeX master with a direct `\input` or `\include` of the quoted file.
  Inspect the source for authenticity, context and completeness yourself.
- `formal` binds the complete module and explicitly named plain theorem or
  lemma declarations. Omit it for a purely textual claim. Lean release
  requires one code-only module with all such names covered. Keep free-form
  comments and unsupported declarations out of the release module. Use a
  report to reference a richer file. This is a text check, not a Lean parser.
  A module can have several claims, and a claim several declarations.
- To release an original result after a blocked citation, register a distinct
  ID with the actual mathematical statement, `"speaker":"system"`, its real
  stance and conditions, and no `source`. Use the existing ledger's own
  claim if MATH_STATE is present. The pinned quote then comes from the
  specified revision's statement. Do not copy accusations, source claims or
  someone else's text into an own-result field. Draft, review and release
  that ID normally. There is no automatic change of speaker.

## Compare audit notes

```sh
python3 -B "$P/item.py" INPUT.jsonl > decisions.jsonl
python3 -B "$P/item.py" INPUT.jsonl --reader python3 -B /path/to/metered_reader.py > reviewed.jsonl
```

Omit the path or use `-` for stdin. Each JSON line holds an opaque `uid`,
an outgoing `item` and the supplied `record`. Output preserves `uid` and
returns `verdict`, `reason` and `defects`. Exit status concerns the stream.

- `item.family`, `heading`, `identifier` and the declaration name in
  `lean_theorem` are compared with `record.family`, `catalogue_heading`,
  `ledger_entry.key` and `ledger_entry.checked_declaration`. Only a
  contradiction in these comparisons gives `fail`. The name may omit an
  enclosing namespace. `item.source` must have a location like
  `file.tex#L8-L9`. The ledger version must be a positive integer.
- The record gives one passage with its reporting cue. To get `pass` the
  entire string `item.credit + " " + item.result_passage` must literally
  equal `record.manuscript_text`, and `item.local_claim` must literally equal
  `record.ledger_entry.natural_statement`, with the other checks satisfied.
  This establishes text identity only. Even punctuation changes go to review.
- Other wording yields `cannot_verify`, including seemingly obvious errors.
  Missing evidence or an unsupported format also yields `cannot_verify`.
  A card alone cannot verify file bytes, source lines, creator, hash, the
  complete Lean signature or proof. Same-name substitutions can escape.

### Reader contract

In Argus the Reviewer uses [the fixed comparison prompt](REVIEWER.md) with
the outgoing report, ledger entry and source passage. Compare the credited
result with the passage and the local claim with the entry independently.
For releases, read the frozen draft alongside `guard.py check --review`.
Record the actual [decision on the full hash](CLAIMS.md) separately.

The optional `--reader COMMAND [ARGS...]` comes last. It runs the supplied
trusted command without a shell, once per complete item needing a wording
comparison. No calls for mechanical failures, verbatim passes or missing
structural evidence. The caller controls model, metering, timeouts and
credentials. Nothing from a note is executed. No model client is bundled.

The command reads one UTF-8 JSON object on stdin with a `messages` array.
The system message contains the exact prompt. The user message is JSON text
with `outgoing`, `ledger_entry` and `source_passage`. The UID and labels stay
out of the prompt. Write one JSON object on stdout, for example

```json
{"faithful":false,"differences":{"stance":"The source calls this a conjecture. The note says it was proved."}}
```

Use `{"faithful":true,"differences":{}}` for a faithful note. Otherwise name
each difference under `speaker`, `stance`, `conditions` or `content`. The Python
interface `check_item(row, reader=call)` passes the same messages list to
`call` and expects the decoded answer object. The answer appears under
`reader`. A command failure or invalid answer yields `reader_error`. Both
leave the mechanical `verdict` at `cannot_verify`.

Run `python3 -B -m unittest discover -s "$P"` for standalone tests.
