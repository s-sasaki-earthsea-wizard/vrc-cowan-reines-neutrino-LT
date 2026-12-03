"""Display-only pulse shapes, independent of coincidence selection."""

from dataclasses import dataclass

import numpy as np
from numpy.typing import ArrayLike, NDArray

from .models import Observation, split_detector_id, validate_quantity


@dataclass(frozen=True, slots=True)
class PulseShape:
    """Illustrative linear rise and exponential decay, in microseconds.

    These parameters are arbitrary display settings, not detector response
    measurements or neutron capture time constants.
    """

    rise_us: float = 0.1
    decay_us: float = 0.2

    def __post_init__(self) -> None:
        for name in ("rise_us", "decay_us"):
            object.__setattr__(
                self, name,
                validate_quantity(getattr(self, name), name, positive=True),
            )


def render_waveform(
    observation: Observation,
    sample_times_us: ArrayLike,
    *,
    detector_id: str,
    shape: PulseShape = PulseShape(),
) -> NDArray[np.float64]:
    """Render the summed illustrative pulses for one detector and interval.

    Args:
        observation: Observed hits in a single half-open time interval.
        sample_times_us: Strictly increasing, finite sample times in that
            interval. Integer and real floating-point arrays are accepted.
        detector_id: Detector whose hits contribute to the waveform.
        shape: Positive rise duration and decay constant in microseconds.

    Returns:
        A new float64 array, with arbitrary amplitude units. The peak of
        each isolated pulse equals the numeric hit energy in MeV.

    Raises:
        TypeError: An argument has an unsupported type.
        ValueError: Sample times, detector ID, or summed amplitude are invalid.
    """
    if not isinstance(observation, Observation):
        raise TypeError("Expected an Observation")
    if not isinstance(shape, PulseShape):
        raise TypeError("Expected a PulseShape")
    split_detector_id(detector_id)

    samples = np.asarray(sample_times_us)
    if samples.dtype.kind not in ("i", "u", "f"):
        raise TypeError("Sample times must be real numbers")
    with np.errstate(over="ignore", under="ignore"):
        times = samples.astype(np.float64, copy=False)
    if times.ndim != 1:
        raise ValueError("Sample times must be one-dimensional")
    if (
        not np.isfinite(times).all()
        or np.any(times < 0)
        or np.any(times >= observation.duration_us)
        or np.any(times[1:] <= times[:-1])
    ):
        raise ValueError(
            "Sample times must be finite, strictly increasing, and inside "
            "the observation"
        )

    result = np.zeros(times.shape, dtype=np.float64)
    hits = sorted(
        (hit for hit in observation.hits
         if hit.detector_id == detector_id and hit.energy_mev > 0),
        key=lambda hit: (hit.time_us, hit.hit_id),
    )
    for hit in hits:
        # Skip pre-hit samples without constructing a hit-by-sample matrix.
        start = np.searchsorted(times, hit.time_us, side="left")
        elapsed = times[start:] - hit.time_us
        rising = elapsed <= shape.rise_us
        amplitude = np.empty_like(elapsed)
        with np.errstate(over="ignore", under="ignore"):
            amplitude[rising] = hit.energy_mev * (
                elapsed[rising] / shape.rise_us
            )
            amplitude[~rising] = hit.energy_mev * np.exp(
                -(elapsed[~rising] - shape.rise_us) / shape.decay_us
            )
            result[start:] += amplitude

    if not np.isfinite(result).all():
        raise ValueError("Summed waveform amplitude must be finite")
    return result
