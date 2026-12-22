"""Tests for the E07 stage 1 and stage 2 observations and counts."""

import json
import math
from pathlib import Path

import pytest

from cowan_reines import ibd_response as ibd
from cowan_reines.correlated_evaluation import accidental_estimate
from cowan_reines.models import Candidate, Hit, Pair

Q = ibd.BIN_US


def deposit(event, tank, time, energy, source="positron"):
    return ibd.Deposit(event, tank, time, energy, source)


def fate(outcome="rest", volume="Target", time=0.001, z=None, a=None, track=1):
    return ibd.Fate(track, outcome, volume, "proc", time, 0.0, z, a)


def native_run(deposits_by_event, fates=None):
    count = len(deposits_by_event)
    fates = fates or [{"e+": fate(), "neutron": fate("escaped", "World", 1.0, track=2)}
                      for _ in range(count)]
    return ibd.NativeRun({}, count, tuple(map(tuple, deposits_by_event)), tuple(fates), (), {})


def test_lattice_ranges_match_r3_widths_and_flat_mean():
    low, high = ibd.RANGES["0.75-7"]
    side_low, side_high = ibd.RANGES["11-25"]
    assert (high - low) * Q == 6.25 and (side_high - side_low) * Q == 14
    assert ibd.SIDE_SCALE == 6.25 / 14
    assert ibd.FLAT_MEAN_US == math.fsum(k * Q for k in range(low, high)) / (high - low)
    assert ibd.RANGES["0-30"] == (1, ibd.WINDOW_BINS + 1)


@pytest.mark.parametrize("delay, name, inside", [
    (0.75, "0.75-7", True), (0.625, "0.75-7", False), (6.875, "0.75-7", True),
    (7.0, "0.75-7", False), (11.0, "11-25", True), (25.0, "11-25", False),
    (24.875, "11-25", True), (0.125, "0-30", True), (30.0, "0-30", True),
    (30.0, "0.75-30", True), (0.625, "0.75-30", False),
])
def test_range_endpoints(delay, name, inside):
    assert ibd.in_range(ibd.delay_bins(delay), name) is inside


def test_delay_must_be_whole_bins():
    with pytest.raises(ValueError):
        ibd.delay_bins(0.1)


def test_stage1_binning_edges_and_interval_end():
    run = native_run([[deposit(0, "T0:L", 0.124, 0.1), deposit(0, "T0:L", 0.0, 0.05),
                       deposit(0, "T0:L", 0.125, 0.3), deposit(0, "T0:R", 63.999, 0.2),
                       deposit(0, "T0:R", 64.0, 9.0)]])
    binned = {key: (energy, sources) for key, energy, sources in
              ibd._bin_events(run, None, ibd.STAGE1_DURATION_US)}
    assert set(binned) == {(0, 0, "T0:L"), (0, 1, "T0:L"), (0, 511, "T0:R")}
    assert binned[0, 0, "T0:L"][0] == math.fsum([0.1, 0.05])


def test_stage2_binning_merges_events_and_drops_the_interval_end():
    end = ibd.STAGE2_DURATION_US
    run = native_run([[deposit(0, "T0:L", 0.01, 1.0)],
                      [deposit(1, "T0:L", 0.0, 2.0, "capture"),
                       deposit(1, "T0:L", 0.02, 4.0)]])
    times = [5.0, 5.0 + 0.05]
    (key, energy, sources), *rest = ibd._bin_events(run, times, end)
    assert key == (0, 40, "T0:L") and energy == 7.0 and len(rest) == 0
    assert sources == {(0, "positron"), (1, "capture"), (1, "positron")}
    late = ibd._bin_events(native_run([[deposit(0, "T0:R", 0.02, 1.0)]]), [end - 0.01], end)
    assert late == []


def prompt_delayed_event(event, delays, prompt=(0.3, 0.3), delayed=(4.0, 4.0)):
    rows = [deposit(event, "T0:L", 0.001, prompt[0]), deposit(event, "T0:R", 0.001, prompt[1])]
    for delay in delays:
        rows += [deposit(event, "T0:L", delay, delayed[0], "capture"),
                 deposit(event, "T0:R", delay, delayed[1], "capture")]
    return rows


def test_stage1_counts_ranges_and_truth_sources():
    run = native_run([
        prompt_delayed_event(0, [3.0]),
        prompt_delayed_event(1, []),
        prompt_delayed_event(2, [0.5, 2.0]),
        prompt_delayed_event(3, [12.0]),
        prompt_delayed_event(4, [31.0]),
    ])
    result = ibd.stage1(run, 9001)["selections"]
    main = result["main"]
    assert (main["events"], main["prompt_events"], main["delayed_events"]) == (5, 5, 4)
    assert main["paired_events"] == 3 and main["pairs"] == 3
    assert main["ranges"] == {"0-30": 3, "0.75-7": 1, "11-25": 1, "0.75-30": 2}
    assert main["standard_pairs"]["0-30"] == 3
    assert main["sum_bins"] == 24 and main["sum_bins_squared"] == 24**2
    assert main["delta_t_histogram"][4] == 1 and main["delta_t_histogram"][96] == 1
    historical = result["historical"]
    assert historical["early_pairs"] == 1 and historical["early_pairs_with_later_delayed"] == 1
    assert main["early_pairs"] == 0


def test_standard_pairs_need_a_positron_prompt_and_a_capture_delayed():
    recoil = prompt_delayed_event(0, [])
    recoil += [deposit(0, "T0:L", 2.0, 4.0, "neutron"), deposit(0, "T0:R", 2.0, 4.0, "neutron")]
    run = native_run([recoil, prompt_delayed_event(1, [2.0])])
    main = ibd.stage1(run, 5)["selections"]["main"]
    assert main["pairs"] == 2 and main["standard_pairs"]["0-30"] == 1


def test_stage1_hit_ids_do_not_change_counts():
    run = native_run([prompt_delayed_event(e, [1.0 + e]) for e in range(6)])
    first = ibd.stage1(run, 1)["selections"]
    second = ibd.stage1(run, 2)["selections"]
    assert first == second


def test_historical_delayed_floor_is_inclusive():
    run = native_run([
        prompt_delayed_event(0, [2.0], delayed=(0.19, 4.0)),
        prompt_delayed_event(1, [2.0], delayed=(0.2, 4.0)),
    ])
    result = ibd.stage1(run, 3)["selections"]
    assert result["main"]["pairs"] == 2
    assert result["historical"]["pairs"] == 1


@pytest.mark.parametrize(("prompt", "main", "historical"), [
    ((0.55, 0.55), 0, 1),
    ((0.17, 0.30), 1, 0),
])
def test_historical_prompt_gate(prompt, main, historical):
    run = native_run([prompt_delayed_event(0, [2.0], prompt=prompt)])
    result = ibd.stage1(run, 4)["selections"]
    for name, expected in (("main", main), ("historical", historical)):
        assert result[name]["prompt_events"] == expected
        assert result[name]["pairs"] == expected


@pytest.mark.parametrize("left, right, floor, expected", [
    (0.0, 5.0, None, False), (0.1, 2.9, None, True), (0.1, 2.89, None, False),
    (5.5, 5.5, None, True), (5.5, 5.6, None, False), (0.19, 4.0, 0.2, False),
    (0.2, 4.0, 0.2, True),
])
def test_capture_condition(left, right, floor, expected):
    assert ibd.capture_condition(left, right, floor) is expected


def test_stage1_truth_factors():
    fates = [
        {"e+": fate(), "neutron": fate("captured", "Target", 2.0, 48, 113, 2)},
        {"e+": fate(), "neutron": fate("captured", "Target", 0.5, 48, 113, 2)},
        {"e+": fate(), "neutron": fate("captured", "T0:L", 3.0, 1, 1, 2)},
        {"e+": fate(), "neutron": fate("captured", "Target", 12.0, 1, 1, 2)},
        {"e+": fate(), "neutron": fate("escaped", "World", 1.0, track=2)},
        {"e+": fate(), "neutron": fate("captured", "Target", 7.0, 48, 113, 2)},
        {"e+": fate(), "neutron": fate("captured", "Target", 0.75, 48, 113, 2)},
        {"e+": fate(), "neutron": fate("captured", "Target", 9.0, 48, 113, 2)},
    ]
    events = [prompt_delayed_event(0, [2.0], delayed=(0.1, 4.0)), [], [], [], [], [], [], []]
    truth = ibd.stage1_truth(native_run(events, fates))
    assert truth["target_captured"] == 6 and truth["target_cadmium_0.75_7us"] == 2
    assert truth["capture_condition_met"] == {"main": 1, "historical": 0}
    assert truth["primary_neutron_captured"] == 7 and truth["primary_neutron_captured_by_11us"] == 6
    assert truth["target_captured_by_11us"] == 5


def test_off_observation_backgrounds_are_quantized_and_ids_permuted():
    observation = ibd.stage2_observation(751)
    prompts, delayed = observation.background_counts["prompt"], observation.background_counts["delayed"]
    assert len(observation.hits) == 2 * (prompts + delayed)
    assert abs(prompts - 40_000) < 5 * 200 and abs(delayed - 40_000) < 5 * 200
    assert sorted(h.hit_id for h in observation.hits) == list(range(len(observation.hits)))
    assert all((h.time_us * 8).is_integer() for h in observation.hits)
    assert observation.signal_events == 0
    again = ibd.stage2_observation(751)
    assert again.hits == observation.hits


def test_on_observation_keeps_background_hits_apart_from_signal():
    run = native_run([prompt_delayed_event(0, [2.0])])
    on = ibd.stage2_observation(752, run, [1000.0])
    off = ibd.stage2_observation(752)
    assert len(on.hits) == len(off.hits) + 4
    signal = [h for h in on.hits if any(e == 0 for e, _ in on.hit_events[h.hit_id])]
    assert sorted(h.time_us for h in signal) == [1000.0, 1000.0, 1002.0, 1002.0]
    assert on.background_counts == off.background_counts


def stage2_stub(hit_events, signal_events):
    hits = tuple(Hit(i, 0.0, "T0:L", 1.0) for i in hit_events)
    return ibd.Stage2Observation(hits, hit_events, (), signal_events, {})


@pytest.mark.parametrize("events, expected", [
    ({0: {(0, "positron")}, 1: {(0, "positron")}, 2: {(0, "capture")}, 3: {(0, "neutron")}}, True),
    ({0: {(0, "positron")}, 1: {(0, "positron")}, 2: {(1, "capture")}, 3: {(1, "capture")}}, False),
    ({0: {(0, "positron")}, 1: {(0, "positron"), (5, "background")}, 2: {(0, "capture")},
      3: {(0, "capture")}}, False),
    ({0: {(5, "background")}, 1: {(5, "background")}, 2: {(5, "background")},
      3: {(5, "background")}}, False),
])
def test_pair_is_signal(events, expected):
    observation = stage2_stub({k: frozenset(v) for k, v in events.items()}, signal_events=2)
    assert ibd.pair_is_signal(Pair((0, 1), (2, 3), 1.0), observation) is expected


def test_stage2_counts_tracks_signal_accidental_sums_and_histogram():
    # Two signal pairs (events 0 and 1; 2 us and 5 us, bins 16 and 40) and one accidental
    # pair of two background events (3 us, bin 24), all in [0.75, 7) us. The counts are
    # uneven so that swapping signal and accidental changes them.
    hits = (
        Hit(0, 10.0, "T0:L", 0.3), Hit(1, 10.0, "T0:R", 0.3),
        Hit(2, 12.0, "T0:L", 4.0), Hit(3, 12.0, "T0:R", 4.0),
        Hit(4, 50.0, "T0:L", 0.3), Hit(5, 50.0, "T0:R", 0.3),
        Hit(6, 53.0, "T0:L", 4.0), Hit(7, 53.0, "T0:R", 4.0),
        Hit(8, 100.0, "T0:L", 0.3), Hit(9, 100.0, "T0:R", 0.3),
        Hit(10, 105.0, "T0:L", 4.0), Hit(11, 105.0, "T0:R", 4.0),
    )
    sources = {0: (0, "positron"), 1: (0, "positron"), 2: (0, "capture"), 3: (0, "capture"),
               4: (2, "background"), 5: (2, "background"), 6: (3, "background"),
               7: (3, "background"), 8: (1, "positron"), 9: (1, "positron"),
               10: (1, "capture"), 11: (1, "capture")}
    hit_events = {hit_id: frozenset({source}) for hit_id, source in sources.items()}
    obs = ibd.Stage2Observation(hits, hit_events, (), signal_events=2,
                                background_counts={"prompt": 1, "delayed": 1})
    rec, _, _, flags = ibd.stage2_counts(obs, ibd.MAIN)
    assert (rec["prompt_candidates"], rec["delayed_candidates"], rec["accepted_pairs"]) == (3, 3, 3)
    assert flags == [True, False, True]
    assert rec["ranges"]["0.75-7"] == {"accepted": 3, "signal": 2, "accidental": 1}
    assert rec["ranges"]["11-25"] == {"accepted": 0, "signal": 0, "accidental": 0}
    assert rec["sum_bins"] == {"all": 16 + 24 + 40, "signal": 16 + 40}
    assert rec["sum_bins_squared"] == {"all": 16**2 + 24**2 + 40**2, "signal": 16**2 + 40**2}
    histogram = [0] * (ibd.WINDOW_BINS + 1)
    histogram[16] = histogram[24] = histogram[40] = 1
    assert rec["delta_t_histogram"] == histogram
    assert rec["accidental_estimate"]["0.75-7"]["mean"] == pytest.approx(
        3 * 3 * 6.25 / ibd.STAGE2_DURATION_US
    )


def test_accidental_range_uses_the_window_ends():
    n_p, n_d = 40_000, 41_000
    mean, variance = ibd.accidental_range(n_p, n_d, "0-30")
    assert mean == accidental_estimate(n_p, n_d, 30, ibd.STAGE2_DURATION_US)[0]
    short, _ = ibd.accidental_range(n_p, n_d, "0.75-7")
    expected = (accidental_estimate(n_p, n_d, 6.875, ibd.STAGE2_DURATION_US)[0]
                - accidental_estimate(n_p, n_d, 0.625, ibd.STAGE2_DURATION_US)[0])
    assert short == expected
    assert short == pytest.approx(n_p * n_d * 6.25 / ibd.STAGE2_DURATION_US, rel=1e-6)
    assert variance == pytest.approx(mean**2 * (1 / n_p + 1 / n_d))


def test_r3_net():
    value, variance = ibd.r3_net(100, 28)
    assert value == 100 - 28 * 6.25 / 14
    assert variance == pytest.approx(100 + 28 * (6.25 / 14) ** 2)


def test_r3_mean_removes_a_flat_accidental_exactly():
    signal = [16] * 100
    flat = list(range(6, 56))
    bins = signal + flat
    side = 112  # side x 6.25/14 = 50 flat pairs, one on each lattice point 6..55
    mean, variance = ibd.r3_mean(len(bins), sum(bins), sum(b * b for b in bins), side)
    assert mean == pytest.approx(2.0, abs=1e-12)
    assert variance > 0


def test_r3_mean_variance_includes_the_side_band():
    bins, side = [8, 16, 24, 40], 2
    values = [b * Q for b in bins]
    accidental = side * 6.25 / 14
    mean = (sum(values) - accidental * 3.8125) / (len(values) - accidental)
    spread = sum((v - mean) ** 2 for v in values)
    expected = (spread + (mean - 3.8125) ** 2 * side * (6.25 / 14) ** 2) / (len(values) - accidental) ** 2
    got_mean, got_variance = ibd.r3_mean(len(bins), sum(bins), sum(b * b for b in bins), side)
    assert got_mean == pytest.approx(mean) and got_variance == pytest.approx(expected)


def test_r3_mean_without_side_band_is_the_sample_mean():
    bins = [6, 10, 20, 30, 55]
    mean, variance = ibd.r3_mean(len(bins), sum(bins), sum(b * b for b in bins), 0)
    values = [b * Q for b in bins]
    assert mean == pytest.approx(sum(values) / len(values))
    population = sum((v - mean) ** 2 for v in values) / len(values)
    assert variance == pytest.approx(population / len(values))


def test_sample_mean_and_ratio():
    mean, variance = ibd.sample_mean(3, 6 + 8 + 10, 36 + 64 + 100)
    assert mean == 1.0 and variance == pytest.approx(4 / 3 * Q**2)
    value, variance = ibd.ratio(120, 120, 100, 100)
    assert value == 1.2 and variance == pytest.approx(1.44 * (1 / 120 + 1 / 100))


def candidate(ids, time, kind):
    return Candidate(ids, "T0", time, 1.0, 1.0, kind)


def test_early_pairs_look_for_a_later_delayed():
    prompt = candidate((0, 1), 10.0, "prompt")
    early = candidate((2, 3), 10.5, "delayed")
    later = candidate((4, 5), 12.0, "delayed")
    too_late = candidate((6, 7), 40.125, "delayed")
    pair = Pair((0, 1), (2, 3), 0.5)
    assert ibd.early_pairs((prompt, early, later), (pair,)) == (1, 1)
    assert ibd.early_pairs((prompt, early, too_late), (pair,)) == (1, 0)
    at_window = candidate((6, 7), 40.0, "delayed")
    at_floor = candidate((6, 7), 10.75, "delayed")
    assert ibd.early_pairs((prompt, early, at_window), (pair,)) == (1, 1)
    assert ibd.early_pairs((prompt, early, at_floor), (pair,)) == (1, 1)
    assert ibd.early_pairs((prompt, early, later), (Pair((0, 1), (4, 5), 2.0),)) == (0, 0)


# Native-table validation on a minimal, valid two-event run.
PRIMARY_HEADER = ",".join(ibd.PRIMARY_COLUMNS)


def write_native(path: Path, *, deposits=None, photons=None, annihilations=None, echo=None,
                 log_ok=3):
    path.mkdir()
    (path / "inputs").mkdir()
    primaries = [
        "0,e+,1.5,0,0,0,1,0,0", "0,neutron,0.01,0,0,0,1,0,0",
        "1,e+,2.5,1,1,1,0,1,0", "1,neutron,0.02,1,1,1,0,1,0",
    ]
    (path / "inputs" / "primaries.csv").write_text("\n".join([PRIMARY_HEADER, *primaries]) + "\n")
    (path / "primaries.csv").write_text("\n".join([PRIMARY_HEADER, *(echo or primaries)]) + "\n")
    (path / "conditions.json").write_text(json.dumps(
        {"study": "e07", "completed": 2, "electron_mass_mev": 0.51099891}))
    (path / "fates.csv").write_text("\n".join([
        ",".join(ibd.FATE_COLUMNS),
        "0,e+,1,rest,Target,annihil,0.001,0,,", "0,neutron,2,captured,Target,nCapture,5.0,1e-8,48,113",
        "1,e+,1,rest,Target,annihil,0.001,0,,", "1,neutron,2,escaped,World,Transportation,2.0,0.001,,",
    ]) + "\n")
    (path / "captures.csv").write_text(",".join(ibd.CAPTURE_COLUMNS)
                                       + "\n0,2,0,Target,5.0,1e-8,48,113\n")
    (path / "capture_photons.csv").write_text(
        "event_id,track_id,energy_mev\n" + "\n".join(photons or ["0,7,5.0"]) + "\n")
    rows = deposits or ["0,0,T0:L,0.001,0.3,e+,", "1,0,T0:L,5.001,2.0,neutron,7",
                        "2,1,T0:R,0.002,0.2,e+,"]
    (path / "deposits.csv").write_text(",".join(ibd.DEPOSIT_COLUMNS) + "\n" + "\n".join(rows) + "\n")
    rest = ["{e},1,e+,rest,0.001,Target,0.51099891,0,0,1", "{e},1,e+,rest,0.001,Target,0.51099891,0,0,-1"]
    lines = annihilations or [r.format(e=e) for e in (0, 1) for r in rest]
    (path / "annihilation_photons.csv").write_text(
        ",".join(ibd.ANNIHILATION_COLUMNS) + "\n" + "\n".join(lines) + "\n")
    (path / "flight_checks.csv").write_text(",".join(ibd.FLIGHT_COLUMNS) + "\n")
    ok = [f"Checking overlaps for volume V{i}:0 (G4Box) ... OK! " for i in range(log_ok)]
    (path / "transport.log").write_text("\n".join(ok) + "\n")
    return path


def test_read_native_accepts_a_valid_run(tmp_path):
    run = ibd.read_native(write_native(tmp_path / "run"))
    assert run.count == 2 and run.checks["capture_linked_deposits"] == 1
    assert [d.source for d in run.deposits[0]] == ["positron", "capture"]


@pytest.mark.parametrize("change", [
    {"deposits": ["0,0,T0:L,0.001,0.3,e+,", "1,0,T0:L,5.001,2.0,neutron,8"]},
    {"deposits": ["0,0,T0:L,0.001,0.3,e+,", "1,0,T0:L,4.999,2.0,neutron,7"]},
    {"deposits": ["0,0,T0:L,0.001,0.3,e+,", "2,0,T0:L,5.001,2.0,neutron,7"]},
    {"deposits": ["0,1,T0:L,0.001,0.3,e+,", "1,0,T0:L,5.001,2.0,neutron,7"]},
    {"deposits": ["0,0,T0:X,0.001,0.3,e+,"]},
    {"deposits": ["0,0,T0:L,0.001,0.0,e+,"]},
    {"photons": ["1,7,5.0"]},
    {"annihilations": ["0,1,e+,rest,0.001,Target,0.51099891,0,0,1"]},
    {"annihilations": ["0,1,e+,rest,0.001,Target,0.51099891,0,0,1",
                       "0,1,e+,rest,0.001,Target,0.51099891,0,1,0"]},
    {"echo": ["0,e+,1.5000000000000002,0,0,0,1,0,0", "0,neutron,0.01,0,0,0,1,0,0",
              "1,e+,2.5,1,1,1,0,1,0", "1,neutron,0.02,1,1,1,0,1,0"]},
    {"log_ok": 2},
])
def test_read_native_rejects_inconsistent_tables(tmp_path, change):
    with pytest.raises(ValueError):
        ibd.read_native(write_native(tmp_path / "run", **change))
