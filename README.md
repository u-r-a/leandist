# LeanDist-200: dependency-distance audit for Lean proving benchmarks

Code, data, and frozen outputs for the paper

> **Dependency Distance Audits Descendant Leakage in Lean Proving Benchmarks**
> Urania Shi (Phillips Exeter Academy).
> *The 6th Workshop on Mathematical Reasoning and AI (MATH-AI), NeurIPS 2026.*

[Read the workshop paper on OpenReview](https://openreview.net/forum?id=kxCMMrlk9d)

Lean proving benchmarks often remove the target theorem from retrieval while
still importing the completed library. That protocol can leave **target
descendants** reachable: declarations with a dependency path back to the
target in the compiled library. A proof that cites one compiles in the
completed library but cannot be replayed from the target's original position.
This repository contains the dependency-distance audit that detects such
citations, plus the 200-target case study reported in the paper.

PhysLib serves only as a large Lean source corpus. The paper makes no claim
about its physics content.

## Three outcomes

- **Completed-valid:** the generated proof compiles in the pinned completed
  environment, does not cite the target directly, and has no `sorryAx` in its
  recursive axiom closure.
- **Descendant-free:** a completed-valid proof none of whose cited project
  declarations has a dependency path to the target in the released graph.
- **Source-position-valid:** a proof checked with exactly the imports, preceding
  same-file declarations, and tactic state available at the target's source
  position. This repository does **not** measure this outcome.

So a descendant-free result is about where the proof certificate's citations
come from (certificate provenance). It does not mean every cited declaration
existed when the target was written.

## Headline results

| Condition | Completed-valid | Uses descendant | Descendant-free |
|---|---:|---:|---:|
| No retrieval | 7/200 | 0/7 | 7/200 |
| Passive BM25 | 36/200 | 10/36 | 26/200 |
| Static reference premises | 44/200 | 0/44 | 44/200 |
| Main agentic BM25 | 90/200 | 21/90 | 69/200 |
| Second agentic scaffold | 93/200 | 24/93 | 69/200 |

These counts do not support a causal comparison of retrieval interfaces, because
the agentic conditions make repeated calls and use much more inference. They do
show that excluding only the target leaves descendant citations in both passive
and adaptive retrieval.

## Quick check (no Lean needed)

The quick check requires Python 3.10+, Make, `sha256sum`, and `cmp`.

```bash
git clone https://github.com/u-r-a/leandist.git
cd leandist
make check check-summaries
```

`check` validates the JSON card, parses the Python scripts, and checks the
release manifests, including every proof output, verifier log, and search trace.
`check-summaries` regenerates the three frozen
summaries in `analysis/` from the saved grades and telemetry, then compares them
byte for byte with the frozen copies.

The BM25 retrieval CLI (`harness/retrieve.py`) also needs `bm25s` at the version
pinned in `requirements.txt`:

```bash
pip install -r requirements.txt
```

## Pinned environment and frozen data

- Source: [`leanprover-community/physlib`](https://github.com/leanprover-community/physlib)
  at `a5e62dc456783aac994678f3bea9cfd81ae42c2a` (also recorded in `benchmark/COMMIT`)
- Lean: `v4.31.0`
- Targets: 200, pass@1 in the main ladder, selected from 3,401 eligible
  declarations with seeds 1 and 2
- Model: the `gpt-5.5` Codex alias as of July 2026. The exact provider snapshot
  and CLI build were not retained; this provenance gap is documented.

`benchmark/physlean_corpus.tsv` is the **historical 13,668-row retrieval index
actually used during generation**. Re-extracting it for provenance showed six
rows with Mathlib-owned names that carried project-module metadata. The
corrected deterministic export, `benchmark/physlean_corpus_corrected.tsv`, has
13,662 rows. All six removed names end in `.congr_simp`. Both BM25 loaders
filter that suffix before indexing, and none of the six appears in the frozen
static-reference premises or generated proofs. The historical file supports
replay with the original input. See `AUTOGEN` in [the Python loader](harness/retrieve.py).
The second scaffold's search tool applied the same filter.

## Repository layout

```
benchmark/      frozen corpus, label set, target set, dependency graph
extraction/     Lean exporters that regenerate benchmark/
analysis/       target selection + summary scripts, with frozen JSON outputs
harness/        proof generators (incl. opus/ diagnostic runner), BM25 CLI, verifier
verification/   frozen verifier logs
grading/        fail-closed dependency-distance grader + proof-level grades
telemetry/      generated proofs, token counts, search traces, diagnostics/
ARTIFACT_CARD.json   the paper's six-item reporting card, filled in for this study
```

### `benchmark/`

- `physlean_corpus.tsv`: historical retrieval corpus used by the experiments.
- `physlean_corpus_corrected.tsv`: corrected, sorted re-extraction.
- `physlean_bench.tsv`: frozen 5,634-theorem label set used to form the target
  frame. Columns: name, module, direct visible theorem premises, signature.
- `physlean_posable.tsv`: printable theorem statements and universe parameters.
- `physlean_exp200.tsv`: the frozen 200-target set and its static reference
  premises.
- `physlean_graph.tsv`: 27,164 project declarations, including definitions and
  internal or generated declarations. The grader reads `all_deps`, which
  contains 169,688 edges. The union of `type_deps` and `value_deps` contains
  169,497 edges. Lean also reports 191 structural references across 153 rows,
  including edges from inductives to their constructors. For example, `ACCSystem`
  references `ACCSystem.mk`. Recomputing distances with only type and value
  edges reproduces every cited ancestor distance, descendant distance, and
  descendant-free verdict in the 307 saved grades. `make check-summaries`
  repeats this comparison.

### `extraction/` and `analysis/`

- `extract_physlean_full.lean`: deterministic exporter for the corrected corpus,
  the theorem-label set, and the all-declaration graph.
- `extract_posable.lean`: printable-statement exporter.
- `select_experiment_set.py`: reproduces the two seeded, compile-gated selection
  stages and can compare the result with the frozen 200 names.
- `summarize_dependency_distance.py`: recomputes the graph and distance summaries.
- `summarize_statistics.py`: recomputes Wilson intervals, exact paired McNemar
  tests, a seeded module-cluster bootstrap, token coverage, scaffold overlap, and
  the four-attempt controls.
- `summarize_telemetry.py`: recomputes the query-chain summary.

The frozen JSON summaries sit next to these scripts.

### `harness/`

- `p1_physlean_ladder.py`: main generator for the none / passive /
  static-reference (`oracle`) / agentic conditions. It calls the Codex CLI.
- [Opus runner and launcher](harness/opus/): original experiment files, retained
  byte-for-byte. The launcher's two calls ran the static-reference and agentic
  conditions on the first 50 targets. Its historical working directory held
  the corpus, the 50-row target TSV, and the retrieval script alongside the runner.
- `retrieve.py`: BM25 CLI that excludes the target. Its cache key includes the
  corpus SHA-256, so a cached index is never reused after the corpus changes.
- `p1_ladder_verify_200.py`: verifier that grafts each proof onto the original
  statement and rejects direct target citations and recursive `sorryAx`.

The generators need model access and are included for provenance. Rerunning
them will not reproduce the exact proofs. All audit results are reproducible
from the saved outputs in `telemetry/`.

### Second agentic scaffold: design

The second scaffold gives the model a single tool, `lean_search`, and nothing
else. The paper uses it to check that descendant citations also appear when the
model cannot run shell commands or read files. `lean_search` is a separate tool
and is not part of this repository. This section describes its design so that
the run can be understood, and rebuilt on any agent framework that supports
custom tools.

**Outputs released here:** the 200 generated proofs
(`telemetry/ladder_agentic_codev200.jsonl`), the verifier log
(`verification/verify_agentic_codev200.log`), the 93 grades
(`grading/grades_replication_full_graph.jsonl`), and the 200 search traces
(`telemetry/agentic_bm25_n200/`).

**The tool.** `lean_search` takes a text query and a result count `k`, and
returns up to `k` lines of the form `name : signature`.

- *Index.* BM25 over one document per declaration in
  `benchmark/physlean_corpus.tsv`, where the document is the text
  `name : signature`. Auto-generated declarations (names ending in suffixes such
  as `.congr_simp`, `.rec`, or `.eq_1`) are left out of the index.
  `harness/retrieve.py` implements the same search as a command-line script.
- *Target exclusion.* The run is configured with the current target's exact
  name, and every call drops that name from its results. Nothing else is
  excluded, so the target's descendants stay searchable. This is the exposure
  the audit measures.
- *Logging.* Every call appends one record to a per-target log: timestamp,
  query, requested `k`, number of results, and the first result. Lower-ranked
  results were not logged.

**The agent loop.** For each target:

1. Start the model in an empty working directory with `lean_search` as its only
   tool. Shell, file, and network access are denied.
2. Send the same base prompt as the main generator (`BASE` in
   `p1_physlean_ladder.py`), followed by this search instruction:

   > You have a `lean_search` tool over the PhysLean library. Call it with a
   > search query to find relevant lemmas, e.g. lean_search({"query": "your
   > search query", "k": 10}). Each result line is `name : signature`. Search as
   > many times as you need (different phrasings, key definitions in the
   > statement) BEFORE writing the proof, so you know which library lemmas exist
   > and their exact names. Use ONLY this tool; do not read any other files.

3. Let the model search and reason until it gives a final message. The runner's
   default limits were 30 turns and 20 minutes per target.
4. Take the last `lean` code block of the final message as the proof. There is
   one attempt per target.

The run used the `gpt-5.5` alias. The model chose how many results to request
per call (between 1 and 50).

**Running an agentic condition from this repository.** The main generator needs
only the public Codex CLI. In it the model reaches the same BM25 search by
running `retrieve.py` as a shell command, so the tool boundary is looser than in
the design above. Give it a fresh output directory; by default it resumes from
the frozen outputs in `telemetry/` and finds nothing left to run:

```bash
python3 harness/p1_physlean_ladder.py --cond agentic --output-dir /tmp/leandist-rerun
```

The paper's appendix says the artifact contains snapshots of both proving
runners. This repository contains the main one; the second is described above.

### `verification/`, `grading/`, `telemetry/`

- `verification/`: frozen verifier logs, including attempts 2–4 on the first
  50 no-retrieval and passive targets. Each main-condition log has two sections:
  the 50-target pilot and the 150-target extension (`ladder_<cond>_new150.jsonl`).
  The extension's outputs are rows 51–200 of `telemetry/ladder_<cond>.jsonl`,
  byte for byte.
- `grading/grade_solves.py`: fail-closed recompilation, proof tracing, and exact
  shortest dependency-distance grading against the all-declaration graph.
- `grading/grades_main_full_graph.jsonl`: 177 proof-level main-ladder grades.
- `grading/grades_replication_full_graph.jsonl`: 93 second-scaffold grades.
- `grading/grades_attempts_full_graph.jsonl`: 37 repeated-attempt grades.
- `telemetry/ladder_*.jsonl`: generated proofs and any token counts that were
  logged. The paper's token means use the 150 of 200 targets that have token
  records.
- `telemetry/agentic_bm25_n200/`: 200 second-scaffold traces with 1,908 search
  events. Each event records the query, timestamp, tool, method, requested and
  returned counts, and the first returned declaration (`top1`, null for an
  empty result). For the 1,888 calls returning multiple results, ranks two
  onward were not logged.
- `telemetry/ladder_{oracle,agentic}_opus.jsonl`: supplementary Claude Opus 4.8
  diagnostics on 50 targets. The original launcher log in
  [verification/opus50.log](verification/opus50.log) matches the output-token,
  turn, and search counts for all 100 records. The reported static-reference
  cost of $19.34 sums 49 recorded costs across 50 attempts. The remaining
  attempt has a null cost and no provider usage record.
- `telemetry/diagnostics/`: per-target proof outputs for the matched appendix
  table. The two LeanSearch-PS files cover passive and agentic retrieval.
  The three `m54` files cover passive, static-reference, and agentic
  generation with gpt-5.4-mini. These files support checking the proving
  rates. Retriever recall@10 and the separate non-LLM tactic baseline have
  no reproduction target in this release.

## Full reproduction (requires Lean)

From the LeanDist checkout, record its path, clone PhysLib alongside it, and
build the pinned environment.

```bash
export ARTIFACT="$PWD"
cd ..
git clone https://github.com/leanprover-community/physlib.git
cd physlib
export PHYSLEAN_DIR="$PWD"
git checkout a5e62dc456783aac994678f3bea9cfd81ae42c2a
lake exe cache get
lake build Physlib QuantumInfo
```

**1. Re-extract the corpus, labels, and graph.**

```bash
cd "$PHYSLEAN_DIR"
cp "$ARTIFACT/extraction/extract_physlean_full.lean" .
PHYSLEAN_OUTPUT_DIR=/tmp/leandist-extract lake env lean extract_physlean_full.lean
cmp /tmp/leandist-extract/physlean_graph.tsv "$ARTIFACT/benchmark/physlean_graph.tsv"
cmp /tmp/leandist-extract/physlean_corpus.tsv "$ARTIFACT/benchmark/physlean_corpus_corrected.tsv"
```

The September 2026 re-extraction took 134 seconds on a 32-thread Intel
i9-13900K. It emitted 13,662 corpus rows, 5,634 theorem-label rows, and 27,164
graph nodes. The graph SHA-256 is
`9972f9e3e3d695fe28a553e88ffc47cc82ad7c557a0ee5c1c57fa921aa91cd09`.

**2. Reconstruct the target set.** This fails if the names differ from the
frozen set:

```bash
PHYSLEAN_DIR="$PHYSLEAN_DIR" python3 \
  "$ARTIFACT/analysis/select_experiment_set.py" --check-frozen
```

On the same host this reproduced all 200 frozen names in 154 seconds.

**3. Regrade the saved outputs and reproduce the summaries.** The grader
requires one verifier verdict for every input target. It recompiles every
solved proof and traces its constants. This command compares each rebuilt
grade file byte for byte with its frozen counterpart before checking all
three summaries.

```bash
cd "$ARTIFACT"
make regrade
```

The Lean steps were last run end to end in September 2026. The grader's input
validation was tightened in December 2026; it selects the same 307 proofs in
the same order as the September grader, and its Lean stage is unchanged.

On the same host, fail-closed grading took 122 seconds for the 177 main rows,
65 seconds for the 93 second-scaffold rows, and 27 seconds for the 37
repeated-attempt rows. Extraction gives the same output for a fixed pinned
environment, so one graph serves every proof generated against it. Model
inference is not part of these costs.

**4. Check the matched appendix proving rates.** The verifier reports a
`SOLVE RATE` for each 50-row file. The paper reports 10 passive and 23 agentic
solves for LeanSearch-PS. For GPT-5.4-mini it reports 5 passive, 9
static-reference, and 9 agentic solves. Both Opus conditions have 22 solves.

```bash
cd "$ARTIFACT"
for outputs in telemetry/diagnostics/*.jsonl telemetry/ladder_*_opus.jsonl; do
  python3 harness/p1_ladder_verify_200.py "$outputs" || exit 1
done
```

## Reusing the benchmark

`ARTIFACT_CARD.json` fills in the reporting card proposed in the paper's
appendix for this study. If you reuse the data, at a minimum:

- keep completed-valid, descendant-free, and source-position-valid as separate
  labels;
- pin the environment;
- audit every retrieval and tactic channel;
- disclose the graph boundary;
- report attempts, inference budgets, missing telemetry, and per-target proof
  certificates.

## Citation

```bibtex
@inproceedings{shi2026leandist,
  title     = {Dependency Distance Audits Descendant Leakage in Lean Proving Benchmarks},
  author    = {Shi, Urania},
  booktitle = {The 6th Workshop on Mathematical Reasoning and AI (MATH-AI) at NeurIPS 2026},
  year      = {2026}
}
```

## Acknowledgments

This artifact was developed with AI coding assistants:

- **Claude (Anthropic)** helped build the original experiment harness,
  retrieval CLI, verifier, and frozen benchmark data in July 2026, and prepared
  this standalone repository.
- **OpenAI Codex** (`gpt-5.6-sol`) assembled the release artifact in September
  2026. It wrote the target-selection script, the three summary scripts, the
  all-declaration Lean exporter, the fail-closed grader, the
  Makefile and integrity checks, and the original README, and it revised the
  harness scripts. It also ran an internal review panel of the paper and
  artifact. In December 2026 Codex (`gpt-6.2-astra`) reviewed this repository
  before publication and contributed the stricter checks, the checksum
  manifests for raw outputs, the graph-edge sensitivity analysis, and the
  recovered diagnostic files.

These assistants are separate from the models under evaluation (`gpt-5.5` via
the Codex CLI, and Claude Opus 4.8 for the supplementary diagnostic).

## License

The artifact code is released under the [MIT License](LICENSE). The PhysLib-derived statements,
signatures, and dependency data retain the [upstream Apache-2.0 license](LICENSE-PhysLib).
See [NOTICE](NOTICE) for attribution.
