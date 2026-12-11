#!/usr/bin/env python3
"""Reproduce the deterministic two-stage LeanDist-200 target selection.

The pilot selected 50 compile-gated targets after shuffling the 3,401 eligible
targets with seed 1. The extension removed those targets, shuffled with seed 2,
and selected 150 further compile-gated targets. Parallel compilation preserves
input order; each stage retains the first requested number of successful rows.
"""

import argparse
import os
import random
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
BENCHMARK = ROOT / "benchmark"

parser = argparse.ArgumentParser()
parser.add_argument(
    "--physlean-dir",
    default=os.environ.get("PHYSLEAN_DIR", ""),
    help="pinned PhysLib checkout (or set PHYSLEAN_DIR)",
)
parser.add_argument("--workers", type=int, default=8)
parser.add_argument("--batch-size", type=int, default=30)
parser.add_argument("--output", type=Path, default=BENCHMARK / "physlean_exp200.rebuilt.tsv")
parser.add_argument(
    "--check-frozen",
    action="store_true",
    help="fail unless selected names equal benchmark/physlean_exp200.tsv",
)
args = parser.parse_args()
if not args.physlean_dir:
    parser.error("--physlean-dir or PHYSLEAN_DIR is required")

physlib_dir = Path(args.physlean_dir).resolve()
probe_dir = physlib_dir / "selection_probes"
probe_dir.mkdir(exist_ok=True)

bench = {}
bench_order = []
for line in (BENCHMARK / "physlean_bench.tsv").read_text().splitlines():
    parts = line.split("\t")
    if len(parts) != 4:
        continue
    bench[parts[0]] = parts
    bench_order.append(parts[0])

posable = {}
for line in (BENCHMARK / "physlean_posable.tsv").read_text().splitlines():
    parts = line.split("\t")
    if len(parts) == 3:
        posable[parts[0]] = parts

eligible = [
    name
    for name in bench_order
    if name in posable
    and len([premise for premise in bench[name][2].split(",") if premise]) >= 2
    and len(posable[name][2]) < 1500
]


def compile_candidate(index_name):
    index, name = index_name
    _, universes, signature = posable[name]
    universe_line = (
        "universe " + " ".join(universes.split(",")) + "\n" if universes else ""
    )
    source = (
        "import Physlib\nimport QuantumInfo\n"
        + universe_line
        + "theorem probe : "
        + signature
        + " := by sorry\n"
    )
    path = probe_dir / f"select_{index}.lean"
    path.write_text(source)
    try:
        result = subprocess.run(
            ["lake", "env", "lean", str(path)],
            cwd=physlib_dir,
            capture_output=True,
            text=True,
            timeout=300,
        )
    except subprocess.TimeoutExpired:
        return name, False
    return name, result.returncode == 0


def select_stage(candidates, seed, wanted, index_offset):
    shuffled = list(candidates)
    random.Random(seed).shuffle(shuffled)
    selected = []
    tried = 0
    for start in range(0, len(shuffled), args.batch_size):
        batch = shuffled[start : start + args.batch_size]
        indexed = [(index_offset + start + i, name) for i, name in enumerate(batch)]
        with ThreadPoolExecutor(args.workers) as executor:
            results = list(executor.map(compile_candidate, indexed))
        tried += len(batch)
        selected.extend(name for name, ok in results if ok)
        print(
            f"seed={seed}: tried={tried}, passing={len(selected)}/{wanted}",
            file=sys.stderr,
        )
        if len(selected) >= wanted:
            return selected[:wanted], tried
    raise RuntimeError(f"seed={seed}: only {len(selected)} of {wanted} targets passed")


pilot, pilot_tried = select_stage(eligible, seed=1, wanted=50, index_offset=0)
remaining = [name for name in eligible if name not in set(pilot)]
extension, extension_tried = select_stage(
    remaining, seed=2, wanted=150, index_offset=len(eligible)
)
selected = pilot + extension

rows = []
for name in selected:
    _, universes, signature = posable[name]
    gold = bench[name][2]
    rows.append("\t".join((name, universes, gold, signature)))
args.output.write_text("\n".join(rows) + "\n")

if args.check_frozen:
    frozen = [
        line.split("\t", 1)[0]
        for line in (BENCHMARK / "physlean_exp200.tsv").read_text().splitlines()
    ]
    if selected != frozen:
        first = next(
            (i for i, pair in enumerate(zip(selected, frozen)) if pair[0] != pair[1]),
            min(len(selected), len(frozen)),
        )
        raise RuntimeError(f"selection differs from frozen benchmark at row {first}")

print(
    f"selected={len(selected)} eligible={len(eligible)} "
    f"pilot_tried={pilot_tried} extension_tried={extension_tried}",
    file=sys.stderr,
)
