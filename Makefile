.PHONY: lint test audit demo-tiny

DEMO_TINY_TIMEOUT_S ?= 900

lint:
	ruff check .
	python3 scripts/check_no_silent_except.py src/
	python3 scripts/check_no_emdash.py

test:
	PYTHONPATH=src python3 -m pytest -q

audit:
	python3 scripts/audit_licenses.py

# Resolve the pinned Python and dependencies from uv.lock. Keep each run in a
# fresh directory so the demo never deletes or overwrites an existing result.
# Four single-thread workers keep the fixed tiny workload within the time goal.
demo-tiny:
	@set -eu; \
	run_dir="$$(mktemp -d /tmp/dockseal-demo-tiny.XXXXXX)"; \
	printf 'Demo run directory: %s\n' "$$run_dir"; \
	timeout "$(DEMO_TINY_TIMEOUT_S)" uv run --locked dockseal run --config configs/tiny.yaml --cpu 1 --workers 4 --out "$$run_dir"; \
	uv run --locked dockseal verify --run-dir "$$run_dir"
