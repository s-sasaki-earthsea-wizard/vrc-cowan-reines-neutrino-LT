"""Observations, selections and counts for the E07 inverse beta decay study.

Geant4 writes one row per step that deposits energy in a tank, timed from the event's
vertex. Stage 1 puts each event alone in a 64 us interval that starts at the vertex.
Stage 2 puts the events at their generated times in one continuous 100 s interval and
adds the E04 independent backgrounds. Both stages bin the deposits on a common 0.125 us
clock and pass the hits to the common, truth-free selector. Truth is attached only after
selection. The ranges and gates are fixed in docs/e07_ibd_cadmium_plan.md.
"""

import bisect
import csv
import json
import math
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path

from .coincidence import build_candidates, pair_candidates
from .config import EnergyCuts, GenerationConfig
from .correlated_evaluation import accidental_estimate
from .decay_model import _append_background
from .models import Candidate, EventTruth, Hit, Pair
from .rng import StreamId, make_rng

EXPERIMENT_ID = 7
TRIAD = "T0"
TANKS = ("T0:L", "T0:R")
BIN_US = 0.125
BINS_PER_US = 8
STAGE1_DURATION_US = 64.0
STAGE2_DURATION_S = 100
STAGE2_DURATION_US = 100_000_000.0
BACKGROUND_HZ = 400
WINDOW_US = 30.0
WINDOW_BINS = 240
# Recorded delays are whole bins. Each range is [low, high) in bins: (0, 30] us,
# [0.75, 7) us, [11, 25) us and, for the historical gate, [0.75, 30] us.
RANGES = {"0-30": (1, 241), "0.75-7": (6, 56), "11-25": (88, 200), "0.75-30": (6, 241)}
SIGNAL_RANGE, SIDE_RANGE = "0.75-7", "11-25"
SIDE_SCALE = (56 - 6) / (200 - 88)  # equals 6.25 / 14
FLAT_MEAN_US = (6 + 55) / 2 * BIN_US  # mean of the lattice points 6..55, 3.8125 us
HISTORICAL_MIN_DELAY_BINS = 6
CADMIUM_Z = 48
THERMAL_MAX_MEV = 5e-8
SOURCES = ("positron", "neutron", "capture")
PRIMARY_COLUMNS = ("event_id", "particle", "kinetic_mev", "x_mm", "y_mm", "z_mm", "ux", "uy", "uz")
FATE_COLUMNS = ("event_id", "particle", "track_id", "outcome", "volume", "process", "time_us",
                "pre_end_kinetic_mev", "capture_z", "capture_a")
CAPTURE_COLUMNS = ("event_id", "track_id", "parent_id", "volume", "time_us",
                   "pre_capture_kinetic_mev", "capture_z", "capture_a")
DEPOSIT_COLUMNS = ("deposit_id", "event_id", "detector_id", "time_us", "energy_mev", "origin",
                   "capture_photon_track_id")
ANNIHILATION_COLUMNS = ("event_id", "positron_track_id", "origin", "mode", "time_us", "volume",
                        "energy_mev", "ux", "uy", "uz")
FLIGHT_COLUMNS = ("event_id", "kinetic_mev", "energy_residual_mev", "momentum_residual_mev_c")
FLIGHT_TOLERANCE = 1e-12
BACK_TO_BACK_TOLERANCE = 1e-9


def require(condition: bool, message: str) -> None:
    """Reject inconsistent data, also under ``python -O``."""
    if not condition:
        raise ValueError(message)


@dataclass(frozen=True, slots=True)
class Selection:
    """One observation-only selection: energy cuts and an optional per-tank delayed floor."""

    name: str
    cuts: EnergyCuts
    delayed_each_min_mev: float | None = None


MAIN = Selection("main", EnergyCuts())
# R3 series 2: prompt 0.2-0.6 MeV per tank, delayed at least 0.2 MeV per tank, sum 3-11 MeV.
HISTORICAL = Selection("historical", EnergyCuts(prompt_min_mev=0.2, prompt_max_mev=0.6), 0.2)
SELECTIONS = (MAIN, HISTORICAL)


@dataclass(frozen=True, slots=True)
class Deposit:
    """One step's deposit in a tank; ``source`` is truth and never reaches the selector."""

    event_id: int
    detector_id: str
    time_us: float
    energy_mev: float
    source: str


@dataclass(frozen=True, slots=True)
class Fate:
    """How one primary particle ended."""

    track_id: int
    outcome: str
    volume: str
    process: str
    time_us: float
    kinetic_mev: float
    capture_z: int | None
    capture_a: int | None


@dataclass(frozen=True, slots=True)
class Capture:
    """One neutron capture of any neutron in the event."""

    event_id: int
    volume: str
    time_us: float
    kinetic_mev: float
    z: int
    a: int


@dataclass(frozen=True)
class NativeRun:
    """The validated native tables of one transport run."""

    conditions: dict
    count: int
    deposits: tuple[tuple[Deposit, ...], ...]
    fates: tuple[dict[str, Fate], ...]
    captures: tuple[Capture, ...]
    checks: dict


def _rows(path: Path, columns: Sequence[str]) -> Iterable[list[str]]:
    with path.open(newline="") as source:
        reader = csv.reader(source, strict=True)
        require(tuple(next(reader, ())) == tuple(columns), f"Unexpected columns in {path.name}")
        for row in reader:
            require(len(row) == len(columns), f"Malformed row in {path.name}")
            yield row


def _finite(text: str, name: str, *, minimum: float | None = None) -> float:
    value = float(text)
    require(math.isfinite(value), f"Non-finite {name}")
    require(minimum is None or value >= minimum, f"Out-of-range {name}")
    return value


def _optional_int(text: str) -> int | None:
    return int(text) if text else None


def _read_primaries(path: Path) -> list[tuple]:
    rows = []
    for row in _rows(path, PRIMARY_COLUMNS):
        rows.append((int(row[0]), row[1], *(float(value) for value in row[2:])))
    return rows


def read_native(native: Path) -> NativeRun:
    """Read one transport run and apply the plan's ledger, lineage and photon checks.

    Args:
        native: A directory written by ``scripts/run_e07_transport.py``.

    Returns:
        The validated tables, grouped by event, and the check results.

    Raises:
        ValueError: If any table is missing rows, inconsistent or out of range.
    """
    conditions = json.loads((native / "conditions.json").read_text())
    require(conditions.get("study") == "e07", "Not an E07 transport")
    inputs = _read_primaries(native / "inputs" / "primaries.csv")
    # Geant4 echoes the primaries with 17 significant digits, which round-trips binary64.
    require(_read_primaries(native / "primaries.csv") == inputs, "Echoed primaries differ")
    count = len({row[0] for row in inputs})
    require(count == conditions["completed"], "Completed count differs from the primaries")
    require([row[0] for row in inputs] == sorted(row[0] for row in inputs)
            and {row[0] for row in inputs} == set(range(count)), "Primary event IDs are not 0..N-1")

    fates: list[dict[str, Fate]] = [{} for _ in range(count)]
    for row in _rows(native / "fates.csv", FATE_COLUMNS):
        event, particle = int(row[0]), row[1]
        require(0 <= event < count and particle in ("e+", "neutron"), "Unknown fate row")
        require(particle not in fates[event], "Duplicate primary fate")
        require(row[3] in ("rest", "flight", "escaped", "captured", "stopped"), "Unknown outcome")
        fates[event][particle] = Fate(int(row[2]), row[3], row[4], row[5],
                                      _finite(row[6], "fate time", minimum=0),
                                      _finite(row[7], "fate energy", minimum=0),
                                      _optional_int(row[8]), _optional_int(row[9]))
    primary_kinds = [sorted(f) for f in fates]
    expected_kinds = defaultdict(list)
    for row in inputs:
        expected_kinds[row[0]].append(row[1])
    require(primary_kinds == [sorted(expected_kinds[e]) for e in range(count)],
            "Fates do not match the primaries")
    for item in fates:
        neutron = item.get("neutron")
        if neutron is not None:
            require((neutron.outcome == "captured") == (neutron.capture_z is not None),
                    "Capture nucleus without a capture, or the reverse")

    photons: dict[int, set[int]] = defaultdict(set)
    for event, track, energy in _rows(native / "capture_photons.csv",
                                      ("event_id", "track_id", "energy_mev")):
        event = int(event)
        require(0 <= event < count and fates[event]["neutron"].outcome == "captured",
                "Capture photon without a captured primary neutron")
        _finite(energy, "capture photon energy", minimum=0)
        photons[event].add(int(track))

    by_event: list[list[Deposit]] = [[] for _ in range(count)]
    linked = 0
    expected_id = 0
    previous_event = 0
    for row in _rows(native / "deposits.csv", DEPOSIT_COLUMNS):
        require(int(row[0]) == expected_id, "Deposit IDs are not consecutive")
        expected_id += 1
        event = int(row[1])
        require(previous_event <= event < count, "Deposits out of event order")
        previous_event = event
        require(row[2] in TANKS, f"Unknown tank: {row[2]}")
        time = _finite(row[3], "deposit time", minimum=0)
        energy = _finite(row[4], "deposit energy")
        require(energy > 0, "Non-positive deposit")
        require(row[5] in ("e+", "neutron"), "Unknown deposit origin")
        if row[6]:
            require(row[5] == "neutron" and int(row[6]) in photons[event],
                    "Deposit linked to an unknown capture photon")
            require(time >= fates[event]["neutron"].time_us, "Capture deposit before the capture")
            source = "capture"
            linked += 1
        else:
            source = "positron" if row[5] == "e+" else "neutron"
        by_event[event].append(Deposit(event, row[2], time, energy, source))

    captures = []
    for row in _rows(native / "captures.csv", CAPTURE_COLUMNS):
        event = int(row[0])
        require(0 <= event < count, "Capture of an unknown event")
        z, a = int(row[6]), int(row[7])
        require(1 <= z <= a, "Invalid capture nucleus")
        captures.append(Capture(event, row[3], _finite(row[4], "capture time", minimum=0),
                                _finite(row[5], "capture energy", minimum=0), z, a))
    primary_captures = sum(f["neutron"].outcome == "captured" for f in fates if "neutron" in f)
    require(len(captures) >= primary_captures, "Fewer captures than captured primaries")

    electron_mass = conditions["electron_mass_mev"]
    groups: dict[tuple[int, int], list[tuple]] = defaultdict(list)
    for row in _rows(native / "annihilation_photons.csv", ANNIHILATION_COLUMNS):
        event = int(row[0])
        require(0 <= event < count and row[3] in ("rest", "flight"), "Invalid annihilation row")
        groups[event, int(row[1])].append((row[3], float(row[6]), float(row[7]), float(row[8]),
                                           float(row[9])))
    worst_rest = 0.0
    for photons_of in groups.values():
        require(len(photons_of) == 2, "An annihilation without exactly two photons")
        (mode_a, energy_a, *u), (mode_b, energy_b, *v) = photons_of
        require(mode_a == mode_b, "Two photons of one annihilation disagree on the mode")
        if mode_a == "rest":
            require(energy_a == energy_b == electron_mass, "At-rest photon energy is not m_e")
            worst_rest = max(worst_rest, abs(math.fsum(x * y for x, y in zip(u, v)) + 1))
    require(worst_rest <= BACK_TO_BACK_TOLERANCE, "At-rest photons are not back to back")
    for event, item in enumerate(fates):
        positron = item.get("e+")
        if positron is not None and positron.outcome in ("rest", "flight"):
            require((event, positron.track_id) in groups, "Annihilated positron without photons")

    worst_energy = worst_momentum = 0.0
    flights = 0
    for row in _rows(native / "flight_checks.csv", FLIGHT_COLUMNS):
        flights += 1
        worst_energy = max(worst_energy, abs(float(row[2])))
        worst_momentum = max(worst_momentum, abs(float(row[3])))
    require(worst_energy <= FLIGHT_TOLERANCE and worst_momentum <= FLIGHT_TOLERANCE,
            "In-flight annihilation does not conserve energy and momentum")
    require(flights == sum(p[0][0] == "flight" for p in groups.values()),
            "In-flight checks do not match the annihilations")

    log = (native / "transport.log").read_text(errors="replace")
    overlaps = sum(line.startswith("Checking overlaps for volume") and line.rstrip().endswith("OK!")
                   for line in log.splitlines())
    require(overlaps == 3 and "Overlap is detected" not in log, "Geometry overlap check failed")

    checks = {
        "events": count,
        "deposits": expected_id,
        "capture_linked_deposits": linked,
        "annihilations": len(groups),
        "in_flight_annihilations": flights,
        "max_rest_back_to_back_residual": worst_rest,
        "max_flight_energy_residual_mev": worst_energy,
        "max_flight_momentum_residual_mev_c": worst_momentum,
        "overlap_checks_ok": overlaps,
    }
    return NativeRun(conditions, count, tuple(map(tuple, by_event)), tuple(fates),
                     tuple(captures), checks)


def delay_bins(delta_t_us: float) -> int:
    """Return a recorded delay as whole bins; both candidate times are bin edges."""
    bins = round(delta_t_us * BINS_PER_US)
    require(bins * BIN_US == delta_t_us, "Delay is not a whole number of bins")
    return bins


def in_range(bins: int, name: str) -> bool:
    """Return whether a delay in bins lies in a named [low, high) range."""
    low, high = RANGES[name]
    return low <= bins < high


def select(hits: Sequence[Hit], duration_us: float, selection: Selection
           ) -> tuple[tuple[Candidate, ...], tuple[Pair, ...]]:
    """Run the common candidate builder and greedy pairing (W = 30 us) on one interval.

    For the historical selection, a delayed-type candidate with a tank below the floor
    is reclassified as rejected before pairing; the shared ``EnergyCuts`` is unchanged.
    """
    candidates = build_candidates(hits, duration_us=duration_us, triad_ids=(TRIAD,),
                                  energy_cuts=selection.cuts)
    floor = selection.delayed_each_min_mev
    if floor is not None:
        candidates = tuple(
            replace(c, classification="rejected")
            if c.classification == "delayed" and min(c.energy_left_mev, c.energy_right_mev) < floor
            else c
            for c in candidates)
    return candidates, pair_candidates(candidates, window_us=WINDOW_US)


def early_pairs(candidates: Sequence[Candidate], pairs: Sequence[Pair]) -> tuple[int, int]:
    """Count pairs below 0.75 us, and those whose prompt also has a delayed in [0.75, 30] us.

    The R3 circuit ignores delays below 0.75 us; there, the second kind of prompt could
    have formed a pair with the later delayed candidate.
    """
    delayed = sorted(c.time_us for c in candidates if c.classification == "delayed")
    prompts = {c.candidate_id: c.time_us for c in candidates if c.classification == "prompt"}
    early = later = 0
    for pair in pairs:
        if delay_bins(pair.delta_t_us) >= HISTORICAL_MIN_DELAY_BINS:
            continue
        early += 1
        start = prompts[pair.prompt_candidate_id]
        low = bisect.bisect_left(delayed, start + HISTORICAL_MIN_DELAY_BINS * BIN_US)
        high = bisect.bisect_right(delayed, start + WINDOW_US)
        later += high > low
    return early, later


def capture_condition(left_mev: float, right_mev: float, floor_mev: float | None) -> bool:
    """E10's delayed condition on capture-photon deposits summed over the event.

    Both tanks positive (or at least the historical floor) and a sum of 3-11 MeV.
    """
    if floor_mev is None:
        sides = left_mev > 0 and right_mev > 0
    else:
        sides = left_mev >= floor_mev and right_mev >= floor_mev
    return sides and 3.0 <= left_mev + right_mev <= 11.0


@dataclass
class Tally:
    """Selection counts pooled over events or runs."""

    events: int = 0
    prompt_events: int = 0
    delayed_events: int = 0
    paired_events: int = 0
    multi_pair_events: int = 0
    pairs: int = 0
    early_pairs: int = 0
    early_pairs_with_later_delayed: int = 0
    ranges: Counter = field(default_factory=Counter)
    first_pair_ranges: Counter = field(default_factory=Counter)
    standard_pairs: Counter = field(default_factory=Counter)
    sum_bins: int = 0
    sum_bins_squared: int = 0
    histogram: list = field(default_factory=lambda: [0] * (WINDOW_BINS + 1))

    def add_pair(self, bins: int, first: bool, standard: bool) -> None:
        self.pairs += 1
        self.histogram[bins] += 1
        for name in RANGES:
            if in_range(bins, name):
                self.ranges[name] += 1
                self.first_pair_ranges[name] += first
                self.standard_pairs[name] += standard
        if in_range(bins, SIGNAL_RANGE):
            self.sum_bins += bins
            self.sum_bins_squared += bins * bins

    def merge(self, other: "Tally") -> None:
        for name in ("events", "prompt_events", "delayed_events", "paired_events",
                     "multi_pair_events", "pairs", "early_pairs",
                     "early_pairs_with_later_delayed", "sum_bins", "sum_bins_squared"):
            setattr(self, name, getattr(self, name) + getattr(other, name))
        for name in ("ranges", "first_pair_ranges", "standard_pairs"):
            getattr(self, name).update(getattr(other, name))
        self.histogram = [a + b for a, b in zip(self.histogram, other.histogram, strict=True)]

    def as_dict(self) -> dict:
        return {
            "events": self.events, "prompt_events": self.prompt_events,
            "delayed_events": self.delayed_events, "paired_events": self.paired_events,
            "multi_pair_events": self.multi_pair_events, "pairs": self.pairs,
            "early_pairs": self.early_pairs,
            "early_pairs_with_later_delayed": self.early_pairs_with_later_delayed,
            "ranges": {name: self.ranges[name] for name in RANGES},
            "first_pair_ranges": {name: self.first_pair_ranges[name] for name in RANGES},
            "standard_pairs": {name: self.standard_pairs[name] for name in RANGES},
            "sum_bins": self.sum_bins, "sum_bins_squared": self.sum_bins_squared,
            "delta_t_histogram": self.histogram,
        }

    @classmethod
    def from_dict(cls, data: Mapping) -> "Tally":
        tally = cls()
        for name in ("events", "prompt_events", "delayed_events", "paired_events",
                     "multi_pair_events", "pairs", "early_pairs",
                     "early_pairs_with_later_delayed", "sum_bins", "sum_bins_squared"):
            setattr(tally, name, data[name])
        for name in ("ranges", "first_pair_ranges", "standard_pairs"):
            setattr(tally, name, Counter(data[name]))
        tally.histogram = list(data["delta_t_histogram"])
        return tally


def _bin_events(run: NativeRun, times: Sequence[float] | None, duration_us: float):
    """Sum deposits per (event or interval, tank, bin) on the common clock.

    With ``times`` None, each event is its own interval from time 0 (stage 1). Otherwise
    every event is shifted by its time into one interval and bins hold all events (stage 2).
    Deposits at or after the interval end are dropped before binning.
    """
    groups: dict[tuple, list[float]] = defaultdict(list)
    sources: dict[tuple, set] = defaultdict(set)
    for event, deposits in enumerate(run.deposits):
        offset = 0.0 if times is None else times[event]
        interval = event if times is None else 0
        for item in deposits:
            time = item.time_us if times is None else offset + item.time_us
            if time >= duration_us:
                continue
            # Scaling by the power of two 8 is exact, so the half-open bin edges hold.
            key = (interval, int(time * BINS_PER_US), item.detector_id)
            groups[key].append(item.energy_mev)
            sources[key].add((event, item.source))
    return [(key, math.fsum(groups[key]), frozenset(sources[key])) for key in sorted(groups)]


def stage1(run: NativeRun, seed: int) -> dict:
    """Select every event in its own 64 us interval and count against the truth.

    Hit IDs are a permutation from stream 12 seeded with the Geant4 seed; with one hit
    per tank and bin they never decide a pairing.
    """
    binned = _bin_events(run, None, STAGE1_DURATION_US)
    ids = make_rng(seed, EXPERIMENT_ID, StreamId.HIT_ID_ASSIGNMENT).permutation(len(binned))
    hits_by_event: list[list[Hit]] = [[] for _ in range(run.count)]
    origin: dict[int, frozenset] = {}
    for raw_id, ((event, k, tank), energy, contributions) in zip(ids, binned, strict=True):
        hit_id = int(raw_id)
        hits_by_event[event].append(Hit(hit_id, k * BIN_US, tank, energy))
        origin[hit_id] = frozenset(source for _, source in contributions)

    tallies = {s.name: Tally() for s in SELECTIONS}
    for event, hits in enumerate(hits_by_event):
        hits.sort(key=lambda hit: hit.hit_id)
        for selection in SELECTIONS:
            tally = tallies[selection.name]
            candidates, pairs = select(hits, STAGE1_DURATION_US, selection)
            kinds = Counter(c.classification for c in candidates)
            tally.events += 1
            tally.prompt_events += kinds["prompt"] > 0
            tally.delayed_events += kinds["delayed"] > 0
            tally.paired_events += bool(pairs)
            tally.multi_pair_events += len(pairs) > 1
            if selection is HISTORICAL:
                early, later = early_pairs(candidates, pairs)
                tally.early_pairs += early
                tally.early_pairs_with_later_delayed += later
            for index, pair in enumerate(pairs):
                prompt = set().union(*(origin[h] for h in pair.prompt_candidate_id))
                delayed = set().union(*(origin[h] for h in pair.delayed_candidate_id))
                tally.add_pair(delay_bins(pair.delta_t_us), index == 0,
                               "positron" in prompt and "capture" in delayed)
    return {"selections": {name: t.as_dict() for name, t in tallies.items()},
            "truth": stage1_truth(run)}


def stage1_truth(run: NativeRun) -> dict:
    """Neutron fates, captures and the R3 Eq. (2) factors, from the truth tables only."""
    outcomes = Counter()
    nuclei = Counter()
    target = cadmium_window = by_11 = target_by_11 = captured = 0
    eps3 = Counter()
    for event, item in enumerate(run.fates):
        for particle, fate in item.items():
            outcomes[f"{particle}:{fate.outcome}:{fate.volume}"] += 1
        neutron = item.get("neutron")
        if neutron is None or neutron.outcome != "captured":
            continue
        captured += 1
        by_11 += neutron.time_us <= 11
        nuclei[f"{neutron.volume}:{neutron.capture_z}:{neutron.capture_a}"] += 1
        if neutron.volume != "Target":
            continue
        target += 1
        target_by_11 += neutron.time_us <= 11
        if neutron.capture_z == CADMIUM_Z and 0.75 <= neutron.time_us < 7:
            cadmium_window += 1
            sums = {tank: math.fsum(d.energy_mev for d in run.deposits[event]
                                    if d.source == "capture" and d.detector_id == tank)
                    for tank in TANKS}
            for selection in SELECTIONS:
                eps3[selection.name] += capture_condition(
                    sums["T0:L"], sums["T0:R"], selection.delayed_each_min_mev)
    thermal = [c for c in run.captures if c.z == CADMIUM_Z and c.kinetic_mev <= THERMAL_MAX_MEV]
    return {
        "events": run.count,
        "outcomes": dict(sorted(outcomes.items())),
        "primary_neutron_capture_nuclei": dict(sorted(nuclei.items())),
        "primary_neutron_captured": captured,
        "primary_neutron_captured_by_11us": by_11,
        "target_captured": target,
        "target_captured_by_11us": target_by_11,
        "target_cadmium_0.75_7us": cadmium_window,
        "capture_condition_met": {name: eps3[name] for name in (s.name for s in SELECTIONS)},
        "cadmium_captures_all_neutrons": sum(c.z == CADMIUM_Z for c in run.captures),
        "thermal_cadmium_captures": len(thermal),
        "thermal_cadmium_113": sum(c.a == 113 for c in thermal),
    }


@dataclass(frozen=True)
class Stage2Observation:
    """One continuous interval with its truth kept apart from the hits."""

    hits: tuple[Hit, ...]
    hit_events: dict[int, frozenset]  # hit ID -> {(event ID, source)}
    events: tuple[EventTruth, ...]
    signal_events: int
    background_counts: dict[str, int]


def stage2_observation(seed: int, run: NativeRun | None = None,
                       times: Sequence[float] | None = None) -> Stage2Observation:
    """Build one 100 s interval: binned signal deposits plus the E04 backgrounds.

    The backgrounds use the E04 generator, streams 6-11, at 400 Hz per type with
    experiment ID 7. Their times are quantized to the same bins and they are not merged
    with signal hits. All hit IDs come from one permutation on stream 12.

    Args:
        seed: The Python seed of the run (ON 701-710, OFF 751-760).
        run: Transported events for an ON run; None for OFF.
        times: Generated event times in microseconds, one per transported event.
    """
    require((run is None) == (times is None), "Signal needs both the run and its times")
    events: list[EventTruth] = []
    pending: list[tuple[int, str, float, frozenset]] = []
    signal = 0
    if run is not None:
        require(len(times) == run.count, "One time per transported event is required")
        for event, time in enumerate(times):
            require(0 <= time < STAGE2_DURATION_US, "Event time outside the interval")
            events.append(EventTruth(event, 0, "signal", time, source_event_id=event))
        signal = run.count
        for (_, k, tank), energy, contributions in _bin_events(run, times, STAGE2_DURATION_US):
            pending.append((k, tank, energy, contributions))
    config = GenerationConfig(prompt_rate_hz=BACKGROUND_HZ, delayed_rate_hz=BACKGROUND_HZ)
    counts = {}
    for stage in ("prompt", "delayed"):
        generated = []
        before = len(events)
        _append_background(events, generated, STAGE2_DURATION_S, STAGE2_DURATION_US, config,
                           seed, EXPERIMENT_ID, stage=stage)
        counts[stage] = len(events) - before
        for item in generated:
            k = int(item.time_us * BINS_PER_US)
            pending.append((k, f"{TRIAD}:{item.side}", item.energy_mev,
                            frozenset({(item.event_id, "background")})))
    ids = make_rng(seed, EXPERIMENT_ID, StreamId.HIT_ID_ASSIGNMENT).permutation(len(pending))
    hits = []
    hit_events = {}
    for raw_id, (k, tank, energy, contributions) in zip(ids, pending, strict=True):
        hit_id = int(raw_id)
        hits.append(Hit(hit_id, k * BIN_US, tank, energy))
        hit_events[hit_id] = contributions
    hits.sort(key=lambda hit: hit.hit_id)
    return Stage2Observation(tuple(hits), hit_events, tuple(events), signal, counts)


def pair_is_signal(pair: Pair, observation: Stage2Observation) -> bool:
    """A true signal pair: every hit of both candidates comes from one IBD event."""
    events = set()
    for hit_id in (*pair.prompt_candidate_id, *pair.delayed_candidate_id):
        events.update(event for event, _ in observation.hit_events[hit_id])
    return len(events) == 1 and next(iter(events)) < observation.signal_events


def accidental_range(prompts: int, delayed: int, name: str) -> tuple[float, float]:
    """Expected accidental pairs in a [low, high) bin range, from the window ends.

    Bins [low, high) are the recorded delays ((low - 1) q, (high - 1) q], so the estimate
    is the E09 window estimate at the upper end minus that at the lower end.
    """
    low, high = RANGES[name]
    upper, _ = accidental_estimate(prompts, delayed, (high - 1) * BIN_US, STAGE2_DURATION_US)
    lower, _ = accidental_estimate(prompts, delayed, (low - 1) * BIN_US, STAGE2_DURATION_US)
    mean = upper - lower
    variance = mean**2 * (1 / prompts + 1 / delayed) if prompts and delayed else 0.0
    return mean, variance


def stage2_counts(observation: Stage2Observation, selection: Selection
                  ) -> tuple[dict, tuple[Candidate, ...], tuple[Pair, ...], list[bool]]:
    """Select one interval and count pairs per range, with and without the truth."""
    candidates, pairs = select(observation.hits, STAGE2_DURATION_US, selection)
    kinds = Counter(c.classification for c in candidates)
    used = set()
    signal_flags = []
    ranges = {name: {"accepted": 0, "signal": 0, "accidental": 0} for name in RANGES}
    sums = {"all": [0, 0], "signal": [0, 0]}
    histogram = [0] * (WINDOW_BINS + 1)
    classified = {c.candidate_id: c.classification for c in candidates}
    for pair in pairs:
        require(classified[pair.prompt_candidate_id] == "prompt"
                and classified[pair.delayed_candidate_id] == "delayed", "Pair of the wrong kinds")
        require(not {pair.prompt_candidate_id, pair.delayed_candidate_id} & used,
                "Candidate used twice")
        used.update((pair.prompt_candidate_id, pair.delayed_candidate_id))
        bins = delay_bins(pair.delta_t_us)
        require(1 <= bins <= WINDOW_BINS, "Pair outside the window")
        histogram[bins] += 1
        is_signal = pair_is_signal(pair, observation)
        signal_flags.append(is_signal)
        for name in RANGES:
            if in_range(bins, name):
                ranges[name]["accepted"] += 1
                ranges[name]["signal" if is_signal else "accidental"] += 1
        if in_range(bins, SIGNAL_RANGE):
            for key in ("all", "signal") if is_signal else ("all",):
                sums[key][0] += bins
                sums[key][1] += bins * bins
    early, later = early_pairs(candidates, pairs)
    record = {
        "prompt_candidates": kinds["prompt"], "delayed_candidates": kinds["delayed"],
        "rejected_candidates": kinds["rejected"], "accepted_pairs": len(pairs),
        "ranges": ranges,
        "sum_bins": {key: value[0] for key, value in sums.items()},
        "sum_bins_squared": {key: value[1] for key, value in sums.items()},
        "early_pairs": early, "early_pairs_with_later_delayed": later,
        "accidental_estimate": {
            name: dict(zip(("mean", "variance"), accidental_range(kinds["prompt"],
                                                                  kinds["delayed"], name)))
            for name in RANGES},
        "delta_t_histogram": histogram,
    }
    return record, candidates, pairs, signal_flags


def r3_net(on_range: int, side_range: int) -> tuple[float, float]:
    """R3's net count: K[0.75, 7) - K[11, 25) x 6.25/14, with Poisson variance."""
    return on_range - side_range * SIDE_SCALE, on_range + side_range * SIDE_SCALE**2


def r3_mean(count: int, sum_bins: int, sum_bins_squared: int, side: int) -> tuple[float, float]:
    """Mean delay in [0.75, 7) after removing R3's flat accidental estimate.

    With S and Q the sum and the sum of squares of the delays, K their number and
    A = side x 6.25/14, m = (S - A mu) / (K - A) with mu = 3.8125 us. The variance treats
    the pairs as a compound Poisson process and the side band as an independent Poisson
    count (delta method).
    """
    total, squares = sum_bins * BIN_US, sum_bins_squared * BIN_US**2
    accidental = side * SIDE_SCALE
    net = count - accidental
    require(net > 0, "No net pairs to average")
    mean = (total - accidental * FLAT_MEAN_US) / net
    variance = (squares - 2 * mean * total + mean**2 * count
                + (mean - FLAT_MEAN_US) ** 2 * side * SIDE_SCALE**2) / net**2
    return mean, variance


def sample_mean(count: int, sum_bins: int, sum_bins_squared: int) -> tuple[float, float]:
    """Mean delay and the variance of the mean, from whole-bin sums."""
    require(count > 1, "Need at least two pairs")
    mean = sum_bins / count
    spread = (sum_bins_squared - sum_bins**2 / count) / (count - 1)
    return mean * BIN_US, spread / count * BIN_US**2


def ratio(a: float, var_a: float, b: float, var_b: float) -> tuple[float, float]:
    """Return a / b and its delta-method variance, treating a and b as independent."""
    require(b != 0, "Ratio with a zero denominator")
    value = a / b
    return value, value**2 * (var_a / a**2 + var_b / b**2) if a else var_a / b**2
