.PHONY: install serve test geant4-build

## install: sync locked Python and slide dependencies
install:
	mise exec -- sh -c 'uv sync --locked --python "$$(command -v python)"'
	cd slides-jp && mise exec -- npm ci --ignore-scripts

## serve: preview slides locally
serve:
	cd slides-jp && mise exec -- npm start -- --host 127.0.0.1

## test: run pylogic unit tests
test:
	mise exec -- sh -c 'uv run --locked --python "$$(command -v python)" pytest simulation/pylogic/tests'

## geant4-build: build the Geant4 detector response simulation via Docker
geant4-build:
	docker build -t cowan-reines-sim simulation/geant4
