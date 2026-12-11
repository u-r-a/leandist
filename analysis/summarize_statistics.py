#!/usr/bin/env python3
"""Reproduce uncertainty, paired comparisons, budgets, and solve@4 controls."""

import argparse
import json
import math
import random
import re
from collections import Counter, defaultdict
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]

parser = argparse.ArgumentParser()
parser.add_argument("--artifact-dir", type=Path, default=ROOT)
parser.add_argument("--bootstrap-reps", type=int, default=20_000)
parser.add_argument("--bootstrap-seed", type=int, default=20260903)
args = parser.parse_args()
root = args.artifact_dir


def verified_set(path):
    return {
        match.group(1)
        for match in re.finditer(
            r"^\s+SOLVED\s+(\S+)", path.read_text(), re.MULTILINE
        )
    }


def grade_sets(path):
    by_source = defaultdict(lambda: {"valid": set(), "clean": set(), "affected": set()})
    if not path.exists():
        return by_source
    for line in path.read_text().splitlines():
        row = json.loads(line)
        group = by_source[row["src"]]
        group["valid"].add(row["name"])
        if row["descendant_free"]:
            group["clean"].add(row["name"])
        else:
            group["affected"].add(row["name"])
    return by_source


def exact_mcnemar(a, b, universe):
    a_only = sum(name in a and name not in b for name in universe)
    b_only = sum(name in b and name not in a for name in universe)
    discordant = a_only + b_only
    if discordant == 0:
        p_value = 1.0
    else:
        tail = sum(math.comb(discordant, i) for i in range(min(a_only, b_only) + 1))
        p_value = min(1.0, 2.0 * tail / (2**discordant))
    return {"a_only": a_only, "b_only": b_only, "exact_two_sided_p": p_value}


def wilson(successes, total, z=1.959963984540054):
    if total == 0:
        return None
    proportion = successes / total
    denominator = 1 + z * z / total
    center = (proportion + z * z / (2 * total)) / denominator
    radius = (
        z
        * math.sqrt(proportion * (1 - proportion) / total + z * z / (4 * total**2))
        / denominator
    )
    return [center - radius, center + radius]


def percentile(values, probability):
    ordered = sorted(values)
    index = probability * (len(ordered) - 1)
    lower = math.floor(index)
    upper = math.ceil(index)
    if lower == upper:
        return ordered[lower]
    weight = index - lower
    return ordered[lower] * (1 - weight) + ordered[upper] * weight


def cluster_bootstrap_difference(a, b, universe, module_of, reps, seed):
    clusters = defaultdict(list)
    for name in universe:
        clusters[module_of[name]].append(name)
    labels = sorted(clusters)
    rng = random.Random(seed)
    draws = []
    for _ in range(reps):
        sampled = [rng.choice(labels) for _ in labels]
        numerator = 0
        denominator = 0
        for label in sampled:
            members = clusters[label]
            numerator += sum((name in a) - (name in b) for name in members)
            denominator += len(members)
        draws.append(numerator / denominator)
    return [percentile(draws, 0.025), percentile(draws, 0.975)]


experiment_rows = [
    line.split("\t")
    for line in (root / "benchmark" / "physlean_exp200.tsv").read_text().splitlines()
]
targets = [row[0] for row in experiment_rows]
target_set = set(targets)
first_50 = set(targets[:50])

module_of = {}
eligible = 0
module_counts = Counter()
for line in (root / "benchmark" / "physlean_bench.tsv").read_text().splitlines():
    parts = line.split("\t")
    if len(parts) != 4:
        continue
    if len([item for item in parts[2].split(",") if item]) >= 2 and len(parts[3]) < 1500:
        eligible += 1
    if parts[0] in target_set:
        module_of[parts[0]] = parts[1]
        module_counts[parts[1]] += 1

verification = root / "verification"
valid = {
    "none": verified_set(verification / "verify_none.log"),
    "passive": verified_set(verification / "verify_passive.log"),
    "gold": verified_set(verification / "verify_oracle.log"),
    "agentic": verified_set(verification / "verify_agentic.log"),
    "replication": verified_set(verification / "verify_agentic_codev200.log"),
}

main_grades = grade_sets(root / "grading" / "grades_main_full_graph.jsonl")
replication_grades = grade_sets(root / "grading" / "grades_replication_full_graph.jsonl")
attempt_grades = grade_sets(root / "grading" / "grades_attempts_full_graph.jsonl")
clean = {
    "none": main_grades["ladder_none.jsonl"]["clean"],
    "passive": main_grades["ladder_passive.jsonl"]["clean"],
    "gold": main_grades["ladder_oracle.jsonl"]["clean"],
    "agentic": main_grades["ladder_agentic.jsonl"]["clean"],
    "replication": replication_grades["ladder_agentic_codev200.jsonl"]["clean"],
}


def comparison(a_name, b_name, metric, success_sets):
    a = success_sets[a_name]
    b = success_sets[b_name]
    result = {
        "a": a_name,
        "b": b_name,
        "metric": metric,
        "a_rate": len(a) / len(targets),
        "b_rate": len(b) / len(targets),
        "difference_a_minus_b": (len(a) - len(b)) / len(targets),
    }
    result.update(exact_mcnemar(a, b, targets))
    result["module_cluster_bootstrap_95ci_difference"] = cluster_bootstrap_difference(
        a,
        b,
        targets,
        module_of,
        args.bootstrap_reps,
        args.bootstrap_seed,
    )
    return result


comparisons = []
for metric, sets in (("library_valid", valid), ("descendant_free", clean)):
    comparisons.append(comparison("passive", "gold", metric, sets))
    comparisons.append(comparison("agentic", "gold", metric, sets))

descendant_intervals = {}
for condition in ("passive", "agentic", "replication"):
    affected = len(valid[condition]) - len(clean[condition])
    descendant_intervals[condition] = {
        "affected": affected,
        "verified": len(valid[condition]),
        "share": affected / len(valid[condition]),
        "wilson_95ci": wilson(affected, len(valid[condition])),
    }

token_coverage = {}
for condition, filename in {
    "none": "ladder_none.jsonl",
    "passive": "ladder_passive.jsonl",
    "gold": "ladder_oracle.jsonl",
    "agentic": "ladder_agentic.jsonl",
}.items():
    rows = [json.loads(line) for line in (root / "telemetry" / filename).read_text().splitlines()]
    tokens = [row["tokens"] for row in rows if isinstance(row.get("tokens"), (int, float))]
    token_coverage[condition] = {
        "logged": len(tokens),
        "total": len(rows),
        "mean_over_logged": sum(tokens) / len(tokens),
    }


def solve_at_four(condition):
    source = "oracle" if condition == "gold" else condition
    base = valid[condition] & first_50
    attempts = [base]
    clean_attempts = [clean[condition] & first_50]
    for suffix in ("a2", "a3", "a4"):
        attempts.append(verified_set(verification / f"verify_{source}_{suffix}.log"))
        clean_attempts.append(attempt_grades[f"ladder_{source}_{suffix}.jsonl"]["clean"])
    valid_union = set().union(*attempts)
    clean_union = set().union(*clean_attempts)
    return {
        "targets": 50,
        "attempts": 4,
        "library_valid": len(valid_union),
        "descendant_free": len(clean_union),
    }


output = {
    "target_selection": {
        "eligible_frame": eligible,
        "selected": len(targets),
        "selection_stages": [
            {"seed": 1, "wanted": 50, "candidates_tried": 90},
            {"seed": 2, "wanted": 150, "candidates_tried": 240},
        ],
        "modules": len(module_counts),
        "largest_module_cluster": max(module_counts.values()),
    },
    "comparisons": comparisons,
    "descendant_use_intervals": descendant_intervals,
    "token_coverage": token_coverage,
    "four_attempt_controls_first_50": {
        "none": solve_at_four("none"),
        "passive": solve_at_four("passive"),
    },
    "scaffold_overlap": {
        "library_valid_intersection": len(valid["agentic"] & valid["replication"]),
        "main_only": len(valid["agentic"] - valid["replication"]),
        "replication_only": len(valid["replication"] - valid["agentic"]),
        "descendant_free_intersection": len(clean["agentic"] & clean["replication"]),
        "main_only_descendant_free": len(clean["agentic"] - clean["replication"]),
        "replication_only_descendant_free": len(clean["replication"] - clean["agentic"]),
    },
}
print(json.dumps(output, indent=2, sort_keys=True))
