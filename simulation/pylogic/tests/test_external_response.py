"""Tests for the E11/E12 observation builder and its independent SQLite recount."""

import json
import random
import sqlite3
import sys
from pathlib import Path

import pytest

from cowan_reines.external_response import (
    BIN_US, DEPOSIT_COLUMNS, WINDOWS_US, BinnedDeposit, read_deposits, select_event, veto_bins,
)

ROOT = Path(__file__).resolve().parents[3]
HEADER = ",".join(DEPOSIT_COLUMNS)


def write(path, rows, header=HEADER):
    path.write_text("\n".join([header, *rows]) + "\n")
    return path


def test_reads_and_groups_valid_deposits(tmp_path):
    path = write(tmp_path / "deposits.csv", [
        "0,T0:L,0,0.01,0.3,2", "0,T0:R,0,0,0.2,1", "2,T0:L,24,3.0000000000000004,4,7",
    ])
    grouped = read_deposits(path, 3, ("T0:L", "T0:R"))
    assert sorted(grouped) == [0, 2]
    assert grouped[2] == [BinnedDeposit(2, "T0:L", 24, 3.0000000000000004, 4.0, 7)]
    assert grouped[2][0].time_us == 3.0


@pytest.mark.parametrize("rows, header, message", [
    (["0,T0:L,0,0,1,1"], "event_id,detector_id,bin,time_us,energy_mev,steps", "columns"),
    (["3,T0:L,0,0,1,1"], HEADER, "unknown event"),
    (["0,S3,0,0,1,1"], HEADER, "Unknown detector"),
    (["0,T0:L,0,0,1,1", "0,T0:L,0,0.1,1,1"], HEADER, "Duplicate"),
    (["1,T0:L,0,0,1,1", "0,T0:L,0,0,1,1"], HEADER, "order"),
    (["0,T0:L,-1,0,1,1"], HEADER, "Invalid bin"),
    (["0,T0:L,0,0,1,0"], HEADER, "Invalid bin"),
    (["0,T0:L,0,0,0,1"], HEADER, "Non-positive"),
    (["0,T0:L,1,0.1,1,1"], HEADER, "outside its bin"),
    (["0,T0:L,1,0.2500001,1,1"], HEADER, "outside its bin"),
])
def test_rejects_inconsistent_deposits(tmp_path, rows, header, message):
    path = write(tmp_path / "deposits.csv", rows, header)
    with pytest.raises(ValueError, match=message):
        read_deposits(path, 3, ("T0:L", "T0:R"))


def deposit(detector, bin_, energy):
    return BinnedDeposit(0, detector, bin_, bin_ * BIN_US, energy, 1)


def test_select_event_uses_the_common_selector():
    deposits = [
        deposit("T0:L", 0, 0.3), deposit("T0:R", 0, 0.2),           # prompt-type at 0 us
        deposit("S3", 0, 9.0),                                      # ignored by the map
        deposit("T0:L", 40, 2.0), deposit("T0:R", 40, 2.5),         # delayed-type at 5 us
        deposit("T0:L", 41, 0.3),                                   # one side only
    ]
    selection, next_id = select_event(
        deposits, {"T0:L": "T0:L", "T0:R": "T0:R"}, first_hit_id=7, triad_id="T0")
    assert next_id == 12
    assert [(c.time_us, c.classification) for c in selection.candidates] == [
        (0.0, "prompt"), (5.0, "delayed")]
    assert selection.candidates[0].candidate_id == (7, 8)
    assert selection.pairs_by_window == {1: 0, 2: 0, 4: 0, 8: 1, 16: 1, 32: 1}
    assert veto_bins(deposits, "S3") == {0}


def test_empty_event_has_no_candidates():
    selection, next_id = select_event((), {"T0:L": "T0:L"}, first_hit_id=0, triad_id="T0")
    assert (selection.candidates, next_id) == ((), 0)
    assert all(count == 0 for count in selection.pairs_by_window.values())


def synthetic_run(path, seed, tanks, rng, events=60):
    """Write a native-like run whose deposits sit on and around the energy cuts."""
    path.mkdir()
    (path / "conditions.json").write_text(json.dumps({"seed": seed}))
    energies = (0.15, 0.5, 0.149, 0.501, 0.3, 1.5, 1.5000001, 5.5, 2.9, 8.0)
    rows = []
    for event_id in range(events):
        for bin_ in sorted(rng.sample(range(0, 300), 5)):
            for tank in tanks:
                if rng.random() < 0.7:
                    rows.append(f"{event_id},{tank},{bin_},{bin_ * BIN_US!r},{rng.choice(energies)},1")
    write(path / "deposits.csv", rows)
    write(path / "fates.csv", [f"{e},escaped,World,Transportation,1,2,," for e in range(events)],
          "event_id,outcome,volume,process,time_us,pre_end_kinetic_mev,capture_z,capture_a")
    write(path / "entries.csv", [f"{e},{tanks[0]},0,2" for e in range(events)],
          "event_id,volume,time_us,kinetic_mev")
    write(path / "captures.csv", [],
          "event_id,track_id,parent_id,volume,time_us,pre_capture_kinetic_mev,capture_z,capture_a")
    return path


@pytest.fixture
def sqlite_verifier(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    import verify_external_sqlite
    yield verify_external_sqlite
    sys.modules.pop("verify_external_sqlite", None)


def python_counts(path, events, left, right, veto=None):
    grouped = read_deposits(path / "deposits.csv", events, (left, right) + ((veto,) if veto else ()))
    counts = {"delayed": 0, "prompt": 0, "pairs": [0] * len(WINDOWS_US), "flags": [0, 0, 0, 0]}
    next_id = 0
    for event_id in range(events):
        items = grouped.get(event_id, ())
        selection, next_id = select_event(items, {left: "T:L", right: "T:R"},
                                          first_hit_id=next_id, triad_id="T")
        kinds = {c.classification for c in selection.candidates}
        counts["delayed"] += "delayed" in kinds
        counts["prompt"] += "prompt" in kinds
        for i, window in enumerate(WINDOWS_US):
            counts["pairs"][i] += selection.pairs_by_window[window] > 0
        if veto:
            vetoed = veto_bins(items, veto)
            flags = [any(True for _ in selection.candidates),
                     any(c.classification != "rejected" for c in selection.candidates),
                     any(round(c.time_us / BIN_US) in vetoed for c in selection.candidates),
                     any(c.classification != "rejected" and round(c.time_us / BIN_US) not in vetoed
                         for c in selection.candidates)]
            counts["flags"] = [a + b for a, b in zip(counts["flags"], flags)]
    return counts


def test_sqlite_recount_agrees_with_the_python_selector(tmp_path, sqlite_verifier):
    rng = random.Random(5)
    e11 = synthetic_run(tmp_path / "e11", 1, ("T0:L", "T0:R"), rng)
    db = sqlite3.connect(":memory:")
    sqlite_verifier.load(db, [(e11, "t0")])
    recount = sqlite_verifier.e11(db)["t0"]
    expected = python_counts(e11, 60, "T0:L", "T0:R")
    assert (recount["delayed_events"], recount["prompt_events"]) == (
        expected["delayed"], expected["prompt"])
    assert recount["fake_pair_events"] == expected["pairs"]
    assert expected["delayed"] and expected["prompt"] and any(expected["pairs"])

    e12 = synthetic_run(tmp_path / "e12", 2, ("S1", "S2", "S3"), rng)
    db = sqlite3.connect(":memory:")
    sqlite_verifier.load(db, [(e12, "e12")])
    events = sqlite_verifier.e12(db)["events"]
    expected = python_counts(e12, 60, "S1", "S2", "S3")
    assert [events[k] for k in ("coincidence", "energy_pass", "vetoed", "surviving")] == expected["flags"]
    assert 0 < expected["flags"][3] < expected["flags"][1]
