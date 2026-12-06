"""Generate, reanalyze or validate common v1 coincidence bundles."""

import argparse
import copy
import csv
import os
import platform
import shlex
import shutil
import subprocess
import sys
import tempfile
from dataclasses import asdict, fields
from pathlib import Path

import numpy as np

from cowan_reines.bundle_io import (
    RULE_VERSION, SCHEMA_VERSION, Bundle, energy_cuts_from_json,
    histogram_scale, read_bundle, read_json, selection_settings, sha256,
    validate_bundle, write_bundle,
)
from cowan_reines.config import EnergyCuts, GenerationConfig, validate_window
from cowan_reines.decay_model import (
    generate_continuous, generate_independent, generate_truth_only,
)
from cowan_reines.models import validate_triad_id, validate_quantity
from cowan_reines.rng import StreamId, seed_material

ROOT = Path(__file__).resolve().parents[1]
MODE_KEYS = {
    "continuous": {"duration_s"},
    "independent": {"signal_count", "duration_us"},
    "truth_only": {"signal_count"},
}
CONFIG_KEYS = {
    "experiment_id", "rng_experiment_id", "observation_mode", "triad_id",
    "generation", "energy_cuts", "windows_us",
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def windows_settings(windows, cuts, previous=()):
    """Assign deterministic, path-safe IDs without reusing source selections."""
    require(isinstance(windows, list), "windows_us must be an array")
    windows = [validate_window(w) for w in windows]
    require(len(set(windows)) == len(windows), "Duplicate window")
    used = {s.selection_id for s in previous}
    settings = []
    for window in windows:
        suffix = repr(window).removesuffix(".0").replace(".", "p").replace("+", "")
        sid = "w" + suffix
        while sid in used:
            sid = "re-" + sid
        used.add(sid)
        settings.append({
            "selection_id": sid, "window_us": window,
            "rule_version": RULE_VERSION, "energy_cuts": asdict(cuts),
        })
    return settings


def checked_json(path):
    """Read configuration and bind it to the exact input bytes."""
    digest = sha256(path)
    value = read_json(path)
    require(sha256(path) == digest, f"Input changed while reading: {path}")
    return value, digest


def generated_bundle(args):
    """Validate generation settings, invoke the existing generator and record them."""
    spec, args.config_sha256 = checked_json(args.config)
    mode = spec.get("observation_mode")
    require(isinstance(mode, str) and mode in MODE_KEYS, "Invalid observation_mode")
    expected = CONFIG_KEYS | MODE_KEYS[mode]
    require(not spec.keys() - expected,
            f"Unknown or incompatible config keys: {sorted(spec.keys() - expected)}")
    mandatory = {
        "experiment_id", "rng_experiment_id", "observation_mode",
    } | MODE_KEYS[mode]
    require(mandatory <= spec.keys(),
            f"Missing config keys: {sorted(mandatory - spec.keys())}")
    experiment = spec["experiment_id"]
    require(isinstance(experiment, str) and experiment, "Invalid experiment_id")
    rng_id = spec["rng_experiment_id"]
    seed_material(args.seed, rng_id, StreamId.SIGNAL_DELAY)
    triad = validate_triad_id(spec.get("triad_id", "T0"))
    generation = spec.get("generation", {})
    require(isinstance(generation, dict), "generation must be an object")
    require(not generation.keys() - {f.name for f in fields(GenerationConfig)},
            "Unknown generation setting")
    cfg = GenerationConfig(**generation)
    cuts = energy_cuts_from_json(spec.get("energy_cuts", {}), require_all=False)
    settings = windows_settings(
        args.window_us if args.window_us is not None else spec.get("windows_us", []),
        cuts,
    )
    require(mode != "truth_only" or not settings,
            "Truth-only runs cannot have selections")
    generator_args = {"seed": args.seed, "experiment_id": rng_id, "triad_id": triad}
    exclusions = {
        "continuous": generate_continuous,
        "independent": generate_independent,
        "truth_only": generate_truth_only,
    }
    observed, truth = exclusions[mode](
        cfg, **generator_args, **{key: spec[key] for key in MODE_KEYS[mode]},
    )
    stream_ids = {
        "truth_only": (3,),
        "independent": (3, 4, 5, 12),
        "continuous": tuple(range(1, 13)),
    }[mode]
    metadata = {
        "schema_version": SCHEMA_VERSION, "run_id": args.run_id,
        "experiment_id": experiment, "run_kind": "simulation",
        "model": {
            "kind": "python_ideal", "version": "m0-02-v1",
            "energy_definition": "synthetic_observed",
        },
        "observation_mode": mode, "triad_ids": list(observed.triad_ids),
        "parameters": {
            "generation": {
                **asdict(cfg),
                "event_count_method": "poisson" if mode == "continuous" else "fixed",
                "fixed_signal_count": spec.get("signal_count"),
                **{key: spec[key] for key in MODE_KEYS[mode] if key != "signal_count"},
                "event_placement": {
                    "continuous": "uniform_conditional_on_count",
                    "independent": "independent_at_zero",
                    "truth_only": "none",
                }[mode],
                "delay_distribution": "exponential_strictly_positive",
                "prompt_energy_distribution": "independent_uniform_per_tank",
                "delayed_energy_distribution": "uniform_total_split_equally",
                "interval_end": "exclusive",
            },
            "response": {
                "aggregation": "none", "bin_width_us": None,
                "time_origin": "observation_start", "extra_response": "none",
                "in_interval_detection_efficiency": 1,
                "time_resolution": "exact_recorded_binary64",
            },
            "background": {
                "method": "independent_poisson_effective_candidates",
                "prompt_rate_hz": cfg.prompt_rate_hz,
                "delayed_rate_hz": cfg.delayed_rate_hz,
                "energy_distribution": "same_as_corresponding_signal_stage",
                "placement": "uniform_conditional_on_count",
                "overlay_level": "observed_hits",
            },
            "hit_id_assignment": {
                "method": (
                    "none" if mode == "truth_only"
                    else "run_wide_random_permutation"
                ),
                "stream": None if mode == "truth_only" else "HIT_ID_ASSIGNMENT",
            },
        },
        "random": {
            "seed": args.seed, "rng_experiment_id": rng_id,
            "streams": [
                {"name": sid.name, "algorithm": "PCG64/SeedSequence",
                 "seed_material": seed_material(args.seed, rng_id, sid)}
                for sid in StreamId if sid.value in stream_ids
            ],
            "draw_order_specification": "docs/m1_03_generation.md",
        },
        "selection_settings": settings,
        "histogram_scale_us": cfg.tau_us,
    }
    histogram_scale(metadata)
    return Bundle(metadata, observed, truth)


def analysis_bundle(args, source):
    """Derive settings without changing observation IDs, truth or model provenance."""
    metadata = source.metadata
    previous = selection_settings(metadata)
    original_cuts = previous[0].energy_cuts if previous else EnergyCuts()
    cuts = original_cuts
    if args.energy_cuts is not None:
        change, args.cuts_sha256 = checked_json(args.energy_cuts)
        cuts = energy_cuts_from_json({**asdict(original_cuts), **change})
    original_id = metadata["run_id"]
    run_id = args.run_id if args.run_id is not None else original_id
    if cuts == original_cuts:
        require(run_id == original_id,
                "Window-only analysis must keep the source run_id")
    else:
        require(run_id != original_id, "Changed energy cuts require a new run_id")
    validate_triad_id(run_id)
    windows = args.window_us if args.window_us is not None else []
    require(metadata["observation_mode"] == "truth_only" or windows,
            "Specify at least one analysis window")
    require(metadata["observation_mode"] != "truth_only" or not windows,
            "Truth-only runs cannot have selections")
    # Retain source identity and conditions. The complete original metadata,
    # including unknown extensions, is copied as a separate input artifact.
    derived = {key: copy.deepcopy(metadata[key]) for key in (
        "schema_version", "experiment_id", "run_kind", "model", "observation_mode",
        "triad_ids", "parameters", "random",
    )}
    derived["run_id"] = run_id
    derived["selection_settings"] = windows_settings(windows, cuts, previous)
    derived["histogram_scale_us"] = (
        validate_quantity(args.histogram_scale_us, "histogram_scale_us", positive=True)
        if args.histogram_scale_us is not None else histogram_scale(metadata)
    )
    histogram_scale(derived)
    return Bundle(derived, source.observed, source.truth)


def code_provenance(raw, sources):
    """Record exact sources and save a reproducible copy of dirty code."""
    def git(*parts):
        return subprocess.check_output(["git", *parts], cwd=ROOT, text=True).strip()

    dirty = bool(git("status", "--porcelain"))
    result = {
        "command": [shlex.join(sys.orig_argv)],
        "git_commit": git("rev-parse", "HEAD"), "git_dirty": dirty,
        "software": {"python": platform.python_version(), "numpy": np.__version__,
                     "platform": platform.platform()},
        "input_artifacts": [],
        "source_sha256": {p.relative_to(ROOT).as_posix(): sha256(p) for p in sources},
    }
    folder = raw / "source"
    folder.mkdir()
    if dirty:
        result["source_snapshot"] = "source/code"
        for path in sources:
            dest = folder / "code" / path.relative_to(ROOT)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, dest)
    return result


def provenance(raw, args, *, source=None):
    """Record executed code, configuration and precise input artifact bytes."""
    sources = [
        *sorted((ROOT / "simulation/pylogic/src/cowan_reines").glob("*.py")),
        Path(__file__).resolve(), ROOT / "pyproject.toml", ROOT / "uv.lock",
        ROOT / "simulation/pylogic/pyproject.toml", ROOT / "docs/data_format.md",
        ROOT / "docs/python_coincidence_model.md", ROOT / "docs/m1_03_generation.md",
    ]
    result = code_provenance(raw, sources)
    folder = raw / "source"
    if source is None:
        dest = folder / "config.json"
        shutil.copyfile(args.config, dest)
        result["input_artifacts"].append({
            "path": "source/config.json", "sha256": args.config_sha256,
        })
    else:
        source_raw = args.input
        path = folder / "input_metadata.json"
        shutil.copyfile(source_raw / "metadata.json", path)
        result["source_run_id"] = source.metadata["run_id"]
        resolved_source = source_raw.resolve()
        result["source_bundle_path"] = (
            resolved_source.relative_to(ROOT).as_posix()
            if resolved_source.is_relative_to(ROOT)
            else str(source_raw)
        )
        result["input_artifacts"].append({
            "path": "source/input_metadata.json",
            "sha256": args.source_hashes["metadata.json"],
        })
        for name, digest in args.source_hashes.items():
            if name != "metadata.json":
                result["input_artifacts"].append({
                    "path": name, "sha256": digest,
                })
        if args.energy_cuts is not None:
            dest = folder / "energy_cuts.json"
            shutil.copyfile(args.energy_cuts, dest)
            result["input_artifacts"].append({
                "path": "source/energy_cuts.json", "sha256": args.cuts_sha256,
            })
    return result


def output_paths(data_dir, run_id):
    """Resolve distinct output targets and refuse any existing run."""
    validate_triad_id(run_id)
    raw = data_dir / "raw" / run_id
    results = data_dir / "results" / run_id
    require(raw.resolve() != results.resolve(), "Raw and results targets must differ")
    for path in (raw, results):
        require(not os.path.lexists(path), f"Output already exists: {path}")
    return raw, results


def publish_stages(raw_stage, res_stage, raw, results):
    """Claim both output paths and publish the verified results last."""
    claimed = []
    try:
        for path in (raw, results):
            path.mkdir()
            claimed.append(path)
        raw_stage.rename(raw)
        res_stage.rename(results)
    except BaseException:
        for path in reversed(claimed):
            shutil.rmtree(path)
        raise


def publish(args, bundle, source=None):
    """Stage, validate and publish without overwriting an existing run.

    Each stage is on its destination filesystem. Directory creation claims
    both final paths before replacing our own empty reservations. Results
    are published last; a failed publication removes only our reservations.
    """
    raw, results = output_paths(args.data_dir, bundle.metadata["run_id"])
    raw.parent.mkdir(parents=True, exist_ok=True)
    results.parent.mkdir(parents=True, exist_ok=True)
    with (
        tempfile.TemporaryDirectory(prefix=".m2-02-", dir=raw.parent) as raw_tmp,
        tempfile.TemporaryDirectory(prefix=".m2-02-", dir=results.parent) as res_tmp,
    ):
        raw_stage, res_stage = Path(raw_tmp), Path(res_tmp)
        bundle.metadata["provenance"] = provenance(raw_stage, args, source=source)
        if source is not None:
            require(source_hashes(args.input) == args.source_hashes,
                    "Source changed before staging")
        write_bundle(raw_stage, res_stage, bundle,
                     source_raw=args.input if source is not None else None)
        verify = validate_bundle(raw_stage, res_stage)
        count = len(verify.summary["selections"])
        del verify
        publish_stages(raw_stage, res_stage, raw, results)
    print(f"Published {bundle.metadata['run_id']}: {count} selections")
    print(f"Raw: {raw}\nResults: {results}")


def parser():
    """Build the public subcommand interface."""
    root = argparse.ArgumentParser(description=__doc__)
    commands = root.add_subparsers(dest="command", required=True)
    generate = commands.add_parser("generate", help="Generate and select a new run")
    generate.add_argument("--config", type=Path, required=True)
    generate.add_argument("--seed", type=int, required=True)
    generate.add_argument("--run-id", required=True)
    generate.add_argument("--data-dir", type=Path, required=True)
    generate.add_argument("--window-us", type=float, nargs="+")
    analyze = commands.add_parser("analyze", help="Select saved observations")
    analyze.add_argument("--input", type=Path, required=True)
    analyze.add_argument("--data-dir", type=Path, required=True)
    analyze.add_argument("--window-us", type=float, nargs="+")
    analyze.add_argument("--energy-cuts", type=Path)
    analyze.add_argument("--run-id")
    analyze.add_argument("--histogram-scale-us", type=float)
    validate = commands.add_parser(
        "validate", help="Read and validate an entire bundle",
    )
    validate.add_argument("--input", type=Path, required=True)
    validate.add_argument("--results", type=Path)
    return root


def source_hashes(raw):
    """Bind observation/truth and original metadata to source bytes."""
    return {
        name: sha256(raw / name)
        for name in ("metadata.json", "observations.csv", "hits.csv",
                     "events.csv", "hit_truth.csv") if (raw / name).is_file()
    }


def main(argv=None):
    """Execute one command and report input/output errors with a nonzero status."""
    cli = parser()
    args = cli.parse_args(argv)
    try:
        if args.command == "generate":
            output_paths(args.data_dir, args.run_id)
            publish(args, generated_bundle(args))
        elif args.command == "analyze":
            args.source_hashes = source_hashes(args.input)
            source = read_bundle(args.input)
            require(source_hashes(args.input) == args.source_hashes,
                    "Source changed while reading")
            publish(args, analysis_bundle(args, source), source=source)
        else:
            bundle = validate_bundle(args.input, args.results)
            print(f"Validated {bundle.metadata['run_id']}: "
                  f"{len(bundle.summary['selections'])} selections")
    except (ValueError, TypeError, KeyError, OSError, OverflowError,
            RuntimeError, csv.Error, subprocess.CalledProcessError) as error:
        cli.exit(2, f"Error: {error}\n")


if __name__ == "__main__":
    main()
