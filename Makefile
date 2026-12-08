PYTHON ?= python3
LAB_RUNTIME ?= ../always-on-agent
export PYTHONPATH := $(LAB_RUNTIME):$(CURDIR):$(PYTHONPATH)

.PHONY: test doctor list eval all adopt rollback clean check-python

check-python:
	@$(PYTHON) -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else "Python >= 3.11 required (have %s)" % sys.version.split()[0])'

test: check-python
	$(PYTHON) -m unittest discover -s tests -v

doctor: check-python
	$(PYTHON) -m evolve_lab doctor --smoke

list:
	$(PYTHON) -m evolve_lab list

eval: check-python
	$(PYTHON) -m evolve_lab eval --policy v1_quiet --repeat 2

all: check-python
	$(PYTHON) -m evolve_lab eval-all --repeat 2

adopt:
	$(PYTHON) -m evolve_lab adopt --candidate v1_quiet

rollback:
	$(PYTHON) -m evolve_lab rollback

clean:
	rm -rf .lab
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
