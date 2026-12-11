#!/usr/bin/env python3
"""Summarize exact distances in the all-project-declaration dependency graph.

The all_deps graph includes type, stored-value and structural references.
For target t, a used declaration u is an ancestor when t reaches u and a
released-proof descendant when u reaches t. The latter relation is relative to
the pinned compiled artifact; it is not a reconstruction of source chronology.
"""

import json
from collections import Counter, defaultdict, deque
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
GRAPH = ROOT / "benchmark" / "physlean_graph.tsv"
GRADING = ROOT / "grading"


def load_graph():
    ancestors = defaultdict(set)
    type_value = {}
    metadata = {}
    type_edges = 0
    value_edges = 0
    with GRAPH.open() as handle:
        header = next(handle).rstrip("\n").split("\t")
        col = {name: index for index, name in enumerate(header)}
        for line in handle:
            parts = line.rstrip("\n").split("\t")
            name = parts[col["name"]]
            deps = set(filter(None, parts[col["all_deps"]].split(",")))
            types = set(filter(None, parts[col["type_deps"]].split(",")))
            values = set(filter(None, parts[col["value_deps"]].split(",")))
            type_edges += len(types)
            value_edges += len(values)
            type_value[name] = types | values
            if not type_value[name] <= deps:
                raise ValueError(f"{name}: type or value dependency missing from all_deps")
            ancestors[name].update(deps)
            metadata[name] = {
                "kind": parts[col["kind"]],
                "internal": parts[col["internal"]] == "1",
            }
    return ancestors, type_value, metadata, type_edges, value_edges


def reverse_graph(graph):
    reverse = defaultdict(set)
    for name, deps in graph.items():
        for dep in deps:
            reverse[dep].add(name)
    return reverse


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


def summarize(rows, ancestors, descendants, metadata):
    summary = {
        "verified_proofs": 0,
        "descendant_free_proofs": 0,
        "proofs_using_descendant": 0,
        "nearest_descendant_distance_by_proof": Counter(),
        "farthest_descendant_distance_by_proof": Counter(),
        "descendant_uses_by_distance": Counter(),
        "descendant_uses_by_kind": Counter(),
        "ancestor_uses_by_distance": Counter(),
        "unrelated_uses": 0,
    }
    cache = {}
    for row in rows:
        target = row["name"]
        if target not in cache:
            cache[target] = (
                distances(target, ancestors),
                distances(target, descendants),
            )
        ancestor_distance, descendant_distance = cache[target]
        used_descendant_distances = []
        for used in row["used_project"]:
            if descendant_distance.get(used, 0) > 0:
                distance = descendant_distance[used]
                summary["descendant_uses_by_distance"][distance] += 1
                summary["descendant_uses_by_kind"][metadata[used]["kind"]] += 1
                used_descendant_distances.append(distance)
            elif ancestor_distance.get(used, 0) > 0:
                summary["ancestor_uses_by_distance"][ancestor_distance[used]] += 1
            else:
                summary["unrelated_uses"] += 1

        summary["verified_proofs"] += 1
        if used_descendant_distances:
            summary["proofs_using_descendant"] += 1
            summary["nearest_descendant_distance_by_proof"][
                min(used_descendant_distances)
            ] += 1
            summary["farthest_descendant_distance_by_proof"][
                max(used_descendant_distances)
            ] += 1
        else:
            summary["descendant_free_proofs"] += 1

    for key in (
        "nearest_descendant_distance_by_proof",
        "farthest_descendant_distance_by_proof",
        "descendant_uses_by_distance",
        "descendant_uses_by_kind",
        "ancestor_uses_by_distance",
    ):
        summary[key] = {
            str(label): count for label, count in sorted(summary[key].items())
        }
    return summary


def load_rows(filename, source):
    rows = []
    path = GRADING / filename
    for line in path.read_text().splitlines():
        row = json.loads(line)
        if row["src"] == source:
            rows.append(row)
    return rows


def compare_type_value_distances(graph):
    reverse = reverse_graph(graph)
    checked = 0
    changed = 0
    for group in ("main", "replication", "attempts"):
        path = GRADING / f"grades_{group}_full_graph.jsonl"
        for line in path.read_text().splitlines():
            row = json.loads(line)
            target = row["name"]
            used = row["used_project"]
            ancestor = distances(target, graph)
            descendant = distances(target, reverse)
            cited_ancestors = {u: ancestor[u] for u in used if ancestor.get(u, 0) > 0}
            cited_descendants = {u: descendant[u] for u in used if descendant.get(u, 0) > 0}
            if (cited_ancestors != row["used_ancestors"]
                    or cited_descendants != row["used_descendants"]
                    or (not cited_descendants) != row["descendant_free"]):
                changed += 1
            checked += 1
    return {"grades_checked": checked, "grades_with_changed_distances_or_verdict": changed}


def main():
    ancestors, type_value, metadata, type_edges, value_edges = load_graph()
    descendants = reverse_graph(ancestors)
    selected_targets = {
        line.split("\t", 1)[0]
        for line in (ROOT / "benchmark" / "physlean_exp200.tsv").read_text().splitlines()
    }
    targets_in_cycles = []
    for target in sorted(selected_targets):
        nodes_reaching_target = distances(target, descendants)
        if any(dep in nodes_reaching_target for dep in ancestors.get(target, ())):
            targets_in_cycles.append(target)
    graph_summary = {
        "nodes": len(metadata),
        "visible_nodes": sum(not item["internal"] for item in metadata.values()),
        "internal_nodes": sum(item["internal"] for item in metadata.values()),
        "nodes_by_kind": dict(sorted(Counter(item["kind"] for item in metadata.values()).items())),
        "edges": sum(len(deps) for deps in ancestors.values()),
        "type_value_union_edges": sum(map(len, type_value.values())),
        "structural_only_edges": sum(len(deps - type_value[n]) for n, deps in ancestors.items()),
        "rows_with_structural_only_edges": sum(deps != type_value[n] for n, deps in ancestors.items()),
        "type_value_sensitivity": compare_type_value_distances(type_value),
        "type_edges": type_edges,
        "value_edges": value_edges,
        "selected_targets_in_cycles": targets_in_cycles,
    }
    conditions = {
        "none": ("grades_main_full_graph.jsonl", "ladder_none.jsonl"),
        "passive_bm25": ("grades_main_full_graph.jsonl", "ladder_passive.jsonl"),
        "static_reference": ("grades_main_full_graph.jsonl", "ladder_oracle.jsonl"),
        "agentic_main": ("grades_main_full_graph.jsonl", "ladder_agentic.jsonl"),
        "agentic_second_scaffold": (
            "grades_replication_full_graph.jsonl",
            "ladder_agentic_codev200.jsonl",
        ),
    }
    output = {
        "graph": graph_summary,
        "conditions": {
            name: summarize(load_rows(*location), ancestors, descendants, metadata)
            for name, location in conditions.items()
        },
    }
    print(json.dumps(output, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
