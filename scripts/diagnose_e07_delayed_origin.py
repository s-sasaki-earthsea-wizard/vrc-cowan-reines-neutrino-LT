"""Count where the E07 stage 1 delayed-type candidates come from (post-hoc diagnostic).

This count was added after the formal E07 run and is not in docs/e07_ibd_cadmium_plan.md.
It explains why the Cd-free level has more delayed-type candidates than predicted.

For every stage 1 event (its own 64 us interval, main selection), each delayed-type
candidate is classified by its bin (0, the bin of the positron, or later) and by the
truth sources of the deposits in its two hits (positron, neutron, capture photons).
The input files are checked against the SHA-256 values in the aggregate before reading.
An existing output is never replaced.
Usage: python scripts/diagnose_e07_delayed_origin.py AGGREGATE RAW_ROOT OUTPUT
"""

import argparse
import hashlib
import json
import subprocess
from collections import Counter
from pathlib import Path

from cowan_reines import ibd_response as ibd
from cowan_reines.models import Hit
from cowan_reines.rng import StreamId, make_rng

ROOT = Path(__file__).resolve().parents[1]
NATIVE_FILES = ("conditions.json", "inputs/primaries.csv", "primaries.csv", "fates.csv",
                "capture_photons.csv", "deposits.csv", "captures.csv",
                "annihilation_photons.csv", "flight_checks.csv", "transport.log")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def origin_label(sources: frozenset) -> str:
    """Join the truth sources of a candidate in a fixed order, e.g. 'positron+capture'."""
    return "+".join(name for name in ibd.SOURCES if name in sources)


def count_run(native: Path, seed: int) -> dict:
    """Classify the delayed-type candidates of one run by bin and truth source."""
    run = ibd.read_native(native)
    binned = ibd._bin_events(run, None, ibd.STAGE1_DURATION_US)
    # Same hit IDs as the summarizer; the classification does not depend on them.
    ids = make_rng(seed, ibd.EXPERIMENT_ID, StreamId.HIT_ID_ASSIGNMENT).permutation(len(binned))
    hits_by_event: list[list[Hit]] = [[] for _ in range(run.count)]
    origin: dict[int, frozenset] = {}
    for raw_id, ((event, k, tank), energy, contributions) in zip(ids, binned, strict=True):
        hit_id = int(raw_id)
        hits_by_event[event].append(Hit(hit_id, k * ibd.BIN_US, tank, energy))
        origin[hit_id] = frozenset(source for _, source in contributions)

    candidates_by = Counter()
    events_by = Counter()
    for hits in hits_by_event:
        hits.sort(key=lambda hit: hit.hit_id)
        candidates, _ = ibd.select(hits, ibd.STAGE1_DURATION_US, ibd.MAIN)
        delayed = [c for c in candidates if c.classification == "delayed"]
        if not delayed:
            continue
        kinds = set()
        for candidate in delayed:
            when = "bin0" if candidate.time_us == 0 else "later"
            sources = frozenset().union(*(origin[h] for h in candidate.candidate_id))
            label = f"{when}:{origin_label(sources)}"
            candidates_by[label] += 1
            kinds.add(when)
        events_by["any"] += 1
        events_by["bin0_only" if kinds == {"bin0"} else
                  "later_only" if kinds == {"later"} else "both"] += 1
    return {"events": run.count, "delayed_events": dict(sorted(events_by.items())),
            "delayed_candidates": dict(sorted(candidates_by.items()))}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("aggregate", type=Path)
    parser.add_argument("raw_root", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.output.exists():
        parser.error(f"{args.output} exists; choose a new output")
    aggregate = json.loads(args.aggregate.read_text())

    levels = {}
    for label, records in aggregate["runs"].items():
        runs, pooled_events, pooled_candidates, events = {}, Counter(), Counter(), 0
        for record in records:
            native = args.raw_root / record["run_id"]
            for name in NATIVE_FILES:
                ibd.require(sha256(native / name) == record["raw_sha256"][name],
                            f"{record['run_id']}/{name} differs from the aggregate")
            print(f"Delayed origin: {record['run_id']}", flush=True)
            counts = count_run(native, record["seed"])
            ibd.require(counts["delayed_events"].get("any", 0)
                        == record["stage1"]["selections"]["main"]["delayed_events"],
                        f"{record['run_id']}: delayed events differ from the aggregate")
            runs[record["run_id"]] = counts
            events += counts["events"]
            pooled_events.update(counts["delayed_events"])
            pooled_candidates.update(counts["delayed_candidates"])
        levels[label] = {"events": events, "delayed_events": dict(sorted(pooled_events.items())),
                         "delayed_candidates": dict(sorted(pooled_candidates.items())),
                         "runs": runs}

    def git(*command):
        return subprocess.check_output(["git", *command], cwd=ROOT, text=True).strip()

    result = {
        "experiment_id": "E07", "batch_id": aggregate["batch_id"], "post_hoc": True,
        "description": "Stage 1 delayed-type candidates (main selection) by bin and truth "
                       "source. Added after the formal run; not in the plan.",
        "aggregate_sha256": sha256(args.aggregate),
        "provenance": {"git_commit": git("rev-parse", "HEAD"),
                       "git_dirty": bool(git("status", "--porcelain")),
                       "source_sha256": {
                           str(p.relative_to(ROOT)): sha256(p) for p in (
                               Path(__file__).resolve(),
                               ROOT / "simulation/pylogic/src/cowan_reines/ibd_response.py")}},
        "levels": levels,
    }
    with args.output.open("x") as output:
        output.write(json.dumps(result, indent=2, sort_keys=True) + "\n")
    for label, level in levels.items():
        print(label, level["delayed_events"], level["delayed_candidates"])


if __name__ == "__main__":
    main()
