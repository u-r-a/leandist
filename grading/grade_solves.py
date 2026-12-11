#!/usr/bin/env python3
"""Grade verified proofs against the all-declaration PhysLib dependency graph.

Edges use the exporter's all_deps column, including Lean's structural
references for inductives and recursors. Generated-proof evidence is taken
from the elaborated value of `probe`; the target statement itself is not
counted as evidence.

Usage:
  PHYSLEAN_DIR=/path/to/physlib ./grade_solves.py \
    ../telemetry/ladder_agentic.jsonl --output grades_agentic_full_graph.jsonl

The command fails closed: a timeout, nonzero Lean exit, missing trace, missing
verification log, or output-row mismatch makes the whole grading run fail.
"""

import argparse
import json
import os
import re
import subprocess
import sys
from collections import defaultdict, deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
BENCHMARK = ROOT / "benchmark"

parser = argparse.ArgumentParser()
parser.add_argument("jsonl", nargs="+")
parser.add_argument(
    "--physlean-dir",
    default=os.environ.get("PHYSLEAN_DIR", ""),
    help="PhysLib checkout (or set PHYSLEAN_DIR)",
)
parser.add_argument("--verification-dir", default=str(ROOT / "verification"))
parser.add_argument("--graph", default=str(BENCHMARK / "physlean_graph.tsv"))
parser.add_argument("--output", default="-", help="JSONL output path or -")
parser.add_argument("--workers", type=int, default=3)
args = parser.parse_args()
if not args.physlean_dir:
    parser.error("--physlean-dir or PHYSLEAN_DIR is required")

physlib_dir = Path(args.physlean_dir).resolve()
verification_dir = Path(args.verification_dir).resolve()
graph_path = Path(args.graph).resolve()


def load_graph(path):
    adjacency = defaultdict(set)
    project_names = set()
    with path.open() as handle:
        header = next(handle).rstrip("\n").split("\t")
        required = {"name", "kind", "module", "internal", "all_deps"}
        if not required.issubset(header):
            raise ValueError(f"graph lacks columns: {sorted(required - set(header))}")
        col = {name: i for i, name in enumerate(header)}
        for line in handle:
            parts = line.rstrip("\n").split("\t")
            name = parts[col["name"]]
            project_names.add(name)
            adjacency[name].update(filter(None, parts[col["all_deps"]].split(",")))
    reverse = defaultdict(set)
    for source, targets in adjacency.items():
        for target in targets:
            reverse[target].add(source)
    return adjacency, reverse, project_names


def distances(start, adjacency):
    result = {start: 0}
    queue = deque([start])
    while queue:
        node = queue.popleft()
        for neighbor in adjacency.get(node, ()):
            if neighbor not in result:
                result[neighbor] = result[node] + 1
                queue.append(neighbor)
    return result


ancestors, descendants, project_names = load_graph(graph_path)

experiment = {}
with (BENCHMARK / "physlean_exp200.tsv").open() as handle:
    for line in handle:
        parts = line.rstrip("\n").split("\t")
        if len(parts) == 4:
            experiment[parts[0]] = {"universes": parts[1], "signature": parts[3]}

trace_command = r"""
open Lean Elab Command in
run_cmd do
  let env <- getEnv
  match env.find? `probe with
  | some (.thmInfo ti) =>
    IO.println "TRACE_BEGIN"
    for c in ti.value.getUsedConstants do IO.println s!"USED {c}"
    for c in ← collectAxioms `probe do IO.println s!"AXIOM {c}"
    IO.println "TRACE_END"
  | _ => IO.println "TRACE_MISSING"
"""

probe_dir = physlib_dir / "gprobes"
probe_dir.mkdir(exist_ok=True)


def verification_log_for(path):
    return verification_dir / path.name.replace("ladder_", "verify_").replace(
        ".jsonl", ".log"
    )


def verified_solves(path, targets):
    log_path = verification_log_for(path)
    if not log_path.exists():
        raise FileNotFoundError(f"missing verification log: {log_path}")
    verdicts = {}
    for number, line in enumerate(log_path.read_text().splitlines(), 1):
        if not line.strip() or not line[0].isspace():
            continue
        match = re.fullmatch(r"\s+(SOLVED|fail|self-cheat|empty|timeout|sorry)\s+(\S+)\s*", line)
        if not match:
            raise ValueError(f"{log_path}:{number}: invalid verdict row")
        verdict, target = match.groups()
        if target in verdicts:
            raise ValueError(f"{log_path}:{number}: duplicate verdict for {target}")
        verdicts[target] = verdict
    if verdicts.keys() != targets:
        missing = sorted(targets - verdicts.keys())
        extra = sorted(verdicts.keys() - targets)
        raise ValueError(f"{log_path}: verdict targets differ from input: missing={missing}, extra={extra}")
    return {name for name, verdict in verdicts.items() if verdict == "SOLVED"}


jobs = []
sources = set()
for jsonl_arg in args.jsonl:
    path = Path(jsonl_arg).resolve()
    if path.name in sources:
        raise ValueError(f"duplicate input filename: {path.name}")
    sources.add(path.name)
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    targets = {row["name"] for row in rows}
    if not rows or len(targets) != len(rows):
        raise ValueError(f"{path}: expected a nonempty input with one row per target")
    solved = verified_solves(path, targets)
    for row in rows:
        target = row["name"]
        if target in solved:
            if target not in experiment or not row.get("proof", "").strip():
                raise ValueError(f"{path}: verified target lacks a benchmark statement or proof: {target}")
            jobs.append((target, row["proof"], path.name))


def grade(index_job):
    index, (target, proof, source_file) = index_job
    item = experiment[target]
    universes = item["universes"]
    universes_line = (
        "universe " + " ".join(universes.split(",")) + "\n" if universes else ""
    )
    source = (
        "import Physlib\nimport QuantumInfo\n"
        + universes_line
        + "set_option maxHeartbeats 1000000 in\n"
        + "theorem probe : "
        + item["signature"]
        + " := "
        + proof
        + "\n"
        + trace_command
    )
    probe_path = probe_dir / f"G_full_{index}.lean"
    probe_path.write_text(source)
    try:
        result = subprocess.run(
            ["lake", "env", "lean", str(probe_path)],
            cwd=physlib_dir,
            capture_output=True,
            text=True,
            timeout=600,
        )
    except subprocess.TimeoutExpired as error:
        return None, f"{target}: Lean timeout ({error.timeout}s)"
    if result.returncode != 0:
        tail = (result.stdout + "\n" + result.stderr)[-1000:]
        return None, f"{target}: Lean exit {result.returncode}: {tail}"
    if "TRACE_BEGIN" not in result.stdout or "TRACE_END" not in result.stdout:
        return None, f"{target}: missing complete proof-term trace"

    used = {
        line.split(" ", 1)[1].strip()
        for line in result.stdout.splitlines()
        if line.startswith("USED ")
    }
    axioms = {
        line.split(" ", 1)[1].strip()
        for line in result.stdout.splitlines()
        if line.startswith("AXIOM ")
    }
    if "sorryAx" in used or "sorryAx" in axioms:
        return None, f"{target}: verified proof contains sorryAx"
    if target in used:
        return None, f"{target}: verified proof directly uses target"

    used_project = used & project_names
    ancestor_distance = distances(target, ancestors)
    descendant_distance = distances(target, descendants)
    used_ancestors = {
        name: ancestor_distance[name]
        for name in used_project
        if ancestor_distance.get(name, 0) > 0
    }
    used_descendants = {
        name: descendant_distance[name]
        for name in used_project
        if descendant_distance.get(name, 0) > 0
    }
    used_unrelated = sorted(
        used_project - used_ancestors.keys() - used_descendants.keys()
    )
    record = {
        "name": target,
        "src": source_file,
        "used_project": sorted(used_project),
        "used_ancestors": dict(sorted(used_ancestors.items())),
        "used_descendants": dict(sorted(used_descendants.items())),
        "used_unrelated": used_unrelated,
        "axioms": sorted(axioms),
        "descendant_free": not used_descendants,
    }
    return record, None


with ThreadPoolExecutor(args.workers) as executor:
    results = list(executor.map(grade, enumerate(jobs)))

errors = [error for _, error in results if error]
rows = [row for row, error in results if row is not None and error is None]
if errors or len(rows) != len(jobs):
    for error in errors:
        print(f"ERROR {error}", file=sys.stderr)
    print(
        f"grading failed closed: expected {len(jobs)} rows, produced {len(rows)}",
        file=sys.stderr,
    )
    sys.exit(1)

payload = "".join(json.dumps(row, sort_keys=True) + "\n" for row in rows)
if args.output == "-":
    sys.stdout.write(payload)
else:
    output_path = Path(args.output)
    output_path.write_text(payload)
    print(f"wrote {len(rows)} rows to {output_path}", file=sys.stderr)
