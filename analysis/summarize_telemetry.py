#!/usr/bin/env python3
"""Reproduce the aggregate statistics for the 200-problem codev/BM25 run."""

import argparse
import json
import re
import statistics
from pathlib import Path


def aggregate(rows):
    return {
        "n": len(rows),
        "median_searches": statistics.median(row["n_searches"] for row in rows),
        "mean_tokens": sum(row["tokens"] for row in rows) / len(rows),
    }


ap = argparse.ArgumentParser()
ap.add_argument(
    "--artifact-dir",
    type=Path,
    default=Path(__file__).resolve().parents[1],
)
args = ap.parse_args()
root = args.artifact_dir

verify_text = (root / "verification" / "verify_agentic_codev200.log").read_text()
verdict = {
    match.group(2): match.group(1)
    for match in re.finditer(
        r"^\s+(SOLVED|fail|self-cheat|empty|timeout|sorry)\s+(\S+)",
        verify_text,
        re.MULTILINE,
    )
}
rows = [
    json.loads(line)
    for line in (root / "telemetry" / "ladder_agentic_codev200.jsonl")
    .read_text()
    .splitlines()
]

search_logs = sorted((root / "telemetry" / "agentic_bm25_n200").glob("searches_*.jsonl"))
search_events = 0
events_with_multiple_results = 0
target_leaf_probes = 0
chains_with_exact_repeat = 0
for path in search_logs:
    target = path.stem.removeprefix("searches_").rsplit(".", 1)[-1].casefold()
    events = [json.loads(line) for line in path.read_text().splitlines()]
    queries = [event["query"] for event in events]
    events_with_multiple_results += sum(event["n_results"] > 1 for event in events)
    search_events += len(queries)
    target_leaf_probes += any(target in query.casefold() for query in queries)
    chains_with_exact_repeat += len(set(queries)) < len(queries)

solved = [row for row in rows if verdict.get(row["name"]) == "SOLVED"]
compiler_fail = [row for row in rows if verdict.get(row["name"]) == "fail"]
all_unsolved = [row for row in rows if verdict.get(row["name"]) != "SOLVED"]

summary = {
    "problems": len(rows),
    "search_events": search_events,
    "events_with_multiple_results": events_with_multiple_results,
    "median_searches": statistics.median(row["n_searches"] for row in rows),
    "mean_searches": sum(row["n_searches"] for row in rows) / len(rows),
    "target_leaf_probe_count": target_leaf_probes,
    "target_leaf_probe_rate": target_leaf_probes / len(search_logs),
    "chains_with_exact_repeat": chains_with_exact_repeat,
    "solved": aggregate(solved),
    "compiler_fail": aggregate(compiler_fail),
    "all_unsolved": aggregate(all_unsolved),
}
print(json.dumps(summary, indent=2, sort_keys=True))
