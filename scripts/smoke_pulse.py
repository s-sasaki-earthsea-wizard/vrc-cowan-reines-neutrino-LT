"""Render a small, deterministic display-only waveform example."""

import argparse
from pathlib import Path

import numpy as np
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure

from cowan_reines.coincidence import build_candidates, pair_candidates
from cowan_reines.models import Hit, Observation
from cowan_reines.pulse_shape import render_waveform


def main() -> None:
    """Save a schematic with waveforms and the separate discrete selection."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="Output PNG path")
    args = parser.parse_args()

    observation = Observation(
        0, 8,
        (
            Hit(0, 1, "T0:L", 0.3), Hit(1, 1, "T0:R", 0.4),
            Hit(2, 2.5, "T0:L", 0.5),
            Hit(3, 5, "T0:L", 2), Hit(4, 5, "T0:R", 3),
        ),
    )
    sample_times = np.arange(0, 8, 0.01)
    candidates = build_candidates(
        observation.hits, duration_us=observation.duration_us, triad_ids=("T0",)
    )
    pairs_short = pair_candidates(candidates, window_us=2)
    pairs_long = pair_candidates(candidates, window_us=4)
    assert len(candidates) == 2
    assert len(pairs_short) == 0 and len(pairs_long) == 1
    assert pairs_long[0].delta_t_us == 4

    figure = Figure(figsize=(9, 6), layout="constrained")
    FigureCanvasAgg(figure)
    axes = figure.subplots(3, 1, sharex=True, height_ratios=[1, 1, 1.2])
    for ax, detector in zip(axes[:2], ("T0:L", "T0:R"), strict=True):
        amplitude = render_waveform(
            observation, sample_times, detector_id=detector
        )
        ax.plot(sample_times, amplitude, color="teal")
        ax.set_ylabel(f"{detector}\na.u.")
        ax.set_ylim(bottom=0)
    timeline = axes[2]
    for index, window in enumerate((2, 4)):
        timeline.hlines(index, 1, 1 + window, color="steelblue", linewidth=3)
    timeline.axvline(1, color="black", linestyle=":", label="Prompt")
    timeline.axvline(5, color="darkorange", linestyle="--", label="Delayed")
    timeline.scatter([5], [1], color="darkorange", zorder=3)
    timeline.set_yticks([0, 1], ["2 us: rejected", "4 us: accepted"])
    timeline.set_ylim(-0.6, 1.6)
    timeline.set_xlabel("Observation time (us)")
    timeline.set_xlim(0, 8)
    timeline.legend(loc="upper right")
    figure.suptitle("Schematic pulses (not detector response) and discrete selection")
    figure.savefig(args.output)
    print(f"Saved {args.output}; 2 candidates, 0 / 1 pairs at 2 / 4 us")


if __name__ == "__main__":
    main()
