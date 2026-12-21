"""Observation building and event-level counts for particles from outside (E11, E12).

Geant4 sums each tank's deposits per event in 0.125 us bins and numbers the bins
itself. Each binned sum becomes one observed hit; every event is an independent
observation interval passed to the common, truth-free selector.
"""

import csv
import math
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

from .coincidence import build_candidates, pair_candidates
from .config import EnergyCuts
from .models import Candidate, Hit

BIN_US = 0.125
WINDOWS_US = (1, 2, 4, 8, 16, 32)
DEPOSIT_COLUMNS = ("event_id", "detector_id", "bin", "first_time_us", "energy_mev", "steps")


def require(condition: bool, message: str) -> None:
    """Reject inconsistent native data, also under ``python -O``."""
    if not condition:
        raise ValueError(message)


@dataclass(frozen=True, slots=True)
class BinnedDeposit:
    """One tank's summed deposit within one event and one time bin."""

    event_id: int
    detector_id: str
    bin: int
    first_time_us: float
    energy_mev: float
    steps: int

    @property
    def time_us(self) -> float:
        """Return the bin's left edge; a power-of-two width keeps it exact."""
        return self.bin * BIN_US


def read_deposits(
    path: Path, events: int, detectors: Iterable[str]
) -> dict[int, list[BinnedDeposit]]:
    """Read and validate binned deposits, grouped by event in file order."""
    detectors = set(detectors)
    grouped: dict[int, list[BinnedDeposit]] = defaultdict(list)
    seen = set()
    previous = None
    with path.open(newline="") as source:
        reader = csv.DictReader(source, strict=True)
        require(tuple(reader.fieldnames or ()) == DEPOSIT_COLUMNS, "Unexpected deposit columns")
        for row in reader:
            item = BinnedDeposit(
                int(row["event_id"]), row["detector_id"], int(row["bin"]),
                float(row["first_time_us"]), float(row["energy_mev"]), int(row["steps"]),
            )
            key = (item.event_id, item.detector_id, item.bin)
            require(0 <= item.event_id < events, "Deposit refers to an unknown event")
            require(item.detector_id in detectors, f"Unknown detector: {item.detector_id}")
            require(key not in seen, "Duplicate event, detector and bin")
            require(previous is None or item.event_id >= previous, "Deposits out of event order")
            require(item.bin >= 0 and item.steps >= 1, "Invalid bin or step count")
            require(math.isfinite(item.energy_mev) and item.energy_mev > 0, "Non-positive deposit")
            # Geant4 numbers bins by floor(time / 125 ns); allow only its decimal rounding.
            lower = item.bin * BIN_US
            slack = 4 * math.ulp(lower + BIN_US)
            require(lower - slack <= item.first_time_us < lower + BIN_US + slack,
                    "First deposit time outside its bin")
            seen.add(key)
            previous = item.event_id
            grouped[item.event_id].append(item)
    return grouped


@dataclass(frozen=True, slots=True)
class EventSelection:
    """Candidates and pairs of one event, from the common selector."""

    candidates: tuple[Candidate, ...]
    pairs_by_window: Mapping[float, int]


def select_event(
    deposits: Iterable[BinnedDeposit],
    detector_map: Mapping[str, str],
    *,
    first_hit_id: int,
    windows_us: Iterable[float] = WINDOWS_US,
    triad_id: str,
    energy_cuts: EnergyCuts = EnergyCuts(),
) -> tuple[EventSelection, int]:
    """Run the common candidate builder and pairing on one event.

    Args:
        deposits: The event's binned deposits.
        detector_map: Native tank name to observed detector ID (``triad:L``/``triad:R``);
            other tanks are ignored here.
        first_hit_id: Hit IDs are assigned sequentially from this value in deposit order.
            They carry no origin, and with one hit per tank and bin they never decide a
            pairing.
        windows_us: Coincidence windows in microseconds.
        triad_id: The registered triad.
        energy_cuts: Candidate energy conditions.

    Returns:
        The event selection and the next unused hit ID.
    """
    hits = []
    next_id = first_hit_id
    for item in deposits:
        detector = detector_map.get(item.detector_id)
        if detector is None:
            continue
        hits.append(Hit(next_id, item.time_us, detector, item.energy_mev))
        next_id += 1
    duration = max((hit.time_us for hit in hits), default=0.0) + BIN_US
    candidates = build_candidates(
        hits, duration_us=duration, triad_ids=(triad_id,), energy_cuts=energy_cuts
    )
    pairs = {
        window: len(pair_candidates(candidates, window_us=window)) for window in windows_us
    }
    return EventSelection(candidates, pairs), next_id


def veto_bins(deposits: Iterable[BinnedDeposit], veto_detector: str) -> set[int]:
    """Return the bins in which the veto tank has a positive deposit."""
    return {item.bin for item in deposits if item.detector_id == veto_detector}
