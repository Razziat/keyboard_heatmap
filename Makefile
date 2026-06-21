.PHONY: dev dev-no-collector install-linux smoke

dev:
	python3 -m keyboard_heatmap

dev-no-collector:
	python3 -m keyboard_heatmap --no-collector

install-linux:
	python3 -m pip install -r requirements-linux.txt

smoke:
	python3 scripts/smoke_test.py
	python3 scripts/server_smoke_test.py
