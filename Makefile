.PHONY: bench bench-quick bench-ur5e bench-plots promo fuzz fuzz-quick fuzz-plots fuzz-1m fuzz-1m-quick fuzz-1m-plots fuzz-serve fuzz-case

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

fuzz:
	bash scripts/fuzz.sh all

fuzz-quick:
	bash scripts/fuzz.sh quick

fuzz-plots:
	bash scripts/fuzz.sh plots

fuzz-1m:
	bash scripts/fuzz.sh 1m

fuzz-1m-quick:
	bash scripts/fuzz.sh 1m-quick

fuzz-1m-plots:
	bash scripts/fuzz.sh 1m-plots

fuzz-serve:
	bash scripts/fuzz.sh serve

fuzz-case:
	bash scripts/fuzz.sh case $(ID)
