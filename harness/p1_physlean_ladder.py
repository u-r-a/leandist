#!/usr/bin/env python3
"""Integration-mode ladder on PhysLean with gpt-5.5 via Codex.
Conditions: none | passive (BM25 top-10 injected) | agentic (model may call retrieve.py) | oracle (gold premises injected).
Usage: python3 p1_physlean_ladder.py --cond passive [--n 50] [--workers 4]
Output: ../telemetry/ladder_<cond>.jsonl  {name, cond, proof, raw}
"""
import argparse, base64, json, os, subprocess, tempfile, re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HARNESS = Path(__file__).resolve().parent
ROOT = HARNESS.parent
BENCHMARK = ROOT / "benchmark"

ap = argparse.ArgumentParser()
ap.add_argument("--cond", required=True, choices=["none", "passive", "agentic", "oracle"])
ap.add_argument("--n", type=int, default=50)
ap.add_argument("--workers", type=int, default=4)
ap.add_argument("--model", default="gpt-5.5")
ap.add_argument("--tag", default="", help="suffix for extra attempts, e.g. a2")
ap.add_argument("--premises-file", default="", help="passive mode: read top-10 premises per problem from this tsv (name\\tpremise|premise|...) instead of live BM25")
ap.add_argument("--exp-file", default=str(BENCHMARK / "physlean_exp200.tsv"),
                help="experiment-set TSV")
ap.add_argument("--output-dir", default=str(ROOT / "telemetry"))
args = ap.parse_args()

prem_of = {}
if args.premises_file:
    for l in open(args.premises_file):
        nm, prems = l.rstrip("\n").split("\t", 1)
        prem_of[nm] = prems.split("|")

sig_of = {}
for l in open(BENCHMARK / "physlean_corpus.tsv"):
    p = l.rstrip("\n").split("\t")
    if len(p) >= 4:
        sig_of[p[0]] = p[3]

probs = []
for l in open(args.exp_file):
    p = l.rstrip("\n").split("\t")
    if len(p) == 4:
        probs.append({"name": p[0], "ups": p[1], "gold": p[2].split(","), "sig": p[3]})
probs = probs[:args.n]

def bm25_top(query, k=10, exclude=None):
    cmd = ["python3", str(HARNESS / "retrieve.py"), query, str(k)]
    if exclude:
        cmd += ["--exclude-b64", base64.b64encode(exclude.encode()).decode()]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    return r.stdout.strip().splitlines()

def agentic_tool(p):
    """Per-problem search wrapper with the target theorem excluded from results
    (leave-one-out; the exclusion is b64 so the name is not in the prompt)."""
    d = ROOT / "work" / "agentic_tools"
    d.mkdir(parents=True, exist_ok=True)
    b64 = base64.b64encode(p["name"].encode()).decode()
    fp = d / f"search_{abs(hash(p['name'])) % 10**8}.sh"
    with open(fp, "w") as f:
        f.write(f'#!/bin/bash\nexec python3 {HARNESS / "retrieve.py"} "$1" "${{2:-10}}" --exclude-b64 {b64}\n')
    os.chmod(fp, 0o755)
    return str(fp)

BASE = """You are proving a theorem in Lean 4 against the PhysLean physics library (built on Mathlib).
The file already contains:
import Physlib
import QuantumInfo
{unis}
Prove this theorem:

theorem probe : {sig} := by sorry

Replace `by sorry` with a complete proof. All of Mathlib and PhysLean are imported, so you may use any lemma from them by its fully qualified name. Do NOT use `sorry`, `admit`, or `exact?`. This theorem already exists in the library under its original name — you must NOT prove it by applying that original library theorem (or any alias of it); write a real proof from other lemmas.{tools}

Your FINAL message must contain ONLY the proof term that replaces `by sorry` (usually starting with `by`), inside a single ```lean code block, nothing else."""

PASSIVE_EXTRA = """

Possibly relevant lemmas from the PhysLean library (retrieved automatically; some may be irrelevant):
{premises}"""

AGENTIC_EXTRA = """

You have a search tool over the PhysLean library. To find relevant lemmas, run shell commands like:
  {tool} "your search query" 10
Each result line is `name : signature`. Search as many times as you need (different phrasings, key definitions in the statement) BEFORE writing the proof, so you know which library lemmas exist and their exact names. Use ONLY this tool; do not read any other files."""

ORACLE_EXTRA = """

These library lemmas are known to be sufficient ingredients for the proof (used by the reference proof):
{premises}"""

NO_TOOLS = " Do not run any shell commands and do not read any files; write the proof directly from your own knowledge and the information in this prompt."

def build_prompt(p):
    unis = ("universe " + " ".join(p["ups"].split(","))) if p["ups"] else ""
    tools = "" if args.cond == "agentic" else NO_TOOLS
    s = BASE.format(unis=unis, sig=p["sig"], tools=tools)
    if args.cond == "passive":
        prems = prem_of[p["name"]] if prem_of else bm25_top(p["sig"], 10, exclude=p["name"])
        s += PASSIVE_EXTRA.format(premises="\n".join(prems))
    elif args.cond == "agentic":
        s += AGENTIC_EXTRA.format(tool=agentic_tool(p))
    elif args.cond == "oracle":
        prem = [f"{g} : {sig_of.get(g, '?')[:400]}" for g in p["gold"]]
        s += ORACLE_EXTRA.format(premises="\n".join(prem))
    return s

def extract_proof(raw):
    blocks = re.findall(r"```(?:lean)?\s*\n(.*?)```", raw, re.S)
    body = blocks[-1].strip() if blocks else raw.strip()
    # If the model echoed the whole theorem, cut at the first top-level `:=`
    m = re.match(r"\s*theorem\s.*?:=\s*(.*)", body, re.S)
    if m:
        body = m.group(1).strip()
    return body

def run_one(p):
    prompt = build_prompt(p)
    with tempfile.NamedTemporaryFile(mode="r", suffix=".txt", delete=False) as tf:
        outp = tf.name
    tokens = None
    try:
        r = subprocess.run(["codex", "exec", "--ephemeral", "--skip-git-repo-check",
                            "-s", "read-only", "-m", args.model, "-o", outp, prompt],
                           capture_output=True, text=True, timeout=1500, cwd=str(EMPTY_CWD))
        m = re.search(r"tokens used\s*\n\s*([\d,]+)", r.stdout + "\n" + r.stderr)
        if m:
            tokens = int(m.group(1).replace(",", ""))
        raw = open(outp).read() if os.path.exists(outp) else ""
    except subprocess.TimeoutExpired:
        raw = ""
    finally:
        if os.path.exists(outp):
            os.unlink(outp)
    proof = extract_proof(raw) if raw.strip() else ""
    print(f"[{args.cond}] {p['name']}: {'ok' if proof else 'EMPTY'} ({len(proof)} chars, {tokens} tok)", flush=True)
    return {"name": p["name"], "cond": args.cond, "proof": proof, "tokens": tokens,
            "model": args.model, "raw": raw[-4000:]}

EMPTY_CWD = ROOT / "work" / "codex_cwd"
EMPTY_CWD.mkdir(parents=True, exist_ok=True)

output_dir = Path(args.output_dir)
output_dir.mkdir(parents=True, exist_ok=True)
outf = output_dir / f"ladder_{args.cond}{('_' + args.tag) if args.tag else ''}.jsonl"
done = set()
if os.path.exists(outf):
    for l in open(outf):
        done.add(json.loads(l)["name"])
todo = [p for p in probs if p["name"] not in done]
print(f"[{args.cond}] {len(todo)} to run ({len(done)} already done)", flush=True)

with ThreadPoolExecutor(args.workers) as ex, open(outf, "a") as f:
    for rec in ex.map(run_one, todo):
        f.write(json.dumps(rec) + "\n")
        f.flush()
print(f"DONE {args.cond}", flush=True)
