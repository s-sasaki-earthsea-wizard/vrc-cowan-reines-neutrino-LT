"""Deterministic conversion and accounting regressions for E05."""

import math

import pytest

from cowan_reines.bundle_io import write_rows
from cowan_reines.coincidence import build_candidates
from cowan_reines.geant4_response import integrate, manifest, response_summary

EVENTS = ("source_event_id", "capture_status", "capture_time_rel_us")
DEPOSITS = ("deposit_id", "source_event_id", "detector_id", "time_rel_us", "edep_mev", "stage")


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
    import numpy as np
    from cowan_reines.geant4_response import EVENT_COLUMNS, PHOTON_COLUMNS, check_transport

    mass = 0.51099895
    run = {"requested": 1, "mode": "rest", "electron_mass_mev": mass}
    diag = [0, 0, 0, 0, 0, 0, 1, 0, "rest", "Target", 0, 0, 0,
            mass, mass, 0, 0, 0, mass, 0, 0, 0]
    gammas = [(0, 1, "rest", mass, 1, 0, 0), (0, 1, "rest", mass, -1, 0, 0)]
    write_rows(tmp_path / "diagnostics.csv", EVENT_COLUMNS, [diag])
    write_rows(tmp_path / "annihilation_photons.csv", PHOTON_COLUMNS, gammas)
    write_rows(tmp_path / "flight_checks.csv",
               ("source_event_id", "kinetic_mev", "energy_residual_mev", "momentum_residual_mev_c"), [])
    totals = np.array([[mass, 0]])
    assert check_transport(tmp_path, run, totals)["rest_annihilations"] == 1
    write_rows(tmp_path / "annihilation_photons.csv", PHOTON_COLUMNS, gammas[:1] * 2)
    with pytest.raises(ValueError, match="kinematics"):
        check_transport(tmp_path, run, totals)
    diag[13] = 0
    write_rows(tmp_path / "diagnostics.csv", EVENT_COLUMNS, [diag])
    with pytest.raises(ValueError, match="imbalance"):
        check_transport(tmp_path, run, totals)
