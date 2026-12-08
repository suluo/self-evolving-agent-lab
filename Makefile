PYTHON ?= python3
LAB_RUNTIME ?= ../always-on-agent
export PYTHONPATH := $(LAB_RUNTIME):$(CURDIR):$(PYTHONPATH)

.PHONY: test doctor list eval all adopt rollback clean

test:
	$(PYTHON) -m unittest discover -s tests -v

doctor:
	$(PYTHON) -m evolve_lab doctor --smoke

list:
	$(PYTHON) -m evolve_lab list

eval:
	$(PYTHON) -m evolve_lab eval --policy v1_quiet

all:
	$(PYTHON) -m evolve_lab eval-all

adopt:
	$(PYTHON) -m evolve_lab adopt --candidate v1_quiet

rollback:
	$(PYTHON) -m evolve_lab rollback

clean:
	rm -rf .lab
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
