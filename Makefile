.PHONY: lint test audit demo-tiny

lint:
	ruff check .
	python3 scripts/check_no_silent_except.py src/
	python3 scripts/check_no_emdash.py

test:
	PYTHONPATH=src python3 -m pytest -q

audit:
	python3 scripts/audit_licenses.py

# Available after the Stage 3 tiny configuration and pipeline are implemented.
demo-tiny:
	dockseal run --config configs/tiny.yaml --out /tmp/dockseal_tiny
