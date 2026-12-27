.PHONY: install serve fonts pdf update-reveal test geant4-build \
	zenodo-root zenodo-list zenodo-package zenodo-verify zenodo-draft zenodo-status zenodo-publish

# Where `make serve` listens; override on the command line, e.g. `make serve PORT=8080`.
# HOST=0.0.0.0 exposes the deck to the local network. These use `=`, not `?=`, so a
# HOST or PORT exported for another tool does not change where the deck is served.
PORT = 8000
HOST = 127.0.0.1

## install: sync locked Python dependencies (the slides need no install)
install:
	mise exec -- sh -c 'uv sync --locked --python "$$(command -v python)"'

## serve: preview slides at http://127.0.0.1:8000 (PORT=, HOST= to change; Ctrl-C to stop)
serve:
	python3 -m http.server $(PORT) --bind $(HOST) --directory slides-jp

## fonts: subset the vendored web fonts to the characters used in slides-jp/index.html
fonts:
	scripts/subset-fonts.sh

## pdf: export the slides to slides-jp/slides-jp.pdf with decktape (DECKTAPE_ARGS to change its options)
pdf:
	$(MAKE) -C slides-jp slides-jp

## update-reveal: vendor reveal.js's dist/ and plugin/ from its npm release into slides-jp/vendor/reveal.js
update-reveal:
	scripts/update-reveal.sh

## test: run pylogic unit tests
test:
	mise exec -- sh -c 'uv run --locked --python "$$(command -v python)" pytest simulation/pylogic/tests'

## geant4-build: build the Geant4 detector response simulation via Docker
geant4-build:
	docker build --platform linux/arm64 -t cowan-reines-sim:11.4.3 simulation/geant4

# --- Dataset on Zenodo (zenodo/README.md) -----------------------------------------------------
# ZENODO_RAW is the directory that holds the raw runs themselves. The build stops at links inside
# a source, so when data/raw holds links to a network share, give the directory on the share.
# ZENODO_OUT needs about 3 GB; data/zenodo may be a link to the share as well.
ZENODO_VERSION ?= v0.1.0
ZENODO_DATASET ?= cowan-reines-v1
ZENODO_RAW     ?= data/raw
ZENODO_ROOT    ?= .cache/zenodo-root
ZENODO_OUT     ?= data/zenodo/$(ZENODO_DATASET)
ZENODO_ENV     ?= sandbox
ZENODO_ARGS    ?=

ZENODO_TOOL = uvx --from git+https://github.com/s-sasaki-earthsea-wizard/zenodo-dataset-publisher@$(ZENODO_VERSION) zenodo-dataset
ZENODO_CONFIG = --config "zenodo/$(ZENODO_DATASET)/dataset.toml"

## zenodo-root: link the raw runs (ZENODO_RAW) and data/results into one root for the dataset
zenodo-root:
	@test -d "$(ZENODO_RAW)" || { echo "no such directory: $(ZENODO_RAW) (set ZENODO_RAW)" >&2; exit 1; }
	mkdir -p "$(ZENODO_ROOT)"
	ln -sfn "$(abspath $(ZENODO_RAW))" "$(ZENODO_ROOT)/raw"
	ln -sfn "$(abspath data/results)" "$(ZENODO_ROOT)/results"

## zenodo-list: count the files that go into each archive of the dataset
zenodo-list: zenodo-root
	$(ZENODO_TOOL) list $(ZENODO_CONFIG) --root "$(ZENODO_ROOT)"

## zenodo-package: build the dataset in ZENODO_OUT (ZENODO_ARGS=--resume keeps finished archives)
zenodo-package: zenodo-root
	$(ZENODO_TOOL) build $(ZENODO_CONFIG) --root "$(ZENODO_ROOT)" --out-dir "$(ZENODO_OUT)" $(ZENODO_ARGS)

## zenodo-verify: read the package back and check every checksum
zenodo-verify:
	$(ZENODO_TOOL) verify --out-dir "$(ZENODO_OUT)"

## zenodo-draft: create or update the draft on ZENODO_ENV (sandbox or production); publishes nothing
zenodo-draft:
	$(ZENODO_TOOL) draft $(ZENODO_CONFIG) --out-dir "$(ZENODO_OUT)" --env $(ZENODO_ENV)

## zenodo-status: compare the draft on ZENODO_ENV with the package
zenodo-status:
	$(ZENODO_TOOL) status $(ZENODO_CONFIG) --out-dir "$(ZENODO_OUT)" --env $(ZENODO_ENV)

## zenodo-publish: publish the draft (CONFIRM=<id> SUMS_SHA256=<sha256>); the DOI cannot be undone
zenodo-publish:
	$(ZENODO_TOOL) publish $(ZENODO_CONFIG) --out-dir "$(ZENODO_OUT)" --env $(ZENODO_ENV) \
	  --confirm "$(CONFIRM)" --sums-sha256 "$(SUMS_SHA256)"
