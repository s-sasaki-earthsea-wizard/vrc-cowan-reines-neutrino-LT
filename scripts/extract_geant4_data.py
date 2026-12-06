"""Convert, verify and aggregate the E05 positron transport study."""

import argparse
import json
import shutil
import tempfile
from collections import Counter
from pathlib import Path

import numpy as np
import scipy

from cowan_reines.bundle_io import (
    Bundle, SCHEMA_VERSION, read_candidates, read_json, sha256, validate_bundle, write_bundle,
    write_json,
)
from cowan_reines.config import EnergyCuts
from cowan_reines.geant4_response import (
    BIN_US, DURATION_US, check_transport, integrate, manifest, require, response_summary, wilson,
)
from cowan_reines.models import validate_triad_id
from run_coincidence_sim import ROOT, code_provenance, output_paths, publish_stages, windows_settings

SEEDS = (10501, 10502, 10503)
NATIVE_FILES = (
    "run.json", "execution.json", "geant4_events.csv", "geant4_deposits.csv", "diagnostics.csv",
    "annihilation_photons.csv", "flight_checks.csv", "transport.log", "build/datasets.txt",
    "build/installed.txt", "build/toolchain.txt", "build/b1.log", "build/CMakeCache.txt",
    "build/transport-source.tar.gz", "build/G4DatasetDefinitions.cmake",
)


def parameters(run):
    """Return the fixed E05-v1 generation and response conditions."""
    moving = run["mode"] == "moving"
    return {
        "generation": {
            "particle": "e+", "kinetic_mev": 2.0 if moving else 0.0,
            "position": "uniform_target" if moving else "center", "direction": "isotropic",
            "event_count_method": "fixed", "transport_events": run["requested"],
            "event_time_us": 0.0, "duration_us": DURATION_US,
            "physics_list": "G4EmStandardPhysics", "at_rest_model": "simple_two_gamma",
            "three_gamma_in_flight": False, "production_cut_mm": 0.1, "threads": 1,
            "geometry": {"axis": "x", "face_mm": [1000, 1000], "target_thickness_mm": 76,
                         "tank_thickness_mm": 580, "world_side_mm": 2000,
                         "world": "G4_AIR", "tank": "G4_XYLENE",
                         "target_cdcl2_mass_fraction": 0.005, "target_density_g_cm3": 1.0},
        },
        "response": {"aggregation": "fixed_time_bin", "bin_width_us": BIN_US,
                     "time_origin": "event_vertex", "step_time": "post_step_global",
                     "sum_method": "deposit_id_order_math_fsum", "optical_response": False},
        "background": {"prompt_rate_hz": 0.0, "delayed_rate_hz": 0.0, "process": "none"},
        "hit_id_assignment": {"rule": "permute all interval/bin/side slots before scoring",
                              "stream": "hit_ids"},
    }


def metadata(raw, run_id, native, run):
    """Describe the exact Docker transport and the host conversion sources."""
    scripts = [ROOT / "scripts" / name for name in (
        "extract_geant4_data.py", "run_e05_transport.py", "run_coincidence_sim.py",
        "make_figures.py",
    )]
    sources = [*scripts, *sorted((ROOT / "simulation/pylogic/src/cowan_reines").glob("*.py")),
               ROOT / "uv.lock", ROOT / "docs/e05_positron_response_plan.md"]
    provenance = code_provenance(raw, sources)
    execution = read_json(native / "execution.json")
    provenance["command"][:0] = [execution["command"], execution["native_command"]]
    provenance["software"].update({
        "scipy": scipy.__version__, "geant4": "11.4.3", "image": execution["image_id"],
        "datasets": (native / "build/datasets.txt").read_text().splitlines(),
        "toolchain": (native / "build/toolchain.txt").read_text().splitlines(),
    })
    provenance["input_artifacts"] = [
        {"path": f"source/native/{name}", "sha256": sha256(native / name)} for name in NATIVE_FILES
    ]
    return {
        "schema_version": SCHEMA_VERSION, "experiment_id": "E05", "run_kind": "simulation",
        "run_id": run_id, "model": {"kind": "geant4_response", "version": "e05-v1",
                                     "energy_definition": "deposited_proxy"},
        "observation_mode": "independent", "triad_ids": ["T0"],
        "parameters": parameters(run),
        "random": {"seed": run["seed"], "streams": [{"name": "transport",
                   "algorithm": run["rng"], "seed_material": [run["seed"]]},
                   {"name": "hit_ids", "algorithm": "NumPy PCG64 permutation",
                    "seed_material": [run["seed"], 5, 1]}]},
        "selection_settings": windows_settings([0.0], EnergyCuts()), "provenance": provenance,
    }


def convert(input_path, data_dir, run_id):
    """Verify native physics, stage both v1 directories and publish atomically."""
    raw, results = output_paths(data_dir, run_id)
    raw.parent.mkdir(parents=True, exist_ok=True)
    results.parent.mkdir(parents=True, exist_ok=True)
    with (tempfile.TemporaryDirectory(dir=raw.parent, prefix=".e05-") as a,
          tempfile.TemporaryDirectory(dir=results.parent, prefix=".e05-") as b):
        stage, report = Path(a), Path(b)
        # Read only the captured bytes, including zero-deposit events.
        native = stage / "native"
        for name in NATIVE_FILES:
            dest = native / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(input_path / name, dest)
        run = manifest(native)
        observed, truth, totals = integrate(native, run)
        physics = check_transport(native, run, totals)
        meta = metadata(stage, run_id, native, run)
        native.rename(stage / "source/native")
        write_bundle(stage, report, Bundle(meta, observed, truth))
        validated = validate_bundle(stage, report)
        summary = response_summary(validated.observed, totals, read_candidates(stage))
        summary.update(run_id=run_id, seed=run["seed"], physics=physics)
        write_json(report / "response.json", summary)
        publish_stages(stage, report, raw, results)
    print(f"Verified {run_id}: {summary['prompt']}")


def verify(raw, results):
    """Reproduce the observation bundle and E05 statistics from the archived steps."""
    bundle = validate_bundle(raw, results)
    native = raw / "source/native"
    run = manifest(native)
    meta = bundle.metadata
    require(meta["experiment_id"] == "E05" and meta["model"]["version"] == run["model"]
            and meta["random"]["seed"] == run["seed"] and meta["parameters"] == parameters(run)
            and meta["selection_settings"] == windows_settings([0.0], EnergyCuts())
            and meta["provenance"]["software"]["image"] == read_json(native / "execution.json")["image_id"],
            "E05 metadata disagrees with the native transport")
    observed, truth, totals = integrate(native, run)
    require((observed, truth) == (bundle.observed, bundle.truth), "Native conversion mismatch")
    summary = response_summary(observed, totals, read_candidates(raw))
    summary.update(run_id=bundle.metadata["run_id"], seed=run["seed"],
                   physics=check_transport(native, run, totals))
    require(summary == read_json(results / "response.json"), "E05 result mismatch")
    return run, summary, bundle.metadata


def aggregate(data_dir, batch):
    """Combine exactly the three preregistered moving-source runs."""
    validate_triad_id(batch)
    destination = data_dir / "results" / batch
    if destination.exists():
        raise FileExistsError(destination)
    trials = []
    bins = Counter()
    flow, classes = Counter(), Counter()
    axes = {side: np.zeros(61, dtype=int) for side in ("left_only", "right_only")}
    image = None
    for seed in SEEDS:
        run_id = f"{batch}-s{seed}"
        raw = data_dir / "raw" / run_id
        result = data_dir / "results" / run_id
        run, response, meta = verify(raw, result)
        require((run["mode"], run["seed"], run["requested"]) == ("moving", seed, 10000),
                "Unexpected formal transport configuration")
        actual = meta["provenance"]["software"]["image"]
        require(image is None or image == actual, "Formal transport images differ")
        image = actual
        trials.append({"run_id": run_id, "seed": seed, "prompt": response["prompt"],
                       "response_sha256": sha256(result / "response.json")})
        flow.update(response["flow"])
        classes.update(response["tank_classes"])
        for i, j, count in response["both_bins"]:
            bins[i, j] += count
        for side, values in axes.items():
            values += response["axis_histograms"][side]
    output = {
        "batch_id": batch, "experiment_id": "E05", "model": "e05-v1", "image": image,
        "runs": trials, "flow": dict(flow), "tank_classes": dict(classes),
        "prompt": wilson(flow["prompt"], flow["generated"]), "bin_width_us": BIN_US,
        "geometry": meta["parameters"]["generation"]["geometry"],
        "energy_edges_mev": response["energy_edges_mev"],
        "axis_histograms": {k: v.tolist() for k, v in axes.items()},
        "both_bins": [[i, j, count] for (i, j), count in sorted(bins.items())],
    }
    with tempfile.TemporaryDirectory(dir=destination.parent, prefix=".e05-") as tmp:
        path = Path(tmp)
        write_json(path / "aggregate.json", output)
        destination.mkdir()
        path.replace(destination)
    print(json.dumps(output["prompt"]))


def main():
    """Dispatch the three offline native-data operations."""
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    c = commands.add_parser("convert")
    c.add_argument("input", type=Path)
    c.add_argument("--run-id", required=True)
    c.add_argument("--data-dir", type=Path, required=True)
    v = commands.add_parser("verify")
    v.add_argument("raw", type=Path)
    v.add_argument("results", type=Path)
    a = commands.add_parser("aggregate")
    a.add_argument("--data-dir", type=Path, required=True)
    a.add_argument("--batch-id", default="e05-v1")
    args = parser.parse_args()
    if args.command == "convert":
        convert(args.input, args.data_dir, args.run_id)
    elif args.command == "verify":
        verify(args.raw, args.results)
        print("Verified E05 transport and response")
    else:
        aggregate(args.data_dir, args.batch_id)


if __name__ == "__main__":
    main()
