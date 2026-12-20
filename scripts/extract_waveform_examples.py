"""Extract short stretches of the formal raw runs for the waveform figures.

The formal raw bundles are not tracked by Git. This script copies the few candidates that
the slides draw, together with the rule that selected them, into a small tracked file.
Every rule takes the first match in time order, so nothing is picked by eye.
"""

import argparse
import csv
import json
from bisect import bisect_left
from hashlib import file_digest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SEED = 42
MIXED_BLOCK_US = 2000
MIXED_WINDOW_US = 8
ROWS = 8
ROW_SPAN_US = 32
STOLEN_WINDOWS_US = (16, 32)


def read_rows(path):
    """Read a formal CSV table."""
    with path.open(newline="") as source:
        return list(csv.DictReader(source, strict=True))


def read_candidates(run):
    """Join candidates with their truth; return them in time order and by left hit ID."""
    origins = {row["event_id"]: row["origin"] for row in read_rows(run / "events.csv")}
    events = {row["hit_id"]: row["event_id"] for row in read_rows(run / "hit_truth.csv")}
    candidates = []
    for row in read_rows(run / "candidates.csv"):
        event_id = events[row["left_hit_id"]]
        if event_id != events[row["right_hit_id"]] or row["classification"] == "rejected":
            raise ValueError("Expected pure, classified candidates in the formal runs")
        candidates.append({
            "observation_id": int(row["observation_id"]),
            "left_hit_id": int(row["left_hit_id"]),
            "right_hit_id": int(row["right_hit_id"]),
            "time_us": float(row["time_us"]),
            "energy_left_mev": float(row["energy_left_mev"]),
            "energy_right_mev": float(row["energy_right_mev"]),
            "stage": row["classification"],
            "origin": origins[event_id],
            "event_id": int(event_id),
        })
    candidates.sort(key=lambda c: (c["observation_id"], c["time_us"], c["left_hit_id"]))
    return candidates, {c["left_hit_id"]: c for c in candidates}


def read_pairs(run, window_us, by_left):
    """Return accepted (prompt, delayed) candidates for one stored window."""
    return [
        (by_left[int(row["prompt_left_hit_id"])], by_left[int(row["delayed_left_hit_id"])])
        for row in read_rows(run / f"selections/w{window_us}/pairs.csv")
    ]


def is_true(pair):
    """A true pair joins the two stages of one signal event."""
    prompt, delayed = pair
    return prompt["origin"] == "signal" and prompt["event_id"] == delayed["event_id"]


def between(candidates, times, start, stop):
    """Return candidates with start <= time < stop."""
    return candidates[bisect_left(times, start):bisect_left(times, stop)]


def mixed_example(candidates, times, pairs):
    """Find the first block holding exactly one true and one false accepted pair."""
    blocks = {}
    for pair in pairs:
        blocks.setdefault(int(pair[0]["time_us"] // MIXED_BLOCK_US), []).append(pair)
    for index in sorted(blocks):
        start, stop = index * MIXED_BLOCK_US, (index + 1) * MIXED_BLOCK_US
        found = blocks[index]
        if (sorted(map(is_true, found)) == [False, True]
                and all(delayed["time_us"] < stop for _, delayed in found)):
            return {
                "rule": f"first {MIXED_BLOCK_US} us block of E04 seed {SEED} with exactly one true "
                        f"and one false pair accepted at W = {MIXED_WINDOW_US} us",
                "start_us": start, "duration_us": MIXED_BLOCK_US, "window_us": MIXED_WINDOW_US,
                "candidates": between(candidates, times, start, stop),
                "pairs": [{"prompt": p["left_hit_id"], "delayed": d["left_hit_id"], "true": is_true((p, d))}
                          for p, d in found],
            }
    raise ValueError("No mixed example in this run")


def stolen_example(candidates, times, pairs):
    """Find the first true pair that a background prompt breaks when the window doubles."""
    narrow, wide = STOLEN_WINDOWS_US
    kept = {p["event_id"]: (p, d) for p, d in pairs[narrow] if is_true((p, d))}
    thieves = {d["left_hit_id"]: p for p, d in pairs[wide] if not is_true((p, d))}
    for prompt, delayed in sorted(kept.values(), key=lambda pair: pair[0]["time_us"]):
        thief = thieves.get(delayed["left_hit_id"])
        if thief is None or thief["origin"] != "background":
            continue
        gap = prompt["time_us"] - thief["time_us"]
        delay = delayed["time_us"] - prompt["time_us"]
        start = thief["time_us"] - 10
        near = between(candidates, times, start, start + 50)
        # Keep the geometry legible: nothing else nearby and no interval close to a window edge.
        if len(near) == 3 and gap >= narrow + 2 and gap + delay <= wide - 4 and 2 <= delay <= narrow - 4:
            return {
                "rule": f"first signal of E04 seed {SEED} accepted at W = {narrow} us whose delayed candidate "
                        f"goes to a background prompt at W = {wide} us, with only these three candidates "
                        "in 50 us and every interval at least 2 us away from a window edge",
                "windows_us": STOLEN_WINDOWS_US,
                "candidates": near,
            }
    raise ValueError("No legible stolen pair in this run")


def background_rows(candidates, times):
    """Align the first background prompts that have any delayed candidate within the span."""
    prompts = [c for c in candidates if c["stage"] == "prompt"]
    rows, seen = [], 0
    for prompt in prompts:
        seen += 1
        near = between(candidates, times, prompt["time_us"], prompt["time_us"] + ROW_SPAN_US)
        if any(c["stage"] == "delayed" for c in near):
            rows.append({"prompt": prompt["left_hit_id"], "candidates": near})
        if len(rows) == ROWS:
            break
    partnered = sum(
        any(c["stage"] == "delayed" for c in
            between(candidates, times, p["time_us"], p["time_us"] + ROW_SPAN_US))
        for p in prompts
    )
    return {
        "rule": f"first {ROWS} prompts of E02 seed {SEED} followed by a delayed candidate within {ROW_SPAN_US} us",
        "span_us": ROW_SPAN_US, "prompts_scanned": seen,
        "prompts_total": len(prompts), "prompts_with_partner": partnered, "rows": rows,
    }


def signal_rows(candidates):
    """Align the first signal events without any selection."""
    rows = {}
    for candidate in candidates:
        if candidate["observation_id"] < ROWS:
            rows.setdefault(candidate["observation_id"], []).append(candidate)
    return {
        "rule": f"first {ROWS} signal events of E03 seed {SEED}, without any selection",
        "span_us": ROW_SPAN_US,
        "rows": [{"prompt": row[0]["left_hit_id"], "candidates": row} for _, row in sorted(rows.items())],
    }


def extract(run):
    """Apply the rules that belong to one formal run."""
    candidates, by_left = read_candidates(run)
    times = [c["time_us"] for c in candidates]
    if run.name.startswith("formal-v1-E03"):
        return {"signal_rows": signal_rows(candidates)}
    if run.name.startswith("formal-v1-E02"):
        return {"background_rows": background_rows(candidates, times)}
    pairs = {w: read_pairs(run, w, by_left) for w in (MIXED_WINDOW_US, *STOLEN_WINDOWS_US)}
    return {
        "mixed": mixed_example(candidates, times, pairs[MIXED_WINDOW_US]),
        "stolen": stolen_example(candidates, times, pairs),
    }


def provenance(run):
    """Hash the raw tables that the rules read."""
    result = {}
    for path in sorted(run.rglob("*.csv")):
        with path.open("rb") as source:
            result[str(path.relative_to(run))] = file_digest(source, "sha256").hexdigest()
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw-dir", type=Path, default=ROOT / "data/raw")
    parser.add_argument("--output", type=Path,
                        default=ROOT / "data/results/formal-v1-waveforms/examples.json")
    args = parser.parse_args()
    runs = [args.raw_dir / f"formal-v1-{e}-s{SEED}" for e in ("E02", "E03", "E04")]
    report = {"schema_version": "1.0.0", "source_batch": "formal-v1", "seed": SEED,
              "raw_sha256": {run.name: provenance(run) for run in runs}}
    for run in runs:
        report.update(extract(run))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    print(f"Saved {args.output}")
