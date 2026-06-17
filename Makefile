.PHONY: dev dev-no-collector smoke

dev:
	python3 -m keyboard_heatmap

dev-no-collector:
	python3 -m keyboard_heatmap --no-collector

smoke:
	python3 scripts/smoke_test.py
	python3 scripts/server_smoke_test.py
