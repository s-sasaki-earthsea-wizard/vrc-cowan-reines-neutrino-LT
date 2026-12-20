"""Check the rules behind the waveform examples and the E10 delayed signal."""

import csv
import importlib
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture
def scripts(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    return (importlib.import_module("extract_waveform_examples"),
            importlib.import_module("summarize_e10_cadmium"))


def candidate(number, time_us, stage, origin="background", event=None):
    return {"left_hit_id": number, "right_hit_id": 1000 + number, "time_us": time_us,
            "stage": stage, "origin": origin, "event_id": number if event is None else event}


def write(path, header, rows):
    with path.open("w", newline="") as stream:
        csv.writer(stream).writerows([header, *rows])


def test_mixed_example_needs_one_true_and_one_false_pair(scripts):
    extract, _ = scripts
    rows = [candidate(0, 10, "prompt"), candidate(1, 12, "delayed"),
            candidate(2, 2010, "prompt"), candidate(3, 2013, "delayed"),
            candidate(4, 2500, "prompt", "signal", 99), candidate(5, 2504, "delayed", "signal", 99)]
    pairs = [(rows[0], rows[1]), (rows[2], rows[3]), (rows[4], rows[5])]
    example = extract.mixed_example(rows, [c["time_us"] for c in rows], pairs)
    assert example["start_us"] == 2000
    assert example["candidates"] == rows[2:]
    assert [(p["prompt"], p["delayed"], p["true"]) for p in example["pairs"]] == [(2, 3, False), (4, 5, True)]
    with pytest.raises(ValueError):
        extract.mixed_example(rows[:4], [c["time_us"] for c in rows[:4]], pairs[:2])


@pytest.mark.parametrize("gap,delay,origin,accepted", [
    (18, 4, "background", True),
    (17, 4, "background", False),   # the true prompt is too close to the 16 us edge
    (18, 1, "background", False),   # the delayed pulse would hide the prompt
    (25, 4, "background", False),   # the stolen delay is too close to the 32 us edge
    (18, 4, "signal", False),       # the thief must be background
])
def test_stolen_example_keeps_clear_of_window_edges(scripts, gap, delay, origin, accepted):
    extract, _ = scripts
    thief = candidate(0, 100, "prompt", origin)
    prompt = candidate(1, 100 + gap, "prompt", "signal", 7)
    delayed = candidate(2, 100 + gap + delay, "delayed", "signal", 7)
    rows = [thief, prompt, delayed]
    pairs = {16: [(prompt, delayed)], 32: [(thief, delayed)]}
    times = [c["time_us"] for c in rows]
    if accepted:
        assert extract.stolen_example(rows, times, pairs)["candidates"] == rows
        crowded = [*rows, candidate(3, 130, "prompt")]
        with pytest.raises(ValueError):
            extract.stolen_example(crowded, [c["time_us"] for c in crowded], pairs)
    else:
        with pytest.raises(ValueError):
            extract.stolen_example(rows, times, pairs)


def test_background_rows_count_prompts_without_partner(scripts):
    extract, _ = scripts
    rows = []
    for i in range(10):
        rows += [candidate(3 * i, 1000 * i, "prompt"), candidate(3 * i + 1, 1000 * i + 500, "prompt"),
                 candidate(3 * i + 2, 1000 * i + 531, "delayed")]
    # A delayed candidate exactly at the span is outside the drawn interval.
    rows[-1]["time_us"] = rows[-2]["time_us"] + extract.ROW_SPAN_US
    result = extract.background_rows(rows, [c["time_us"] for c in rows])
    assert [row["prompt"] for row in result["rows"]] == [3 * i + 1 for i in range(8)]
    assert (result["prompts_scanned"], result["prompts_total"], result["prompts_with_partner"]) == (16, 20, 9)


def test_tracked_examples_match_their_rules():
    data = json.loads((ROOT / "data/results/formal-v1-waveforms/examples.json").read_text())
    assert [pair["true"] for pair in data["mixed"]["pairs"]] == [False, True]
    assert len(data["background_rows"]["rows"]) == len(data["signal_rows"]["rows"]) == 8
    assert [c["origin"] for c in data["stolen"]["candidates"]] == ["background", "signal", "signal"]


def test_delayed_signal_uses_capture_photons_in_both_tanks(scripts, tmp_path):
    _, summarize = scripts
    deposits = [
        # event 0: 1 + 2 MeV sits on the lower edge; the unlinked early deposit is ignored
        (0, 0, "T0:L", 0.5, 9.0), (1, 0, "T0:L", 2.0, 1.0), (2, 0, "T0:R", 1.5, 2.0),
        # event 1: one tank only
        (3, 1, "T0:L", 3.0, 5.0),
        # event 2: below the sum, event 3: above it
        (4, 2, "T0:L", 4.0, 1.0), (5, 2, "T0:R", 4.0, 1.9),
        (6, 3, "T0:L", 5.0, 6.0), (7, 3, "T0:R", 5.0, 5.5),
        # event 4: several deposits per tank add up
        (8, 4, "T0:R", 6.0, 2.0), (9, 4, "T0:L", 7.0, 2.0), (10, 4, "T0:R", 8.0, 1.0),
    ]
    write(tmp_path / "detector_deposits.csv",
          ("deposit_id", "event_id", "detector_id", "time_us", "energy_mev"), deposits)
    write(tmp_path / "capture_deposit_ids.csv", ("deposit_id", "photon_track_id"),
          [(i, 2) for i in range(1, 11)])
    assert summarize.delayed_times(tmp_path) == {0: 1.5, 4: 6.0}


def test_cumulative_counts_include_the_edge(scripts):
    _, summarize = scripts
    assert summarize.cumulative([4, 1, 8, 8.5], (0, 1, 4, 8, 16)) == [0, 1, 2, 3, 4]


@pytest.mark.parametrize("count,expected", [(10, 8), (11, 9), (1, 1), (5, 4)])
def test_window_keeps_at_least_the_requested_share(scripts, count, expected):
    _, summarize = scripts
    times = list(range(count, 0, -1))
    window = summarize.window_keeping(times, 80)
    assert window == expected
    assert sum(t <= window for t in times) >= .8 * count > sum(t < window for t in times)


def test_tracked_e10_summary_is_consistent():
    data = json.loads((ROOT / "data/results/e10-v1/aggregate.json").read_text())
    assert [level["cdcl2_mass_fraction"] for level in data["levels"]] == [0, 0.005, 0.0484, 0.1691]
    for level in data["levels"]:
        assert level["generated"] == 30000 == sum(sum(run["fates"].values()) for run in level["runs"])
        assert level["delayed"]["k"] == sum(run["delayed"] for run in level["runs"])
        curve = level["delayed_cumulative"]
        assert curve == sorted(curve) and curve[-1] <= level["delayed"]["k"]
        for window, within in zip(data["windows_us"], level["delayed_within_window"], strict=True):
            assert curve[data["curve_edges_us"].index(window)] == within["k"]
