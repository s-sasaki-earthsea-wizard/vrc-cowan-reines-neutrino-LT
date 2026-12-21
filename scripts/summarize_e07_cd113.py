"""Summarize the E07 Cd-113 substitution (docs/e07_cd113_substitution_plan.md).

Reads the two substituted cells, the pilots and the natural references from RAW_ROOT,
takes the two natural levels from the e07-v1 aggregate, and writes RESULTS/aggregate.json:
stage 1 counts per cell, the ratios A10, A5, B5, B10 and D, the material shares, the
pre-trial checks 2-8 and the judgments q4a-q5b. Stage 2 is not part of this study.

Cells are named (material, Cd-113): cd005 = (0.005, 0.005), m010c005 = (0.010, 0.005),
m005c010 = (0.005, 0.010), cd010 = (0.010, 0.010).
Usage: python scripts/summarize_e07_cd113.py E07_AGGREGATE RAW_ROOT RESULTS
"""

import argparse
import json
import math
import platform
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import summarize_e07_ibd as e07  # noqa: E402  (helpers shared with the e07-v1 summary)

from cowan_reines import ibd_response as ibd  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
ANALYSIS_VERSION = "1.1.0"
BATCH = "e07-cd113-v1"
PLAN = "docs/e07_cd113_substitution_plan.md"
# Plan check 8: the e07-v1 aggregate committed in 3597ab5.
E07_AGGREGATE_SHA256 = "d0752b83fb42b1d4eacd6fc52b314679924fa597f0ac1a8f1bda10eba82d3560"
RUNS = range(1, 11)
TOLERANCE_SIGMA = 3
# label, natural CdCl2 mass fraction of the material, Cd-113 scale, Geant4 seed prefix,
# e07-v1 level with the same material, e07-v1 level with the same Cd-113 number density.
CELLS = (("m010c005", 0.1691, 0.5, 1073, "cd010", "cd005"),
         ("m005c010", 0.09236, 2.0, 1074, "cd005", "cd010"))
NATURAL = {"cd005": (0.09236, 107101), "cd010": (0.1691, 107201)}
PILOTS = {"m010c005": ("pilot-a-s9073", "pilot-b-s9073"), "m005c010": ("pilot-m005c010-s9074",)}
PILOT_SEEDS = {"m010c005": 9073, "m005c010": 9074}
# Plan check 3: the e07-v1 pilot primaries, Python seed 799 with 1,000 events
# (data/raw/e07-v1/e07-v1-check-primaries-s799/primaries.csv).
PILOT_PRIMARIES = {"seed": 799, "count": 1000,
                   "sha256": "9bee2f19eced4865fdb1bae9ae0d64b8cade9230c1ed0be119fd7cacb2bdbeb8"}
MATERIAL_KEYS = ("electron_density_per_cm3", "total_atom_density_per_cm3", "radiation_length_mm",
                 "mean_excitation_energy_ev")
PROVENANCE_ONLY = ("execution.json", "build/transport-source.tar.gz")
# Pre-trial predictions of the plan, as [low, high].
PREDICTIONS = {
    "prompt_fraction": {"m010c005": [0.145, 0.155], "m005c010": [0.153, 0.163]},
    "cadmium_0.75_7us_fraction": {"m010c005": [0.490, 0.510], "m005c010": [0.565, 0.585]},
    "eps3_main": {"m010c005": [0.418, 0.434], "m005c010": [0.443, 0.459]},
    "pairs_0.75-7_fraction": {"m010c005": [0.0330, 0.0365], "m005c010": [0.0425, 0.0465]},
    "m1_us": {"m010c005": [2.94, 3.08], "m005c010": [2.62, 2.75]},
    "target_chlorine_share": {"m010c005": [0.033, 0.045], "m005c010": [0.010, 0.016]},
    "A10": [1.08, 1.21], "A5": [1.08, 1.19], "B5": [0.84, 0.93], "B10": [0.85, 0.94],
    "D": [0.95, 1.06],
}


def provenance() -> dict:
    """Record the commit and the hashes of the code and plans behind the numbers."""
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()

    sources = [
        *sorted((ROOT / "simulation/pylogic/src/cowan_reines").glob("*.py")),
        Path(__file__).resolve(), ROOT / "scripts/summarize_e07_ibd.py",
        ROOT / "scripts/run_e07_transport.py", ROOT / "simulation/geant4/cowan_reines_ibd.cc",
        ROOT / "simulation/geant4/src/DetectorConstruction.cc",
        ROOT / "simulation/geant4/include/DetectorConstruction.hh",
        ROOT / PLAN, ROOT / "pyproject.toml", ROOT / "uv.lock",
    ]
    return {
        "command": shlex.join(sys.orig_argv),
        "git_commit": git("rev-parse", "HEAD"),
        "git_dirty": bool(git("status", "--porcelain")),
        "software": {"python": platform.python_version(), "numpy": np.__version__,
                     "platform": platform.platform()},
        "source_sha256": {str(p.relative_to(ROOT)): e07.sha256(p) for p in sources},
    }


def load_json(path: Path) -> dict:
    return json.loads(path.read_text())


def relative(a: float, b: float) -> float:
    return abs(a / b - 1)


def natural_reference(raw_root: Path, record: dict, label: str, seed: int) -> dict:
    """Plan check 2: scale 1 reproduces e07-v1 and writes the natural material record."""
    directory = raw_root / f"{BATCH}-natural-{label}-s{seed}"
    manifest = e07.raw_manifest(directory)
    recorded = {k: v for k, v in record["raw_sha256"].items() if k not in PROVENANCE_ONLY}
    differing = sorted(k for k, v in recorded.items() if manifest.get(k) != v)
    extra = sorted(set(manifest) - set(record["raw_sha256"]))
    conditions = load_json(directory / "conditions.json")
    return {"run_id": directory.name, "files_compared": len(recorded), "files_differing": differing,
            "extra_files": extra, "cd113_scale_recorded": "cd113_scale" in conditions,
            "pass": not differing and extra == ["target_material.json"]
            and "cd113_scale" not in conditions}


def pilot_check(directory: Path, files: set, fraction: float, scale: float, seed: int) -> dict:
    """Plan check 3 for one pilot: every file is there and it ran on the planned inputs."""
    manifest = e07.raw_manifest(directory)
    missing, extra = sorted(files - set(manifest)), sorted(set(manifest) - files)
    record = {"run_id": directory.name, "missing_files": missing, "extra_files": extra}
    if missing or extra:
        return record | {"pass": False}
    _, meta = e07.read_times(directory / "inputs")
    run = ibd.read_native(directory)
    transport = e07.check_transport(directory, run, seed, fraction, meta)
    conditions = run.conditions
    record |= {"seed": conditions["seed"], "python_seed": meta["seed"], "events": run.count,
               "completed": conditions["completed"], "cd113_scale": conditions["cd113_scale"],
               "primaries_sha256": meta["sha256"]["primaries.csv"],
               "image_id": transport["image_id"]}
    return record | {"pass": meta["seed"] == PILOT_PRIMARIES["seed"]
                     and run.count == conditions["completed"] == PILOT_PRIMARIES["count"]
                     and meta["sha256"]["primaries.csv"] == PILOT_PRIMARIES["sha256"]
                     and conditions["cd113_scale"] == scale}


def cd113_atoms(material: dict) -> float:
    """Cd-113 atoms per cm3, from the per-isotope components of a target record."""
    matches = [c["atoms_per_cm3"] for c in material["components"]
               if c["z"] == 48 and c["n"] == 113]
    ibd.require(len(matches) == 1, "Expected one Cd-113 component")
    return matches[0]


def material_check(cell: dict, same_material: dict, same_cd113: dict) -> dict:
    """Plan check 4: the electromagnetic inputs match; Cd-113 matches the other level."""
    worst = {k: relative(cell[k], same_material[k]) for k in MATERIAL_KEYS}
    worst |= {f"atoms_z{z}": relative(cell["atoms_per_cm3_by_z"][z], same_material["atoms_per_cm3_by_z"][z])
              for z in same_material["atoms_per_cm3_by_z"]}
    ibd.require(set(cell["atoms_per_cm3_by_z"]) == set(same_material["atoms_per_cm3_by_z"]),
                "The substituted target has other elements")
    scale, natural = cell["cd113_scale"], same_material["cadmium_abundances"]
    expected = dict(natural)
    expected["113"] = scale * natural["113"]
    expected["112"] = natural["112"] - (scale - 1) * natural["113"]
    abundance_error = max(abs(cell["cadmium_abundances"][k] - v) for k, v in expected.items())
    cd113 = relative(cd113_atoms(cell), cd113_atoms(same_cd113))
    return {"max_relative_difference": max(worst.values()), "by_quantity": worst,
            "cd113_atoms_relative_difference": cd113, "abundance_error": abundance_error,
            "density_ratio": cell["density_g_cm3"] / same_material["density_g_cm3"],
            "pass": max(worst.values()) <= 1e-12 and cd113 <= 1e-4 and abundance_error <= 1e-12}


def cell_runs(raw_root: Path, e07_runs: dict, label: str, fraction: float, scale: float,
              prefix: int, material: bytes) -> list[dict]:
    records = []
    for i in RUNS:
        seed, python_seed = prefix * 100 + i, 700 + i
        native = raw_root / f"{BATCH}-{label}-s{seed}"
        print(f"Stage 1: {native.name}", flush=True)
        _, meta = e07.read_times(native / "inputs")
        run = ibd.read_native(native)
        transport = e07.check_transport(native, run, seed, fraction, meta)
        conditions = run.conditions
        ibd.require(conditions["cd113_scale"] == scale, "Transport used another Cd-113 scale")
        ibd.require((native / "target_material.json").read_bytes() == material,
                    "A run's target differs from its pilot")
        manifest = e07.raw_manifest(native)
        reference = e07_runs["cd005"][i - 1]
        ibd.require(reference["python_seed"] == python_seed, "e07-v1 runs out of order")
        ibd.require(manifest["inputs/primaries.csv"] == reference["raw_sha256"]["inputs/primaries.csv"],
                    "Primaries differ from e07-v1")
        stage1 = ibd.stage1(run, seed)
        records.append({
            "run_id": native.name, "seed": seed, "python_seed": python_seed,
            "transport": transport | {"cd113_scale": scale,
                                      "cd113_per_h": conditions["cd113_per_h"],
                                      "cdcl2_mass_fraction_effective":
                                          conditions["cdcl2_mass_fraction_effective"]},
            "native_checks": run.checks, "thermal_check": e07.thermal_check(stage1["truth"], fraction),
            "stage1": stage1, "raw_sha256": manifest,
        })
    return records


def binomial(k: int, n: int) -> dict:
    p = k / n
    return {"k": k, "n": n, "value": p, "sigma": math.sqrt(p * (1 - p) / n)}


def quantities(level: dict) -> dict:
    """The per-cell quantities of questions 4 and 5 (main selection)."""
    main, truth = level["main"], level["truth"]
    n = truth["events"]
    target = sum(v for k, v in truth["primary_neutron_capture_nuclei"].items() if k.startswith("Target:"))
    chlorine = sum(v for k, v in truth["primary_neutron_capture_nuclei"].items()
                   if k.startswith("Target:17:"))
    eps3 = level["r3_factors"]["eps3_capture_condition"]["main"]
    return {
        "prompt_fraction": binomial(main["prompt_events"], n),
        "cadmium_0.75_7us_fraction": binomial(truth["target_cadmium_0.75_7us"], n),
        "eps3_main": binomial(eps3["k"], eps3["n"]),
        "pairs_0.75-7_fraction": binomial(main["ranges"]["0.75-7"], n),
        "pairs_0-30_fraction": binomial(main["ranges"]["0-30"], n),
        "m1_us": {"value": main["m1_us"]["mean"], "sigma": main["m1_us"]["sigma"]},
        "target_chlorine_share": binomial(chlorine, target),
    }


def count_ratio(grid: dict, a: str, b: str, name: str) -> dict:
    x, y = grid[a]["main"]["ranges"][name], grid[b]["main"]["ranges"][name]
    value, variance = ibd.ratio(x, x, y, y)
    return {"numerator": a, "denominator": b, "value": value, "sigma": math.sqrt(variance)}


def factors(grid: dict, name: str) -> dict:
    """A10, A5, B5, B10 and D for one delay range, with independent Poisson errors."""
    result = {"A10": count_ratio(grid, "cd010", "m010c005", name),
              "A5": count_ratio(grid, "m005c010", "cd005", name),
              "B5": count_ratio(grid, "m010c005", "cd005", name),
              "B10": count_ratio(grid, "cd010", "m005c010", name)}
    counts = {cell: grid[cell]["main"]["ranges"][name] for cell in grid}
    d = counts["cd010"] * counts["cd005"] / (counts["m010c005"] * counts["m005c010"])
    result["D"] = {"value": d, "sigma": d * math.sqrt(sum(1 / c for c in counts.values()))}
    result["R1_check"] = {"A10_B5": result["A10"]["value"] * result["B5"]["value"],
                          "A5_B10": result["A5"]["value"] * result["B10"]["value"],
                          "R1": counts["cd010"] / counts["cd005"]}
    return result


def material_shares(cells: dict) -> dict:
    """Share of the e07-v1 change reproduced by changing only the material."""
    shares = {}
    for name in ("prompt_fraction", "cadmium_0.75_7us_fraction", "eps3_main", "m1_us"):
        q = {cell: cells[cell][name]["value"] for cell in cells}
        total = q["cd010"] - q["cd005"]
        shares[name] = {"cd113_0.005": (q["m010c005"] - q["cd005"]) / total,
                        "cd113_0.010": (q["cd010"] - q["m005c010"]) / total}
    return shares


def judge(fac: dict, cells: dict) -> dict:
    t = TOLERANCE_SIGMA

    def above(name, value, sigma, passed):
        return {name: {"value": value, "sigma": sigma, "z": value / sigma, "pass": passed}}

    def eps3_drop(high_material, low_material):
        a, b = cells[low_material]["eps3_main"], cells[high_material]["eps3_main"]
        return a["value"] - b["value"], math.hypot(a["sigma"], b["sigma"])

    result = {}
    for key, label in (("q4a", "A10"), ("q4b", "A5")):
        f = fac[label]
        result[key] = {"ratio": label, **f, "z": (f["value"] - 1) / f["sigma"],
                       "pass": f["value"] - 1 > t * f["sigma"]}
    for key, label in (("q4c", "B5"), ("q4d", "B10")):
        f = fac[label]
        result[key] = {"ratio": label, **f, "z": (f["value"] - 1) / f["sigma"],
                       "pass": 1 - f["value"] > t * f["sigma"]}
    d = fac["D"]
    result["q4e"] = {"ratio": "D", **d, "z": (d["value"] - 1) / d["sigma"],
                     "pass": abs(d["value"] - 1) <= t * d["sigma"]}
    for key, (high, low) in (("q5a", ("m010c005", "cd005")), ("q5b", ("cd010", "m005c010"))):
        drop, sigma = eps3_drop(high, low)
        result |= above(key, drop, sigma, drop > t * sigma)
        result[key] |= {"lower_material": low, "higher_material": high}
    return result


def within(value: float, bounds: list[float]) -> bool:
    return bounds[0] <= value <= bounds[1]


def compare_predictions(cells: dict, fac: dict) -> dict:
    out = {}
    for name, bounds in PREDICTIONS.items():
        if isinstance(bounds, dict):
            out[name] = {cell: {"value": cells[cell][name]["value"], "predicted": b,
                                "within": within(cells[cell][name]["value"], b)}
                         for cell, b in bounds.items()}
        else:
            out[name] = {"value": fac[name]["value"], "predicted": bounds,
                         "within": within(fac[name]["value"], bounds)}
    return out


def strip_histograms(record: dict) -> None:
    for selection in record["stage1"]["selections"].values():
        selection.pop("delta_t_histogram")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("e07_aggregate", type=Path)
    parser.add_argument("raw_root", type=Path)
    parser.add_argument("results", type=Path)
    args = parser.parse_args()
    if args.results.exists():
        parser.error("Output already exists; choose a new batch")
    args.results.parent.mkdir(parents=True, exist_ok=True)
    source = provenance()
    e07_digest = e07.sha256(args.e07_aggregate)
    ibd.require(e07_digest == E07_AGGREGATE_SHA256, "The e07-v1 aggregate changed")
    natural = load_json(args.e07_aggregate)
    raw_root = args.raw_root

    print("Checking the natural references, the pilots and the materials", flush=True)
    references = {label: natural_reference(raw_root, natural["runs"][label][0], label, seed)
                  for label, (_, seed) in NATURAL.items()}
    reference_material = {label: load_json(raw_root / f"{BATCH}-natural-{label}-s{seed}"
                                           / "target_material.json")
                          for label, (_, seed) in NATURAL.items()}
    # A pilot holds the files of a natural reference: the e07-v1 run and its target record.
    files = set(natural["runs"]["cd005"][0]["raw_sha256"]) | {"target_material.json"}
    pilots = {name: pilot_check(raw_root / f"{BATCH}-{name}", files, fraction, scale,
                                PILOT_SEEDS[label])
              for label, fraction, scale, *_ in CELLS for name in PILOTS[label]}
    ibd.require(all(p["pass"] for p in pilots.values()),
                "A pilot misses files or ran on other inputs")
    pilot_a, pilot_b = (e07.raw_manifest(raw_root / f"{BATCH}-{name}") for name in PILOTS["m010c005"])
    differing = sorted(k for k in files - {"execution.json"} if pilot_a[k] != pilot_b[k])
    materials, pilot_material = {}, {}
    for label, _, _, _, same_material, same_cd113 in CELLS:
        path = raw_root / f"{BATCH}-{PILOTS[label][0]}" / "target_material.json"
        pilot_material[label] = path.read_bytes()
        materials[label] = material_check(json.loads(pilot_material[label]),
                                          reference_material[same_material],
                                          reference_material[same_cd113])
    images = set()

    cells, records = {}, {}
    for label, fraction, scale, prefix, _, _ in CELLS:
        records[label] = cell_runs(raw_root, natural["runs"], label, fraction, scale, prefix,
                                   pilot_material[label])
        images |= {r["transport"]["image_id"] for r in records[label]}
        cells[label] = e07.stage1_level(records[label])
    images |= {p["image_id"] for p in pilots.values()}
    for label, (_, seed) in NATURAL.items():
        images.add(load_json(raw_root / f"{BATCH}-natural-{label}-s{seed}" / "execution.json")["image_id"])
    ibd.require(source == provenance(), "Source changed during the summary")

    grid = {"cd005": natural["stage1"]["cd005"], "m010c005": cells["m010c005"],
            "m005c010": cells["m005c010"], "cd010": natural["stage1"]["cd010"]}
    per_cell = {cell: quantities(level) for cell, level in grid.items()}
    fac = {name: factors(grid, name) for name in ("0.75-7", "0-30")}
    judgments = judge(fac["0.75-7"], per_cell)
    prerequisite = {
        "e07_v1_aggregate": {"path": str(args.e07_aggregate), "sha256": e07_digest,
                             "pass": e07_digest == E07_AGGREGATE_SHA256},
        "natural_references": references,
        "pilots": pilots,
        "pilot_repeat": {"files_compared": len(files) - 1, "excluded": ["execution.json"],
                         "files_differing": differing, "pass": not differing},
        "materials": materials,
        "thermal_cadmium": {r["run_id"]: r["thermal_check"] for rs in records.values() for r in rs},
        "single_image": {"image_ids": sorted(images), "pass": len(images) == 1},
    }
    passed = [references[k]["pass"] for k in references] + [
        *(p["pass"] for p in pilots.values()),
        prerequisite["pilot_repeat"]["pass"], prerequisite["single_image"]["pass"],
        prerequisite["e07_v1_aggregate"]["pass"],
        *(m["pass"] for m in materials.values()),
        *(t["pass"] for t in prerequisite["thermal_cadmium"].values())]
    ibd.require(all(passed), "A pre-trial check failed")
    for item in [r for rs in records.values() for r in rs]:
        strip_histograms(item)

    aggregate = {
        "analysis_version": ANALYSIS_VERSION, "experiment_id": "E07", "batch_id": BATCH,
        "plan": PLAN,
        "cells": {
            "cd005": {"material": 0.09236, "cd113_like": "cd005", "source": "e07-v1"},
            "m010c005": {"material": 0.1691, "cd113_like": "cd005", "cd113_scale": 0.5,
                         "geant4_seeds": [107300 + i for i in RUNS]},
            "m005c010": {"material": 0.09236, "cd113_like": "cd010", "cd113_scale": 2.0,
                         "geant4_seeds": [107400 + i for i in RUNS]},
            "cd010": {"material": 0.1691, "cd113_like": "cd010", "source": "e07-v1"},
        },
        "python_seeds": [700 + i for i in RUNS],
        "prerequisite_checks": prerequisite,
        "stage1": cells,
        "quantities": per_cell,
        "factors": fac,
        "material_shares": material_shares(per_cell),
        "predictions": compare_predictions(per_cell, fac["0.75-7"]),
        "judgments": judgments,
        "all_judgments_pass": all(j["pass"] for j in judgments.values()),
        "runs": records,
        "provenance": source,
    }
    # Write into a temporary directory next to the output, removed if anything fails.
    with tempfile.TemporaryDirectory(prefix=".e07-cd113-", dir=args.results.parent) as scratch:
        stage = Path(scratch) / BATCH
        stage.mkdir()
        e07.write_json(stage / "aggregate.json", aggregate)
        stage.rename(args.results)
    print(f"Saved {args.results / 'aggregate.json'}", flush=True)
    for name, item in judgments.items():
        print(f"{name}: {'pass' if item['pass'] else 'FAIL'} value {item['value']:.4f} "
              f"sigma {item['sigma']:.4f} z {item['z']:.2f}")


if __name__ == "__main__":
    main()
