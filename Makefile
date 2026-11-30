PYTHON ?= python3
VENV := .venv
PY := $(VENV)/bin/python

.PHONY: demo verify
$(VENV)/.ready: requirements.lock
	$(PYTHON) -m venv $(VENV)
	$(PY) -m pip install -r requirements.lock
	touch $@

demo: $(VENV)/.ready
	$(PY) serve.py

verify: $(VENV)/.ready
	$(PY) -m unittest discover -s tests -v
	$(PY) evaluate.py
