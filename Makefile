.PHONY: test pg-start pg-stop seed plug-test corpus clean secret-scan

PY := .venv/bin/python

pg-start:
	scripts/pg.sh pg_ctl -l pg/server.log -w start

pg-stop:
	scripts/pg.sh pg_ctl stop -m fast

seed:
	$(PY) -m lockdress_py.cli seed

test:
	npm run typecheck && mkdir -p coverage && npm test
	$(PY) -m pytest -q --cov --cov-report=xml:coverage/coverage.xml

corpus:
	$(PY) -m lockdress_py.cli corpus --scale 1m

plug-test:
	$(PY) scripts/plug_test.py

clean:
	$(PY) -m lockdress_py.cli clean

secret-scan:
	scripts/secret_scan.sh
