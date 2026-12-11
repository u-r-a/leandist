PYTHON ?= python3

.PHONY: check check-summaries regrade

check:
	$(PYTHON) -m json.tool ARTIFACT_CARD.json >/dev/null
	$(PYTHON) -c 'import ast, pathlib; [ast.parse(p.read_text(), filename=str(p)) for d in ("analysis", "grading", "harness") for p in pathlib.Path(d).rglob("*.py")]'
	sha256sum -c SHA256SUMS
	cd grading && sha256sum -c SHA256SUMS
	cd verification && sha256sum -c SHA256SUMS
	cd telemetry && sha256sum -c SHA256SUMS

check-summaries:
	@set -eu; tmpdir=$$(mktemp -d); \
	trap 'rm -r "$$tmpdir"' EXIT; \
	$(PYTHON) analysis/summarize_dependency_distance.py > "$$tmpdir/dependency.json"; \
	$(PYTHON) analysis/summarize_statistics.py > "$$tmpdir/statistics.json"; \
	$(PYTHON) analysis/summarize_telemetry.py > "$$tmpdir/telemetry.json"; \
	cmp analysis/dependency_distance_summary.json "$$tmpdir/dependency.json"; \
	cmp analysis/statistical_summary.json "$$tmpdir/statistics.json"; \
	cmp analysis/telemetry_summary.json "$$tmpdir/telemetry.json"

# Keep input order identical to the frozen JSONL for byte-for-byte comparison.
regrade:
	$(PYTHON) grading/grade_solves.py telemetry/ladder_none.jsonl telemetry/ladder_passive.jsonl \
		telemetry/ladder_oracle.jsonl telemetry/ladder_agentic.jsonl \
		--output grading/grades_main_full_graph.rebuilt.jsonl
	cmp grading/grades_main_full_graph.jsonl grading/grades_main_full_graph.rebuilt.jsonl
	$(PYTHON) grading/grade_solves.py telemetry/ladder_agentic_codev200.jsonl \
		--output grading/grades_replication_full_graph.rebuilt.jsonl
	cmp grading/grades_replication_full_graph.jsonl grading/grades_replication_full_graph.rebuilt.jsonl
	$(PYTHON) grading/grade_solves.py telemetry/ladder_none_a[234].jsonl telemetry/ladder_passive_a[234].jsonl \
		--output grading/grades_attempts_full_graph.rebuilt.jsonl
	cmp grading/grades_attempts_full_graph.jsonl grading/grades_attempts_full_graph.rebuilt.jsonl
	$(MAKE) check-summaries
