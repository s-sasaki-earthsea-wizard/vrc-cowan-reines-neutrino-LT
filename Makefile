## install: sync Python deps (uv) and slide deps (npm)
install:
	uv sync
	cd slides-jp && npm install

## serve: preview slides locally
serve:
	cd slides-jp && npm start

## test: run pylogic unit tests
test:
	uv run --directory simulation/pylogic pytest

## geant4-build: build the Geant4 detector response simulation via Docker
geant4-build:
	docker build -t cowan-reines-sim simulation/geant4
