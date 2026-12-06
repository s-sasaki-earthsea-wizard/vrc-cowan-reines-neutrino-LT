.PHONY: install serve fonts pdf update-reveal test geant4-build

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
