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
    sample_times = np.arange(0, observation.duration_us, 0.01)
    candidates = build_candidates(
        observation.hits, duration_us=observation.duration_us, triad_ids=("T0",)
    )
    windows = (2, 4)
    results = tuple(
        pair_candidates(candidates, window_us=window) for window in windows
    )
    prompts = tuple(c for c in candidates if c.classification == "prompt")
    delays = tuple(c for c in candidates if c.classification == "delayed")
    if (
        len(candidates) != 2 or len(prompts) != 1 or len(delays) != 1
        or tuple(map(len, results)) != (0, 1)
        or results[1][0].delta_t_us != 4
    ):
        raise RuntimeError("Unexpected selection in the schematic example")
    prompt, delayed = prompts[0], delays[0]
    candidates_by_id = {c.candidate_id: c for c in candidates}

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
    labels = []
    for index, (window, pairs) in enumerate(zip(windows, results, strict=True)):
        timeline.hlines(
            index, prompt.time_us, prompt.time_us + window,
            color="steelblue", linewidth=3,
        )
        labels.append(f"{window} us: {'accepted' if pairs else 'rejected'}")
    timeline.axvline(
        prompt.time_us, color="black", linestyle=":", label="Prompt"
    )
    timeline.axvline(
        delayed.time_us, color="darkorange", linestyle="--", label="Delayed"
    )
    for index, pairs in enumerate(results):
        if pairs:
            timeline.scatter(
                [candidates_by_id[pair.delayed_candidate_id].time_us
                 for pair in pairs],
                [index] * len(pairs), color="darkorange", zorder=3,
            )
    timeline.set_yticks(range(len(windows)), labels)
    timeline.set_ylim(-0.6, 1.6)
    timeline.set_xlabel("Observation time (us)")
    timeline.set_xlim(0, observation.duration_us)
    timeline.legend(loc="upper right")
    figure.suptitle("Schematic pulses (not detector response) and discrete selection")
    figure.savefig(args.output)
    pair_counts = " / ".join(str(len(pairs)) for pairs in results)
    window_labels = " / ".join(str(window) for window in windows)
    print(
        f"Saved {args.output}; {len(candidates)} candidates, "
        f"{pair_counts} pairs at {window_labels} us"
    )


if __name__ == "__main__":
    main()
