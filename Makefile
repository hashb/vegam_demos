.PHONY: bench bench-quick bench-both bench-both-quick bench-ur5e bench-constraints bench-constraints-stepped bench-plots promo fuzz fuzz-quick fuzz-both fuzz-both-quick fuzz-plots fuzz-1m fuzz-1m-quick fuzz-1m-both fuzz-1m-both-quick fuzz-1m-plots fuzz-all-both fuzz-serve fuzz-case

PUBLISH_FLAG := $(if $(filter 1 true yes,$(PUBLISH)),--publish,)
STEPPED_FLAG := $(if $(filter 1 true yes,$(STEPPED)),--stepped,)

bench:
	bash scripts/bench.sh all $(PUBLISH_FLAG)

bench-quick:
	bash scripts/bench.sh quick

bench-both:
	bash scripts/bench.sh both $(PUBLISH_FLAG)

bench-both-quick:
	bash scripts/bench.sh both-quick

bench-ur5e:
	bash scripts/bench.sh ur5e $(PUBLISH_FLAG)

bench-constraints:
	bash scripts/bench.sh constraints $(PUBLISH_FLAG) $(STEPPED_FLAG)

bench-constraints-stepped:
	bash scripts/bench.sh constraints --stepped $(PUBLISH_FLAG)

bench-plots:
	bash scripts/bench.sh plots

promo:
	cd promo && npm ci && ./build.sh

fuzz:
	bash scripts/fuzz.sh all $(PUBLISH_FLAG)

fuzz-quick:
	bash scripts/fuzz.sh quick

fuzz-both:
	bash scripts/fuzz.sh both $(PUBLISH_FLAG)

fuzz-both-quick:
	bash scripts/fuzz.sh both-quick

fuzz-plots:
	bash scripts/fuzz.sh plots

fuzz-1m:
	bash scripts/fuzz.sh 1m $(PUBLISH_FLAG)

fuzz-1m-quick:
	bash scripts/fuzz.sh 1m-quick

fuzz-1m-both:
	bash scripts/fuzz.sh 1m-both $(PUBLISH_FLAG)

fuzz-1m-both-quick:
	bash scripts/fuzz.sh 1m-both-quick

fuzz-1m-plots:
	bash scripts/fuzz.sh 1m-plots

fuzz-all-both:
	bash scripts/fuzz.sh all-both $(PUBLISH_FLAG)

fuzz-serve:
	bash scripts/fuzz.sh serve

fuzz-case:
	bash scripts/fuzz.sh case $(ID)
