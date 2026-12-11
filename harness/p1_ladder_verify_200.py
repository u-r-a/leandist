#!/usr/bin/env python3
"""Verify ladder proofs: graft each proof into `theorem probe : <sig> := <proof>`,
compile, and trace used constants. Solved = compiles AND no sorryAx AND does not
use the original theorem itself (anti-cheat: the library is imported, so `exact
<original-name>` would compile).
Usage: PHYSLEAN_DIR=/path/to/physlib python3 p1_ladder_verify_200.py ../telemetry/ladder_none.jsonl [--workers 4]
"""
import argparse, json, os, subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

ap = argparse.ArgumentParser()
ap.add_argument("jsonl")
ap.add_argument("--workers", type=int, default=3)
ap.add_argument("--physlean-dir", default=os.environ.get("PHYSLEAN_DIR", ""),
                help="PhysLean/Physlib checkout (or set PHYSLEAN_DIR)")
ap.add_argument("--benchmark-file", default=str(ROOT / "benchmark" / "physlean_exp200.tsv"))
args = ap.parse_args()
if not args.physlean_dir:
    ap.error("--physlean-dir or PHYSLEAN_DIR is required")
P = Path(args.physlean_dir).resolve()

exp = {}
for l in open(args.benchmark_file):
    p = l.rstrip("\n").split("\t")
    if len(p) == 4:
        exp[p[0]] = {"ups": p[1], "sig": p[3]}

recs = [json.loads(l) for l in open(args.jsonl)]
cond = recs[0]["cond"] if recs else "?"
probe_dir = P / "vprobes"
probe_dir.mkdir(exist_ok=True)

TRACE = """
open Lean Elab Command in
run_cmd do
  let env ← getEnv
  match env.find? `probe with
  | some (.thmInfo ti) =>
    for c in ti.value.getUsedConstants do IO.println s!"USED {c}"
    for c in ← collectAxioms `probe do IO.println s!"AXIOM {c}"
  | _ => IO.println "USED __no_thm__"
"""

def verify(item):
    i, rec = item
    nm, proof = rec["name"], rec["proof"].strip()
    if not proof or nm not in exp:
        return (nm, "empty")
    e = exp[nm]
    src = "import Physlib\nimport QuantumInfo\n"
    if e["ups"]:
        src += "universe " + " ".join(e["ups"].split(",")) + "\n"
    src += f"set_option maxHeartbeats 1000000 in\ntheorem probe : {e['sig']} := {proof}\n" + TRACE
    fp = probe_dir / f"V_{cond}_{i}.lean"
    open(fp, "w").write(src)
    try:
        r = subprocess.run(["lake", "env", "lean", str(fp)], cwd=str(P),
                           capture_output=True, text=True, timeout=900)
    except subprocess.TimeoutExpired:
        return (nm, "timeout")
    if r.returncode != 0:
        return (nm, "fail")
    used = {l.split(" ", 1)[1] for l in r.stdout.splitlines() if l.startswith("USED ")}
    axioms = {l.split(" ", 1)[1] for l in r.stdout.splitlines() if l.startswith("AXIOM ")}
    if "sorryAx" in used or "sorryAx" in axioms:
        return (nm, "sorry")
    if nm in used:
        return (nm, "self-cheat")
    return (nm, "SOLVED")

with ThreadPoolExecutor(args.workers) as ex:
    results = list(ex.map(verify, enumerate(recs)))

n = len(results)
solved = [nm for nm, v in results if v == "SOLVED"]
from collections import Counter
print(f"=== {args.jsonl} (cond={cond}, n={n}) ===")
print("verdicts:", dict(Counter(v for _, v in results)))
print(f"SOLVE RATE: {len(solved)}/{n} = {100*len(solved)/max(n,1):.1f}%")
for nm, v in results:
    print(f"  {v:10s} {nm}")
