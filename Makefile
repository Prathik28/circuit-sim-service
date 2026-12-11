# GF180_MODELS_DIR=/path/to/globalfoundries-pdk-libs-gf180mcu_fd_pr/models/ngspice
up:    ; docker compose up -d --build --scale worker=4
down:  ; docker compose down -v
test:
	docker build --target test -t circuit-sim-test .
	docker run --rm -v "$(GF180_MODELS_DIR):/models:ro" circuit-sim-test
bench:
	docker build --target run -t circuit-sim-service .
	python3 bench/bench.py
