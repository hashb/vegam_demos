.PHONY: bench bench-quick bench-ur5e bench-plots promo

bench:
	bash scripts/bench.sh all

bench-quick:
	bash scripts/bench.sh quick

bench-ur5e:
	bash scripts/bench.sh ur5e

bench-plots:
	bash scripts/bench.sh plots

promo:
	cd promo && npm ci && ./build.sh
