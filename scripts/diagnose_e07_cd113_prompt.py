"""Compare stage 1 prompt candidates event by event across the E07 2x2 (post-hoc diagnostic).

This count was added after the formal e07-cd113-v1 run and is not in
docs/e07_cd113_substitution_plan.md. Both new cells had a higher prompt fraction than the
natural level with the same material, although the electromagnetic inputs are the same.

The four cells share their primaries, so event i of run k is the same inverse beta decay
in every cell. For each event (main selection, its own 64 us interval) this records
whether it has a prompt candidate, one in bin 0 (the bin of the positron) or one in a later
bin, and the truth sources of the prompt candidates. It also selects each event again
with the capture photon deposits removed and records whether bin 0 then has a prompt
candidate. Pairs of cells are compared with the paired count (events prompt in one cell
only), whose sigma is sqrt(b + c) / n.
The runs of every cell are ordered by Python seed, and the cells must share the primaries
file and the event count of each seed. The e07-v1 aggregate must be the one the
e07-cd113-v1 summary used, and the input files must match the SHA-256 values in the
aggregates.
Usage: python scripts/diagnose_e07_cd113_prompt.py E07_AGGREGATE CD113_AGGREGATE RAW_ROOT OUTPUT
"""

import argparse
import dataclasses
import hashlib
import json
import math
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
KINDS = ("any", "bin0", "later", "bin0_without_capture")
COMPARISONS = (("m010c005", "cd010"), ("m005c010", "cd005"), ("cd010", "cd005"),
               ("m010c005", "m005c010"), ("m010c005", "cd005"), ("cd010", "m005c010"))


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def prompt_flags(run: ibd.NativeRun, seed: int) -> tuple[list[tuple[bool, bool, bool]], Counter]:
    """Per event: any prompt candidate, one in bin 0, one later; and their truth sources."""
    binned = ibd._bin_events(run, None, ibd.STAGE1_DURATION_US)
    # Same hit IDs as the summarizer; the classification does not depend on them.
    ids = make_rng(seed, ibd.EXPERIMENT_ID, StreamId.HIT_ID_ASSIGNMENT).permutation(len(binned))
    hits_by_event: list[list[Hit]] = [[] for _ in range(run.count)]
    origin: dict[int, frozenset] = {}
    for raw_id, ((event, k, tank), energy, contributions) in zip(ids, binned, strict=True):
        hit_id = int(raw_id)
        hits_by_event[event].append(Hit(hit_id, k * ibd.BIN_US, tank, energy))
        origin[hit_id] = frozenset(source for _, source in contributions)
    flags, labels = [], Counter()
    for hits in hits_by_event:
        hits.sort(key=lambda hit: hit.hit_id)
        candidates, _ = ibd.select(hits, ibd.STAGE1_DURATION_US, ibd.MAIN)
        prompts = [c for c in candidates if c.classification == "prompt"]
        for candidate in prompts:
            sources = frozenset().union(*(origin[h] for h in candidate.candidate_id))
            when = "bin0" if candidate.time_us == 0 else "later"
            labels[f"{when}:" + "+".join(s for s in ibd.SOURCES if s in sources)] += 1
        flags.append((bool(prompts), any(c.time_us == 0 for c in prompts),
                      any(c.time_us > 0 for c in prompts)))
    return flags, labels


def event_flags(native: Path, seed: int) -> tuple[list[tuple[bool, ...]], Counter]:
    """The flags of KINDS per event, and the truth sources of the prompt candidates."""
    run = ibd.read_native(native)
    flags, labels = prompt_flags(run, seed)
    # The same events without the capture photon deposits. The hit IDs change with the
    # number of hits, which does not matter for the classification.
    without = dataclasses.replace(run, deposits=tuple(
        tuple(d for d in deposits if d.source != "capture") for deposits in run.deposits))
    bare, _ = prompt_flags(without, seed)
    return [(*f, b[1]) for f, b in zip(flags, bare, strict=True)], labels


def aligned(sources: dict, seeds: list[int]) -> dict:
    """Order the runs of each cell by Python seed; the cells must share their primaries."""
    ordered = {cell: (batch, sorted(records, key=lambda r: r["python_seed"]))
               for cell, (batch, records) in sources.items()}
    _, base = ordered["cd005"]
    for cell, (_, records) in ordered.items():
        ibd.require([r["python_seed"] for r in records] == seeds,
                    f"{cell}: the runs have other Python seeds")
        for record, reference in zip(records, base, strict=True):
            ibd.require(record["raw_sha256"]["inputs/primaries.csv"]
                        == reference["raw_sha256"]["inputs/primaries.csv"],
                        f"{record['run_id']}: primaries differ from cd005")
            ibd.require(record["stage1"]["truth"]["events"]
                        == reference["stage1"]["truth"]["events"],
                        f"{record['run_id']}: event count differs from cd005")
    return ordered


def paired(a: list, b: list) -> dict:
    n = len(a)
    result = {}
    for j, kind in enumerate(KINDS):
        only_a = sum(x[j] and not y[j] for x, y in zip(a, b, strict=True))
        only_b = sum(y[j] and not x[j] for x, y in zip(a, b, strict=True))
        pa, pb = sum(x[j] for x in a) / n, sum(y[j] for y in b) / n
        sigma = math.sqrt(only_a + only_b) / n
        result[kind] = {"only_first": only_a, "only_second": only_b,
                        "difference": (only_a - only_b) / n, "paired_sigma": sigma,
                        "z_paired": (only_a - only_b) / n / sigma,
                        "independent_sigma": math.sqrt(pa * (1 - pa) / n + pb * (1 - pb) / n)}
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("e07_aggregate", type=Path)
    parser.add_argument("cd113_aggregate", type=Path)
    parser.add_argument("raw_root", type=Path, help="data/raw, holding e07-v1 and e07-cd113-v1")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Output already exists")
    natural = json.loads(args.e07_aggregate.read_text())
    cd113 = json.loads(args.cd113_aggregate.read_text())
    ibd.require(natural["batch_id"] == "e07-v1" and cd113["batch_id"] == "e07-cd113-v1",
                "Expected the e07-v1 and e07-cd113-v1 aggregates")
    reference = cd113["prerequisite_checks"]["e07_v1_aggregate"]
    ibd.require(reference["pass"] and reference["sha256"] == sha256(args.e07_aggregate),
                "The e07-v1 aggregate differs from the one e07-cd113-v1 used")
    sources = aligned({"cd005": ("e07-v1", natural["runs"]["cd005"]),
                       "cd010": ("e07-v1", natural["runs"]["cd010"]),
                       "m010c005": ("e07-cd113-v1", cd113["runs"]["m010c005"]),
                       "m005c010": ("e07-cd113-v1", cd113["runs"]["m005c010"])},
                      cd113["python_seeds"])
    flags, cells = {}, {}
    for cell, (batch, records) in sources.items():
        rows, labels = [], Counter()
        for record in records:
            native = args.raw_root / batch / record["run_id"]
            for name in NATIVE_FILES:
                ibd.require(sha256(native / name) == record["raw_sha256"][name],
                            f"{record['run_id']}/{name} differs from the aggregate")
            print(f"Prompt flags: {record['run_id']}", flush=True)
            run_flags, run_labels = event_flags(native, record["seed"])
            ibd.require(len(run_flags) == record["stage1"]["truth"]["events"],
                        f"{record['run_id']}: event count differs from the aggregate")
            ibd.require(sum(f[0] for f in run_flags)
                        == record["stage1"]["selections"]["main"]["prompt_events"],
                        f"{record['run_id']}: prompt events differ from the aggregate")
            rows += run_flags
            labels.update(run_labels)
        n = len(rows)
        flags[cell] = rows
        fractions = {kind: sum(r[j] for r in rows) / n for j, kind in enumerate(KINDS)}
        bin0, bare = KINDS.index("bin0"), KINDS.index("bin0_without_capture")
        cells[cell] = {"events": n, "fractions": fractions,
                       "prompt_candidates_by_origin": dict(sorted(labels.items())),
                       # Events whose bin 0 prompt candidate needs the capture photon
                       # deposits, and events it loses to them (over the 0.50 MeV cut).
                       "bin0_capture_photons": {
                           "gained": sum(r[bin0] and not r[bare] for r in rows),
                           "lost": sum(r[bare] and not r[bin0] for r in rows)}}

    def git(*command):
        return subprocess.check_output(["git", *command], cwd=ROOT, text=True).strip()

    result = {
        "experiment_id": "E07", "batch_id": cd113["batch_id"], "post_hoc": True,
        "description": "Stage 1 prompt candidates (main selection), compared event by event "
                       "across the four cells that share their primaries. Added after the "
                       "formal run; not in the plan. bin0_without_capture selects bin 0 "
                       "again without the capture photon deposits (added in the review of "
                       "PR #33).",
        "aggregate_sha256": {"e07-v1": sha256(args.e07_aggregate),
                             "e07-cd113-v1": sha256(args.cd113_aggregate)},
        "provenance": {"git_commit": git("rev-parse", "HEAD"),
                       "git_dirty": bool(git("status", "--porcelain")),
                       "source_sha256": {
                           str(p.relative_to(ROOT)): sha256(p) for p in (
                               Path(__file__).resolve(),
                               ROOT / "simulation/pylogic/src/cowan_reines/ibd_response.py")}},
        "cells": cells,
        "paired": {f"{a}-{b}": paired(flags[a], flags[b]) for a, b in COMPARISONS},
    }
    with args.output.open("x") as output:
        output.write(json.dumps(result, indent=2, sort_keys=True) + "\n")
    for name, entry in result["paired"].items():
        print(name, {k: f"{v['difference'] * 100:+.3f} ± {v['paired_sigma'] * 100:.3f} points"
                     for k, v in entry.items()})


if __name__ == "__main__":
    main()
