#!/usr/bin/env python3
"""Integration-mode ladder via Claude Code headless (`claude -p`), subscription-billed.
Mirrors p1_physlean_ladder.py conditions/prompts; adds per-call token usage (input/
output/cache split) and per-problem search logs written by the tool wrapper itself.
Usage: claude_batch.py --cond agentic [--n 50] [--model claude-opus-4-8] [--tag opus]
Output: ladder_<cond>_<tag>.jsonl (verifier-compatible) + searchlogs_<tag>/<name>.log
"""
import argparse, base64, json, os, re, subprocess, tempfile
from concurrent.futures import ThreadPoolExecutor

G = os.path.dirname(os.path.abspath(__file__))

ap = argparse.ArgumentParser()
ap.add_argument("--cond", required=True, choices=["none", "passive", "oracle", "agentic"])
ap.add_argument("--n", type=int, default=50)
ap.add_argument("--workers", type=int, default=2)
ap.add_argument("--model", default="claude-opus-4-8")
ap.add_argument("--tag", default="opus")
ap.add_argument("--exp-file", default=os.path.join(G, "physlean_exp.tsv"))
ap.add_argument("--max-turns", type=int, default=40)
args = ap.parse_args()

sig_of = {}
for l in open(G + "/physlean_corpus.tsv"):
    p = l.rstrip("\n").split("\t")
    if len(p) >= 4:
        sig_of[p[0]] = p[3]

probs = []
for l in open(args.exp_file):
    p = l.rstrip("\n").split("\t")
    if len(p) == 4:
        probs.append({"name": p[0], "ups": p[1], "gold": p[2].split(","), "sig": p[3]})
probs = probs[:args.n]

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

def bm25_top(query, k=10, exclude=None):
    cmd = ["python3", G + "/retrieve.py", query, str(k)]
    if exclude:
        cmd += ["--exclude-b64", base64.b64encode(exclude.encode()).decode()]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    return r.stdout.strip().splitlines()

SEARCHLOG_DIR = os.path.join(G, f"searchlogs_{args.tag}")
os.makedirs(SEARCHLOG_DIR, exist_ok=True)
TOOLS_DIR = os.path.join(G, "agentic_tools_claude")
os.makedirs(TOOLS_DIR, exist_ok=True)

def agentic_tool(p):
    b64 = base64.b64encode(p["name"].encode()).decode()
    logf = os.path.join(SEARCHLOG_DIR, p["name"] + ".log")
    fp = os.path.join(TOOLS_DIR, f"search_{abs(hash(p['name'])) % 10**8}.sh")
    with open(fp, "w") as f:
        f.write("#!/bin/bash\n")
        f.write(f'printf "%s\\t%s\\n" "$(date -u +%FT%TZ)" "$1" >> {logf}\n')
        f.write(f'exec python3 {G}/retrieve.py "$1" "${{2:-10}}" --exclude-b64 {b64}\n')
    os.chmod(fp, 0o755)
    return fp

def build_prompt(p):
    unis = ("universe " + " ".join(p["ups"].split(","))) if p["ups"] else ""
    tools = "" if args.cond == "agentic" else NO_TOOLS
    s = BASE.format(unis=unis, sig=p["sig"], tools=tools)
    if args.cond == "passive":
        s += PASSIVE_EXTRA.format(premises="\n".join(bm25_top(p["sig"], 10, exclude=p["name"])))
    elif args.cond == "agentic":
        s += AGENTIC_EXTRA.format(tool=agentic_tool(p))
    elif args.cond == "oracle":
        prem = [f"{g} : {sig_of.get(g, '?')[:400]}" for g in p["gold"]]
        s += ORACLE_EXTRA.format(premises="\n".join(prem))
    return s

def extract_proof(raw):
    blocks = re.findall(r"```(?:lean4?)?\s*\n(.*?)```", raw, re.S)
    body = blocks[-1].strip() if blocks else raw.strip()
    m = re.match(r"\s*theorem\s.*?:=\s*(.*)", body, re.S)
    if m:
        body = m.group(1).strip()
    return body

def run_one(p):
    prompt = build_prompt(p)
    cwd = tempfile.mkdtemp(prefix="claude_prover_")
    cmd = ["claude", "-p", prompt, "--model", args.model,
           "--output-format", "json", "--max-turns", str(args.max_turns)]
    if args.cond == "agentic":
        cmd += ["--allowedTools", f"Bash({TOOLS_DIR}/*)"]
    else:
        cmd += ["--allowedTools", ""]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=1800, cwd=cwd)
        out = json.loads(r.stdout) if r.stdout.strip() else {}
    except (subprocess.TimeoutExpired, json.JSONDecodeError) as e:
        out = {"result": "", "error": type(e).__name__}
    raw = out.get("result") or ""
    usage = out.get("usage") or {}
    tok_in = usage.get("input_tokens", 0)
    tok_out = usage.get("output_tokens", 0)
    cache_r = usage.get("cache_read_input_tokens", 0)
    cache_w = usage.get("cache_creation_input_tokens", 0)
    total = tok_in + tok_out + cache_r + cache_w
    n_searches = 0
    logf = os.path.join(SEARCHLOG_DIR, p["name"] + ".log")
    if os.path.exists(logf):
        n_searches = sum(1 for _ in open(logf))
    proof = extract_proof(raw) if raw.strip() else ""
    rec = {"name": p["name"], "cond": args.cond, "proof": proof,
           "tokens": total, "usage": {"in": tok_in, "out": tok_out,
                                      "cache_read": cache_r, "cache_write": cache_w},
           "cost_usd": out.get("total_cost_usd"), "num_turns": out.get("num_turns"),
           "n_searches": n_searches, "model": args.model, "raw": raw[-4000:]}
    print(f"[{args.cond}/{args.tag}] {p['name']}: {'ok' if proof else 'EMPTY'} "
          f"(out={tok_out} tok, turns={out.get('num_turns')}, searches={n_searches})", flush=True)
    return rec

outf = G + f"/ladder_{args.cond}_{args.tag}.jsonl"
done = set()
if os.path.exists(outf):
    done = {json.loads(l)["name"] for l in open(outf)}
todo = [p for p in probs if p["name"] not in done]
print(f"[{args.cond}/{args.tag}] {len(todo)} to run ({len(done)} done)", flush=True)
with ThreadPoolExecutor(args.workers) as ex, open(outf, "a") as f:
    for rec in ex.map(run_one, todo):
        f.write(json.dumps(rec) + "\n")
        f.flush()
print(f"DONE {args.cond} {args.tag}", flush=True)
