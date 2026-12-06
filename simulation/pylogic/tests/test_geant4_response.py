"""Deterministic conversion and accounting regressions for E05."""

import csv
import json
import math
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from cowan_reines.bundle_io import write_rows
from cowan_reines.coincidence import build_candidates
from cowan_reines.geant4_response import (
    EVENT_COLUMNS, PHOTON_COLUMNS, check_transport, integrate, manifest, response_summary,
)

EVENTS = ("source_event_id", "capture_status", "capture_time_rel_us")
DEPOSITS = ("deposit_id", "source_event_id", "detector_id", "time_rel_us", "edep_mev", "stage")
FLIGHT = ("source_event_id", "kinetic_mev", "energy_residual_mev", "momentum_residual_mev_c")
MASS = 0.51099895
CLI = Path(__file__).resolve().parents[3] / "scripts/extract_geant4_data.py"


def native(path, deposits):
    write_rows(path / "geant4_events.csv", EVENTS, [(i, "not_applicable", "") for i in range(8)])
    write_rows(path / "geant4_deposits.csv", DEPOSITS, deposits)
    return integrate(path, {"requested": 8, "deposits": len(deposits), "seed": 19})


def test_integration_and_event_denominator(tmp_path):
    rows = [
        (0, 0, "T0:L", 0.001, 0.125, "prompt"), (1, 0, "T0:L", 0.02, 0.125, "other"),
        (2, 0, "T0:R", 0, 0.3, "prompt"), (3, 1, "T0:L", 0, 0.15, "prompt"),
        (4, 1, "T0:R", 0, 0.5, "prompt"), (5, 2, "T0:L", 0, 0.15, "prompt"),
        (6, 2, "T0:R", 0, 0.511, "prompt"),
        (7, 3, "T0:L", math.nextafter(0.125, 0), 0.3, "prompt"),
        (8, 3, "T0:R", 0.125, 0.3, "prompt"),
        *((9 + j, 4, side, time, 0.3, "prompt") for j, (time, side) in
          enumerate((t, s) for t in (0, 0.125) for s in ("T0:L", "T0:R"))),
        (13, 5, "T0:R", 0, 0.3, "prompt"), (14, 7, "T0:L", 1, 0.3, "prompt"),
        (15, 7, "T0:R", 1, 0.3, "prompt"),
    ]
    observed, truth, totals = native(tmp_path, rows)
    assert observed.observations[0].hits[0].energy_mev == 0.25
    assert len(truth.events) == 8
    assert len([h for h in truth.hit_truth if h.hit_id == observed.observations[0].hits[0].hit_id]) == 2
    assert not observed.observations[7].hits
    candidates = [(o.observation_id, c) for o in observed.observations
                  for c in build_candidates(o.hits, duration_us=1, triad_ids=("T0",))]
    summary = response_summary(observed, totals, candidates)
    assert list(summary["flow"].values()) == [8, 6, 5, 4, 3]
    assert summary["tank_classes"] == {"zero": 1, "left_only": 0, "right_only": 1, "both": 6}
    assert summary["prompt"]["fraction"] == 3/8
    assert sum(c.classification == "prompt" for _, c in candidates) == 4
    assert native(tmp_path, list(reversed(rows)))[:2] == (observed, truth)
    relabeled = [(*row[:-1], "delayed") for row in rows]
    assert native(tmp_path, relabeled)[0] == observed


@pytest.mark.parametrize("rows", [
    [(0, 0, "T0:L", 0, 0.3, "prompt")] * 2,
    [(0, 8, "T0:R", 0, 0.3, "prompt")],
    [(0, 0, "Target", 0, 0.3, "prompt")],
    [(0, 0, "T0:L", 0, "nan", "prompt")],
    [(0, 0, "T0:L", -0.001, 0.3, "prompt")],
    [(0, 0, "T0:L", 0, 0, "prompt")],
])
def test_reject_invalid_native_steps(tmp_path, rows):
    with pytest.raises(ValueError):
        native(tmp_path, rows)


def test_require_completed_transport(tmp_path):
    with pytest.raises(FileNotFoundError):
        manifest(tmp_path)
    (tmp_path / "run.json").write_text('{"requested": 10, "completed": 9}')
    with pytest.raises(ValueError, match="Incomplete"):
        manifest(tmp_path)
    native(tmp_path, [])
    with pytest.raises(ValueError, match="events"):
        integrate(tmp_path, {"requested": 9, "deposits": 0})
    with pytest.raises(ValueError, match="Deposit count"):
        integrate(tmp_path, {"requested": 8, "deposits": 1})


def test_physics_checks_detect_lost_energy_and_wrong_photon_direction(tmp_path):
    mass = MASS
    run = {"requested": 1, "mode": "rest", "electron_mass_mev": mass}
    diag = [0, 0, 0, 0, 0, 0, 1, 0, "rest", "Target", 0, 0, 0,
            mass, mass, 0, 0, 0, mass, 0, 0, 0]
    gammas = [(0, 1, "rest", mass, 1, 0, 0), (0, 1, "rest", mass, -1, 0, 0)]
    write_rows(tmp_path / "diagnostics.csv", EVENT_COLUMNS, [diag])
    write_rows(tmp_path / "annihilation_photons.csv", PHOTON_COLUMNS, gammas)
    write_rows(tmp_path / "flight_checks.csv", FLIGHT, [])
    totals = np.array([[mass, 0]])
    assert check_transport(tmp_path, run, totals)["rest_annihilations"] == 1
    write_rows(tmp_path / "annihilation_photons.csv", PHOTON_COLUMNS, gammas[:1] * 2)
    with pytest.raises(ValueError, match="kinematics"):
        check_transport(tmp_path, run, totals)
    diag[13] = 0
    write_rows(tmp_path / "diagnostics.csv", EVENT_COLUMNS, [diag])
    with pytest.raises(ValueError, match="imbalance"):
        check_transport(tmp_path, run, totals)


@pytest.fixture
def moving_native(tmp_path):
    """One 2 MeV primary loses 1.5 MeV in the target and annihilates in flight."""
    path = tmp_path / "native"
    path.mkdir()
    run = {"requested": 1, "completed": 1, "deposits": 2, "seed": 19, "mode": "moving",
           "electron_mass_mev": MASS, "rng": "MTwistEngine", "model": "e05-v1",
           "geant4_version": "1143"}
    (path / "run.json").write_text(json.dumps(run))
    write_rows(path / "geant4_events.csv", EVENTS, [(0, "not_applicable", "")])
    left, right = 0.25, 0.375
    write_rows(path / "geant4_deposits.csv", DEPOSITS, [
        (0, 0, "T0:L", 0.01, left, "prompt"), (1, 0, "T0:R", 0.02, right, "prompt"),
    ])
    total = 2 * MASS + 0.5
    momentum = math.sqrt(0.5 * (0.5 + 2 * MASS))
    write_rows(path / "annihilation_photons.csv", PHOTON_COLUMNS, [
        (0, 1, "flight", (total + momentum) / 2, 1, 0, 0),
        (0, 1, "flight", (total - momentum) / 2, -1, 0, 0),
    ])
    write_rows(path / "flight_checks.csv", FLIGHT, [(0, 0.5, 0, 0)])
    write_rows(path / "diagnostics.csv", EVENT_COLUMNS, [
        (0, 1, 0, 0, 1, 0, 0, 2, "flight", "Target", 2, 0, 0,
         1.5, left, right, 0, total - left - right, left, 0, right, 0),
    ])
    return path


@pytest.mark.parametrize(("filename", "column", "value", "error"), [
    ("diagnostics.csv", "ux", 0, "Invalid primary direction"),
    ("diagnostics.csv", "kinetic_mev", 0, "Source configuration mismatch"),
    ("diagnostics.csv", "x_mm", 39, "Source configuration mismatch"),
    ("diagnostics.csv", "fate", "escaped", "Primary fate disagrees"),
    ("flight_checks.csv", "energy_residual_mev", -1.1e-6, "four-momentum"),
    ("flight_checks.csv", "momentum_residual_mev_c", 1.1e-6, "four-momentum"),
    ("geant4_deposits.csv", "edep_mev", 0.2, "Tank score mismatch"),
    ("diagnostics.csv", "right_ann_mev", 0.25, "Tank score mismatch"),
])
def test_moving_rejects_inconsistent_record(moving_native, filename, column, value, error):
    path = moving_native / filename
    with path.open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    rows[0][column] = value
    write_rows(path, rows[0].keys(), [row.values() for row in rows])
    run = manifest(moving_native)
    _, _, totals = integrate(moving_native, run)
    with pytest.raises(ValueError, match=error):
        check_transport(moving_native, run, totals)


@pytest.mark.parametrize("flight_ids", [[], [0, 0], [1]], ids=["missing", "extra", "wrong-event"])
def test_flight_checks_must_match_photon_pairs_per_event(moving_native, flight_ids):
    write_rows(moving_native / "flight_checks.csv", FLIGHT, [(eid, 0.5, 0, 0) for eid in flight_ids])
    run = manifest(moving_native)
    _, _, totals = integrate(moving_native, run)
    with pytest.raises(ValueError, match="In-flight samples disagree"):
        check_transport(moving_native, run, totals)


def test_moving_source_moments_detect_bias_and_lost_spread(tmp_path):
    # Cycling through the six unit axes gives each cosine mean 0 and mean square 1/3.
    axes = np.concatenate([np.eye(3), -np.eye(3)])
    rows = []
    for eid in range(1002):
        direction = axes[eid % 6]
        position = direction * [38, 500, 500]
        rows.append([eid, *position, *direction, 2, "escaped", "World", 0, 0, 0,
                     0, 0, 0, 0, 2 + 2 * MASS, 0, 0, 0, 0])
    run = {"mode": "moving", "requested": len(rows), "electron_mass_mev": MASS}
    totals = np.zeros((len(rows), 2))
    write_rows(tmp_path / "flight_checks.csv", FLIGHT, [])
    write_rows(tmp_path / "annihilation_photons.csv", PHOTON_COLUMNS, [])
    path = tmp_path / "diagnostics.csv"
    write_rows(path, EVENT_COLUMNS, rows)
    assert check_transport(tmp_path, run, totals)["primary_fates"] == {"escaped": len(rows)}

    # Preserve the second moment while biasing x, then restore the mean but lose its spread.
    x = EVENT_COLUMNS.index("x_mm")
    for transform in (abs, lambda _: 0):
        for row in rows:
            row[x] = transform(row[x])
        write_rows(path, EVENT_COLUMNS, rows)
        with pytest.raises(ValueError, match="Primary distribution moment"):
            check_transport(tmp_path, run, totals)


@pytest.mark.parametrize(("tanks", "overflow_error"), [
    (("T0:L",), "Single-tank"), (("T0:R",), "Single-tank"), (("T0:L", "T0:R"), "Tank"),
])
def test_histogram_includes_last_edge_and_rejects_overflow(tmp_path, tanks, overflow_error):
    rows = [(i, 0, tank, 0, 3.05, "prompt") for i, tank in enumerate(tanks)]
    observed, _, totals = native(tmp_path, rows)
    summary = response_summary(observed, totals, [])
    if len(tanks) == 2:
        assert summary["both_bins"] == [[60, 60, 1]]
    else:
        side = "left_only" if tanks == ("T0:L",) else "right_only"
        assert summary["axis_histograms"][side][-1] == 1
    totals[0, 0 if "T0:L" in tanks else 1] = math.nextafter(3.05, math.inf)
    with pytest.raises(ValueError, match=f"{overflow_error} histogram overflow"):
        response_summary(observed, totals, [])


def test_convert_and_verify_moving_bundle(moving_native, tmp_path):
    # These opaque files exercise provenance archival without a Geant4 installation.
    build = moving_native / "build"
    build.mkdir()
    for name in ("datasets.txt", "installed.txt", "toolchain.txt", "b1.log", "CMakeCache.txt",
                 "transport-source.tar.gz", "G4DatasetDefinitions.cmake"):
        (build / name).write_bytes(b"synthetic build artifact\n")
    (moving_native / "transport.log").write_text("Synthetic transport fixture\n")
    (moving_native / "execution.json").write_text(json.dumps({
        "command": "synthetic runner", "native_command": "synthetic transport", "image_id": "fixture",
    }))
    cli = [sys.executable, str(CLI)]
    out = tmp_path / "out"
    subprocess.run([*cli, "convert", moving_native, "--run-id", "smoke", "--data-dir", out],
                   check=True, capture_output=True, text=True)
    results = out / "results/smoke"
    verify = [*cli, "verify", out / "raw/smoke", results]
    subprocess.run(verify, check=True, capture_output=True, text=True)
    response = results / "response.json"
    report = json.loads(response.read_text())
    assert (report["prompt"]["k"], report["prompt"]["n"]) == (1, 1)
    assert report["physics"]["flight_annihilations"] == 1
    assert report["physics"]["rest_annihilations"] == 0
    report["prompt"]["k"] = 0
    response.write_text(json.dumps(report))
    invalid = subprocess.run(verify, capture_output=True, text=True)
    assert invalid.returncode != 0
    assert "E05 result mismatch" in invalid.stderr
