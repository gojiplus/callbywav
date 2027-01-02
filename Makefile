.PHONY: check ci-docker docs
check:
	ruff check .
	ruff format --check .
	pyright
	python -m pytest -q

docs:
	sphinx-build -W -b html docs docs/_build/html

ci-docker:
	docker run --rm -v "$(CURDIR):/source:ro" python:3.14-slim sh -c 'mkdir /tmp/project && cd /source && tar --exclude=.venv --exclude=.git --exclude=build --exclude=dist -cf - . | tar -xf - -C /tmp/project && cd /tmp/project && pip install uv && uv run --frozen --all-extras make check'
