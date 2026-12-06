"""Read, write and validate common v1 observation and analysis bundles."""

import csv
import hashlib
import json
import math
import os
import re
import shutil
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, fields, replace
from pathlib import Path

from .coincidence import build_candidates, pair_candidates
from .config import EnergyCuts, GenerationConfig, validate_window
from .evaluation import (
    IntervalSelection, evaluate_selection, generated_delay_histogram,
)
from .models import (
    Candidate, EventTruth, Hit, HitTruth, Observation, ObservationDataset,
    Pair, TruthDataset, validate_id, validate_quantity, validate_triad_id,
    validate_triad_ids, validate_truth,
)
from .rng import StreamId, seed_material

SCHEMA_VERSION = "1.0.0"
RULE_VERSION = "m0-02-v1"
OBS_COLUMNS = ("observation_id", "duration_us")
HIT_COLUMNS = (
    "observation_id", "hit_id", "time_us", "detector_id", "energy_mev",
)
EVENT_COLUMNS = tuple(f.name for f in fields(EventTruth))
TRUTH_COLUMNS = tuple(f.name for f in fields(HitTruth))
CANDIDATE_COLUMNS = (
    "observation_id", "left_hit_id", "right_hit_id", "triad_id", "time_us",
    "energy_left_mev", "energy_right_mev", "energy_sum_mev", "classification",
)
PAIR_COLUMNS = (
    "observation_id", "prompt_left_hit_id", "prompt_right_hit_id",
    "delayed_left_hit_id", "delayed_right_hit_id", "delta_t_us",
)
HIST_COLUMNS = (
    "selection_id", "distribution", "bin_left_us", "bin_right_us",
    "count", "total_count",
)
COUNT_KEYS = (
    "observation_count", "generated_signal_events",
    "generated_background_prompt_candidates",
    "generated_background_delayed_candidates", "generated_calibration_events",
    "observed_hits",
)
EXTRA_COUNTS = {
    "generated_signal_events", "eligible_true_pairs", "eligible_false_pairs",
}
_INPUT_COLUMNS = {
    "observations.csv": OBS_COLUMNS, "hits.csv": HIT_COLUMNS,
    "events.csv": EVENT_COLUMNS, "hit_truth.csv": TRUTH_COLUMNS,
}
_INTEGER = re.compile(r"0|[1-9][0-9]*")
_REAL = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_COMMIT = re.compile(r"[0-9a-f]{40}")


@dataclass(frozen=True, slots=True)
class SelectionSetting:
    """One v1 window and its shared observation-only rules."""

    selection_id: str
    window_us: float
    energy_cuts: EnergyCuts


@dataclass(frozen=True, slots=True)
class Bundle:
    """A read-back observation/truth dataset and its unmodified metadata."""

    metadata: dict
    observed: ObservationDataset
    truth: TruthDataset
    summary: dict | None = None


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _object(value, name, required=()):
    _require(isinstance(value, dict), f"{name} must be an object")
    missing = set(required) - value.keys()
    _require(not missing, f"Missing {name} keys: {sorted(missing)}")
    return value


def _array(value, name):
    _require(isinstance(value, list), f"{name} must be an array")
    return value


def _string(value, name):
    _require(isinstance(value, str) and bool(value),
             f"{name} must be a nonempty string")
    return value


def _unique_object(items):
    result = {}
    for k, v in items:
        _require(k not in result, f"Duplicate JSON key: {k}")
        result[k] = v
    return result


def _finite_float(value):
    number = float(value)
    _require(math.isfinite(number), f"Nonfinite JSON number: {value}")
    return number


def read_json(path: Path) -> dict:
    """Read strict standard JSON, refusing duplicate or nonfinite values."""
    value = json.loads(
        path.read_text(encoding="utf-8"), object_pairs_hook=_unique_object,
        parse_float=_finite_float, parse_constant=_finite_float,
    )
    return _object(value, str(path))


def write_json(path: Path, value: dict) -> None:
    """Write standard UTF-8 JSON with binary64 round-trip precision."""
    path.write_text(
        json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2) + "\n",
        encoding="utf-8",
    )


def sha256(path: Path) -> str:
    """Return the SHA-256 digest of a file without loading it into memory."""
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read_rows(path: Path, columns):
    """Read exactly the named v1 columns, independent of column order."""
    with path.open(encoding="utf-8", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        header = next(reader, [])
        _require(
            len(header) == len(columns) and set(header) == set(columns),
            f"Invalid CSV header: {path}",
        )
        for row in reader:
            _require(len(row) == len(header),
                     f"Invalid row length: {path}:{reader.line_num}")
            yield dict(zip(header, row, strict=True))


def write_rows(path: Path, columns, rows) -> None:
    """Write v1 records, including a header for an empty table."""
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(columns)
        writer.writerows(rows)


def _int(row, key, *, nullable=False):
    text = row[key]
    if nullable and text == "":
        return None
    _require(_INTEGER.fullmatch(text), f"Invalid integer {key}: {text!r}")
    return validate_id(int(text), key)


def _float(row, key, *, nullable=False):
    text = row[key]
    if nullable and text == "":
        return None
    _require(_REAL.fullmatch(text), f"Invalid real {key}: {text!r}")
    return validate_quantity(float(text), key)


def read_transport_events(path):
    """Yield the identifiers of completed positron calibration events."""
    for row in read_rows(path, ("source_event_id", "capture_status", "capture_time_rel_us")):
        _require(row["capture_status"] == "not_applicable" and row["capture_time_rel_us"] == "",
                 "Unexpected E05 capture record")
        yield _int(row, "source_event_id")


def read_transport_deposits(path):
    """Yield normalized v1 step deposits with their evaluation-only stage."""
    columns = ("deposit_id", "source_event_id", "detector_id", "time_rel_us", "edep_mev", "stage")
    for row in read_rows(path, columns):
        yield (_int(row, "deposit_id"), _int(row, "source_event_id"), row["detector_id"],
               _float(row, "time_rel_us"), _float(row, "edep_mev"), row["stage"])


def energy_cuts_from_json(data, *, require_all=True):
    """Parse selection cuts and reject unsupported rule options."""
    names = {f.name for f in fields(EnergyCuts)}
    data = _object(data, "energy_cuts", names if require_all else ())
    _require(not data.keys() - names, "Unknown energy cut")
    _require(data.get("delayed_each_positive", True) is True,
             "delayed_each_positive must be true")
    return EnergyCuts(**{
        k: v for k, v in data.items() if k != "delayed_each_positive"
    })


def selection_settings(metadata: dict) -> tuple[SelectionSetting, ...]:
    """Validate shared selection rules and return typed window settings."""
    settings = []
    seen = set()
    for item in _array(metadata["selection_settings"], "selection_settings"):
        _object(item, "selection", (
            "selection_id", "window_us", "rule_version", "energy_cuts",
        ))
        selection_id = validate_triad_id(item["selection_id"])
        _require(selection_id not in seen, "Duplicate selection_id")
        seen.add(selection_id)
        _require(item["rule_version"] == RULE_VERSION,
                 "Unsupported selection rule")
        cuts = energy_cuts_from_json(item["energy_cuts"])
        _require(not settings or cuts == settings[0].energy_cuts,
                 "Selections must share energy cuts")
        settings.append(SelectionSetting(
            selection_id, validate_window(item["window_us"]), cuts,
        ))
    _require(metadata["observation_mode"] != "truth_only" or not settings,
             "Truth-only runs cannot have selections")
    return tuple(settings)


def histogram_scale(metadata: dict) -> float | None:
    """Resolve the explicit histogram scale or the generated model tau."""
    scale = metadata.get("histogram_scale_us")
    if scale is None:
        scale = metadata["parameters"]["generation"].get("tau_us")
    if scale is None:
        return None
    scale = validate_quantity(scale, "histogram_scale_us", positive=True)
    # Evaluation uses these exact binary64 boundaries.
    edges = [scale * factor for factor in (0, .25, .5, 1, 2, 4, 8)]
    _require(all(math.isfinite(v) for v in edges)
             and all(a < b for a, b in zip(edges, edges[1:])),
             "Invalid histogram scale")
    return scale


def _digest(value):
    _require(isinstance(value, str) and _SHA256.fullmatch(value),
             "Invalid SHA-256 digest")


def _artifact(raw, name):
    """Resolve a bundle-local relative artifact path."""
    _string(name, "artifact path")
    path = Path(name)
    _require(not path.is_absolute() and ".." not in path.parts
             and path.parts and path.as_posix() == name,
             f"Invalid relative artifact path: {name}")
    target = raw / path
    _require(target.resolve().is_relative_to(raw.resolve()),
             f"Artifact outside bundle: {name}")
    return target


def _verify_artifact(raw, name, digest):
    _digest(digest)
    _require(sha256(_artifact(raw, name)) == digest,
             f"SHA-256 mismatch: {name}")


def _verify_provenance(raw, metadata):
    provenance = _object(metadata["provenance"], "provenance", (
        "command", "git_commit", "git_dirty", "software", "input_artifacts",
    ))
    commands = _array(provenance["command"], "command")
    for command in commands:
        _string(command, "command")
    commit = provenance["git_commit"]
    dirty = provenance["git_dirty"]
    fixture = metadata["run_kind"] == "fixture"
    _require((fixture and commit is None) or (
        isinstance(commit, str) and _COMMIT.fullmatch(commit)
    ), "Invalid git_commit")
    _require(type(dirty) is bool or (fixture and dirty is None),
             "Invalid git_dirty")
    software = _object(provenance["software"], "software")
    _require(fixture or (commands and software),
             "Simulation provenance must record commands and software")
    for item in _array(provenance["input_artifacts"], "input_artifacts"):
        _object(item, "input artifact", ("path", "sha256"))
        _verify_artifact(raw, item["path"], item["sha256"])
    _require("source_snapshot" not in provenance or "source_sha256" in provenance,
             "Source snapshot requires source_sha256")
    if "source_sha256" in provenance:
        sources = _object(provenance["source_sha256"], "source_sha256")
        snapshot = None
        if "source_snapshot" in provenance:
            snapshot = _string(provenance["source_snapshot"], "source_snapshot")
            _artifact(raw, snapshot)
            _require(bool(sources), "Source snapshot requires nonempty source_sha256")
        for name, digest in sources.items():
            _string(name, "source path")
            _digest(digest)
            if snapshot is not None:
                _verify_artifact(raw, f"{snapshot}/{name}", digest)


def _validate_ideal_streams(random, mode):
    """Check the known M0-02 PCG64 stream assignments, including legacy runs."""
    values = {
        "continuous": tuple(range(1, 13)),
        "independent": (3, 4, 5, 12),
        "truth_only": (3,),
    }[mode]
    expected = {sid.name: sid for sid in StreamId if sid.value in values}
    streams = random["streams"]
    _require({item["name"] for item in streams} == expected.keys(),
             "Ideal model stream set mismatch")
    rng_id = random.get("rng_experiment_id")
    if rng_id is None:
        material = streams[0]["seed_material"]
        _require(isinstance(material, list) and len(material) == 3,
                 "Invalid ideal seed material")
        rng_id = material[1]
    for item in streams:
        _require(item["algorithm"] == "PCG64/SeedSequence",
                 "Unsupported ideal random algorithm")
        material = item["seed_material"]
        _require(isinstance(material, list) and len(material) == 3
                 and all(type(word) is int for word in material),
                 "Invalid ideal seed material")
        reference = seed_material(random["seed"], rng_id, expected[item["name"]])
        _require(material == reference, "Ideal seed material mismatch")


def _validate_metadata(raw, metadata):
    _object(metadata, "metadata", (
        "schema_version", "run_id", "experiment_id", "run_kind", "model",
        "observation_mode", "total_observation_time_s", "triad_ids", "counts",
        "parameters", "random", "provenance", "truth_status",
        "selection_settings",
    ))
    _require(metadata["schema_version"] == SCHEMA_VERSION,
             "Unsupported schema_version")
    validate_triad_id(metadata["run_id"])
    _string(metadata["experiment_id"], "experiment_id")
    _require(metadata["run_kind"] in ("simulation", "fixture"),
             "Invalid run_kind")
    _require(metadata["truth_status"] in ("complete", "incomplete"),
             "Invalid truth_status")
    _require(metadata["observation_mode"] in (
        "continuous", "independent", "truth_only",
    ), "Invalid observation_mode")
    if metadata["observation_mode"] == "truth_only":
        _require(metadata["total_observation_time_s"] is None,
                 "Truth-only time must be null")
    else:
        validate_quantity(metadata["total_observation_time_s"],
                          "total_observation_time_s")
    validate_triad_ids(_array(metadata["triad_ids"], "triad_ids"))
    counts = _object(metadata["counts"], "counts", COUNT_KEYS)
    for key in COUNT_KEYS:
        validate_id(counts[key], key)
    model = _object(metadata["model"], "model", (
        "kind", "version", "energy_definition",
    ))
    _require(model["kind"] in ("python_ideal", "geant4_response"),
             "Unsupported model kind")
    for key in ("version", "energy_definition"):
        _string(model[key], key)
    parameter_names = ("generation", "response", "background", "hit_id_assignment")
    params = _object(metadata["parameters"], "parameters", parameter_names)
    for key in parameter_names:
        _object(params[key], key)
    response = _object(params["response"], "response", (
        "aggregation", "bin_width_us",
    ))
    if response["aggregation"] == "none":
        _require(response["bin_width_us"] is None,
                 "Unaggregated bin width must be null")
    elif response["aggregation"] == "fixed_time_bin":
        validate_quantity(response["bin_width_us"], "bin_width_us", positive=True)
    else:
        raise ValueError("Unsupported response aggregation")
    generation = params["generation"]
    # Model-specific extensions are opaque unless their fields have an
    # established meaning in the existing ideal generation model.
    known_ideal = (
        metadata["run_kind"] == "simulation"
        and model["kind"] == "python_ideal"
        and model["version"] == "m0-02-v1"
    )
    if known_ideal:
        names = {f.name for f in fields(GenerationConfig)}
        _object(generation, "generation", names | {
            "event_count_method", "fixed_signal_count", "event_placement",
        })
        config = GenerationConfig(**{name: generation[name] for name in names})
        continuous = metadata["observation_mode"] == "continuous"
        count_method = "poisson" if continuous else "fixed"
        _require(generation["event_count_method"] == count_method,
                 "Model event count method mismatch")
        expected_placement = {
            "continuous": "uniform_conditional_on_count",
            "independent": "independent_at_zero",
            "truth_only": "none",
        }[metadata["observation_mode"]]
        _require(generation["event_placement"] == expected_placement,
                 "Model event placement mismatch")
        _require(response["aggregation"] == "none",
                 "Ideal model cannot use binned aggregation")
        count = generation["fixed_signal_count"]
        if continuous:
            _require(count is None, "Poisson generation cannot have a fixed count")
        else:
            validate_id(count, "fixed_signal_count")
            if metadata["truth_status"] == "complete":
                _require(count == counts["generated_signal_events"],
                         "Fixed signal count mismatch")
            _require(config.signal_rate_hz == config.prompt_rate_hz
                     == config.delayed_rate_hz == 0,
                     "Fixed-count ideal generation must have zero rates")
        for key in ("prompt_rate_hz", "delayed_rate_hz"):
            _require(params["background"].get(key) == getattr(config, key),
                     f"Background {key} disagrees with generation")
    for key in ("prompt_rate_hz", "delayed_rate_hz"):
        _require(key in params["background"], f"Missing background {key}")
        value = params["background"][key]
        if value is not None:
            validate_quantity(value, key)
    if params["generation"].get("tau_us") is not None:
        validate_quantity(params["generation"]["tau_us"], "tau_us", positive=True)
    histogram_scale(metadata)
    random = _object(metadata["random"], "random", ("seed", "streams"))
    streams = _array(random["streams"], "streams")
    if random["seed"] is None:
        _require(not streams, "Null seed cannot have streams")
    else:
        _require(type(random["seed"]) is int and random["seed"] >= 0,
                 "Invalid random seed")
    names = set()
    for item in streams:
        _object(item, "random stream", ("name", "algorithm", "seed_material"))
        name = _string(item["name"], "stream name")
        _require(name not in names, "Duplicate random stream name")
        names.add(name)
        _string(item["algorithm"], "stream algorithm")
        _require(item["seed_material"] is not None, "Missing seed material")
    if "draw_order_specification" in random:
        _string(random["draw_order_specification"], "draw_order_specification")
    if known_ideal:
        _validate_ideal_streams(random, metadata["observation_mode"])
    settings = selection_settings(metadata)
    _verify_provenance(raw, metadata)
    if "raw_artifacts_sha256" in metadata:
        hashes = _object(metadata["raw_artifacts_sha256"], "raw_artifacts_sha256")
        required = {"observations.csv", "hits.csv", "candidates.csv"}
        required.update(name for name in ("events.csv", "hit_truth.csv")
                        if metadata["truth_status"] == "complete"
                        or (raw / name).exists())
        required.update(f"selections/{s.selection_id}/pairs.csv" for s in settings)
        _require(required <= hashes.keys(), "Incomplete raw hash manifest")
        for name, digest in hashes.items():
            _verify_artifact(raw, name, digest)


def dataset_counts(observed, truth) -> dict:
    """Count observations and known events independently of selection."""
    counts = Counter((e.origin, e.background_stage) for e in truth.events)
    result = {
        "observation_count": len(observed.observations),
        "generated_signal_events": counts["signal", None],
        "generated_background_prompt_candidates": counts["background", "prompt"],
        "generated_background_delayed_candidates": counts["background", "delayed"],
        "generated_calibration_events": counts["calibration", None],
        "observed_hits": sum(len(o.hits) for o in observed.observations),
    }
    for key, value in result.items():
        validate_id(value, key)
    return result


def observation_time(observed) -> float | None:
    """Return the summed interval duration in seconds, or null."""
    if observed.observation_mode == "truth_only":
        return None
    return validate_quantity(
        math.fsum(o.duration_us for o in observed.observations) / 1e6,
        "total_observation_time_s",
    )


def _read_observed(raw, metadata):
    durations = {}
    for row in read_rows(raw / "observations.csv", OBS_COLUMNS):
        oid = _int(row, "observation_id")
        _require(oid not in durations, "Duplicate observation_id")
        durations[oid] = _float(row, "duration_us")
    hits = defaultdict(list)
    for row in read_rows(raw / "hits.csv", HIT_COLUMNS):
        oid = _int(row, "observation_id")
        _require(oid in durations, "Unknown hit observation_id")
        hits[oid].append(Hit(
            _int(row, "hit_id"), _float(row, "time_us"), row["detector_id"],
            _float(row, "energy_mev"),
        ))
    return ObservationDataset(
        tuple(Observation(oid, duration, tuple(hits[oid]))
              for oid, duration in durations.items()),
        tuple(metadata["triad_ids"]), metadata["observation_mode"],
    )


def _event(row):
    return EventTruth(
        _int(row, "event_id"), _int(row, "observation_id", nullable=True),
        row["origin"], _float(row, "event_time_us", nullable=True),
        row["background_stage"] or None,
        _float(row, "generated_delay_us", nullable=True),
        _int(row, "source_event_id", nullable=True), row["capture_status"],
        _float(row, "capture_time_rel_us", nullable=True),
    )


def _read_truth(raw, observed, metadata):
    def rows(name):
        if metadata["truth_status"] == "incomplete" and not (raw / name).exists():
            return ()
        return read_rows(raw / name, _INPUT_COLUMNS[name])

    truth = TruthDataset(
        tuple(_event(row) for row in rows("events.csv")),
        tuple(HitTruth(_int(row, "hit_id"), _int(row, "event_id"), row["stage"])
              for row in rows("hit_truth.csv")),
        metadata["truth_status"],
    )
    validate_truth(observed, truth)
    return truth


def read_bundle(raw: Path) -> Bundle:
    """Read and validate metadata, observations and known truth.

    Selection artifacts are independently checked by validate_bundle.
    Incomplete truth may omit files, but any supplied rows must be valid.
    """
    raw = Path(raw)
    metadata = read_json(raw / "metadata.json")
    _validate_metadata(raw, metadata)
    observed = _read_observed(raw, metadata)
    truth = _read_truth(raw, observed, metadata)
    _require(observation_time(observed) == metadata["total_observation_time_s"],
             "Observation time mismatch")
    _require(all(metadata["counts"][k] == v
                 for k, v in dataset_counts(observed, truth).items()),
             "Metadata count mismatch")
    return Bundle(metadata, observed, truth)


def _candidates(observed, settings):
    if not settings:
        return {}
    return {
        o.observation_id: build_candidates(
            o.hits, duration_us=o.duration_us, triad_ids=observed.triad_ids,
            energy_cuts=settings[0].energy_cuts,
        ) for o in observed.observations
    }


def _selections(candidates, setting):
    return tuple(
        IntervalSelection(oid, cs, pair_candidates(cs, window_us=setting.window_us))
        for oid, cs in candidates.items()
    )


def _candidate_records(candidates):
    return (
        (oid, *c.candidate_id, c.triad_id, c.time_us, c.energy_left_mev,
         c.energy_right_mev, c.energy_sum_mev, c.classification)
        for oid, cs in candidates.items() for c in cs
    )


def _pair_records(selections):
    return (
        (s.observation_id, *p.prompt_candidate_id, *p.delayed_candidate_id,
         p.delta_t_us) for s in selections for p in s.pairs
    )


def read_candidates(raw: Path):
    """Yield validated candidate records with their observation IDs.

    Use validate_bundle for cross-file and rule consistency.
    """
    raw = Path(raw)
    for r in read_rows(raw / "candidates.csv", CANDIDATE_COLUMNS):
        c = Candidate(
            (_int(r, "left_hit_id"), _int(r, "right_hit_id")), r["triad_id"],
            _float(r, "time_us"), _float(r, "energy_left_mev"),
            _float(r, "energy_right_mev"), r["classification"],
        )
        total = _float(r, "energy_sum_mev")
        _require(total == c.energy_sum_mev, "Candidate energy sum mismatch")
        yield _int(r, "observation_id"), c


def read_pairs(raw: Path, selection_id: str):
    """Yield validated pair records with their observation IDs."""
    validate_triad_id(selection_id)
    path = Path(raw) / "selections" / selection_id / "pairs.csv"
    for r in read_rows(path, PAIR_COLUMNS):
        p = Pair(
            (_int(r, "prompt_left_hit_id"), _int(r, "prompt_right_hit_id")),
            (_int(r, "delayed_left_hit_id"), _int(r, "delayed_right_hit_id")),
            _float(r, "delta_t_us"),
        )
        yield _int(r, "observation_id"), p


def _read_candidate_records(raw):
    for oid, c in read_candidates(raw):
        yield (oid, *c.candidate_id, c.triad_id, c.time_us,
               c.energy_left_mev, c.energy_right_mev, c.energy_sum_mev,
               c.classification)


def _read_pair_records(raw, setting):
    for oid, p in read_pairs(raw, setting.selection_id):
        yield (oid, *p.prompt_candidate_id, *p.delayed_candidate_id, p.delta_t_us)


def _match_records(expected, actual, name):
    remaining = set(expected)
    for record in actual:
        _require(record in remaining, f"Unexpected or duplicate {name}: {record}")
        remaining.remove(record)
    _require(not remaining, f"Missing {name} records: {len(remaining)}")


def _summary_item(setting, evaluation):
    return {
        "selection_id": setting.selection_id,
        "counts": asdict(evaluation.counts),
        "metrics": asdict(evaluation.metrics),
        "validation": {
            "has_unused_eligible_pair": evaluation.has_unused_eligible_pair,
            "truth_evaluation_status": evaluation.truth_evaluation_status,
            "truth_unavailable_reason": evaluation.truth_unavailable_reason,
        },
    }


def _generation_stats(bundle):
    truth = bundle.truth
    if truth.truth_status != "complete" or any(
        e.origin == "calibration" for e in truth.events
    ):
        return None
    delays = [e.generated_delay_us for e in truth.events if e.origin == "signal"]
    if not delays or any(value is None for value in delays):
        return None
    total = math.fsum(delays)
    return {"sample_count": len(delays), "sum_us": total,
            "mean_us": total / len(delays)}


def _hist_rows(sid, name, histogram):
    if histogram is None:
        return []
    return [
        (sid, name, left, right, count, histogram.total_count)
        for left, right, count in zip(
            histogram.bin_edges_us[:-1], histogram.bin_edges_us[1:],
            histogram.counts, strict=True,
        )
    ]


def _analysis(bundle, candidates, settings, handle_selection):
    """Evaluate each window independently; do not retain every window's pairs."""
    scale = histogram_scale(bundle.metadata)
    histograms = []
    if scale is not None:
        histograms.extend(_hist_rows(
            None, "generated_delay", generated_delay_histogram(
                bundle.observed, bundle.truth, tau_us=scale,
            ),
        ))
    summaries = []
    observable_histogram = None
    for setting in settings:
        selections = _selections(candidates, setting)
        # Scale is irrelevant to counts/metrics. An internal scale is used
        # only to call the existing evaluator when histograms are not requested.
        result = evaluate_selection(
            bundle.observed, selections, window_us=setting.window_us,
            tau_us=scale if scale is not None else 1.0, truth=bundle.truth,
        )
        if scale is not None:
            observable = result.histograms.observable_true_delay
            if observable is not None:
                if observable_histogram is None:
                    histograms.extend(_hist_rows(
                        None, "observable_true_delay", observable,
                    ))
                    observable_histogram = observable
                else:
                    _require(observable == observable_histogram,
                             "Observable delay histogram changed with window")
            for name in ("accepted_all", "accepted_true", "accepted_false"):
                histograms.extend(_hist_rows(
                    setting.selection_id, name, getattr(result.histograms, name),
                ))
        summaries.append(_summary_item(setting, result))
        handle_selection(setting, selections)
    return summaries, histograms


def _match_values(actual, expected, name):
    """Compare required values exactly, including integer and boolean types."""
    if isinstance(expected, dict):
        _object(actual, name, expected)
        for key, val in expected.items():
            _match_values(actual[key], val, f"{name}.{key}")
        return
    if type(expected) is float:
        _require(type(actual) in (int, float) and actual == expected,
                 f"{name} mismatch")
    else:
        _require(type(actual) is type(expected) and actual == expected,
                 f"{name} mismatch")


def _check_summary(summary, bundle, expected):
    _object(summary, "summary", (
        "schema_version", "run_id", "generation_statistics", "selections",
    ))
    _match_values(summary["schema_version"], SCHEMA_VERSION, "summary schema")
    _match_values(summary["run_id"], bundle.metadata["run_id"], "summary run_id")
    actual = {}
    for item in _array(summary["selections"], "summary selections"):
        _object(item, "selection summary", (
            "selection_id", "counts", "metrics", "validation",
        ))
        sid = validate_triad_id(item["selection_id"])
        _require(sid not in actual, "Duplicate summary selection_id")
        actual[sid] = item
    _require(set(actual) == {e["selection_id"] for e in expected},
             "Summary selection IDs mismatch")
    for e in expected:
        item = actual[e["selection_id"]]
        counts = {k: v for k, v in e["counts"].items()
                  if k not in EXTRA_COUNTS or k in item["counts"]}
        _match_values(item["counts"], counts, "summary counts")
        _match_values(item["metrics"], e["metrics"], "summary metrics")
        if item["validation"] is not None:
            validation = _object(item["validation"], "validation")
            for key, value in e["validation"].items():
                if key in validation:
                    _match_values(validation[key], value, f"validation.{key}")
            if "deterministic_pass" in validation:
                _match_values(validation["deterministic_pass"], True,
                              "validation.deterministic_pass")
    stats = summary["generation_statistics"]
    reference = _generation_stats(bundle)
    if reference is None:
        _require(stats is None,
                 "Generation statistics must be null when not applicable")
    else:
        _object(stats, "generation_statistics", reference)
        _match_values(stats["sample_count"], reference["sample_count"],
                      "generation sample_count")
        for key in ("sum_us", "mean_us"):
            value = validate_quantity(stats[key], key)
            _require(math.isclose(value, reference[key], rel_tol=1e-12, abs_tol=0),
                     f"Generation {key} mismatch")


def read_histograms(path: Path):
    """Yield serialized histogram tuples with nullable ID/overflow boundary."""
    path = Path(path)
    for r in read_rows(path, HIST_COLUMNS):
        yield (r["selection_id"] or None, r["distribution"],
               _float(r, "bin_left_us"), _float(r, "bin_right_us", nullable=True),
               _int(r, "count"), _int(r, "total_count"))


def find_results(raw: Path) -> Path:
    """Resolve the conventional split layout or the colocated fixture."""
    # Normalize relative paths without following the raw storage symlink.
    raw = Path(os.path.abspath(raw))
    if (raw / "summary.json").is_file():
        return raw
    return raw.parent.parent / "results" / raw.name


def validate_bundle(raw: Path, results: Path | None = None) -> Bundle:
    """Read all v1 artifacts and recompute deterministic selections/metrics.

    Formal statistical extensions are retained but are not re-judged.
    """
    raw = Path(raw)
    results = Path(results) if results is not None else find_results(raw)
    bundle = read_bundle(raw)
    _require((raw / "metadata.json").read_bytes()
             == (results / "metadata.json").read_bytes(),
             "Raw/results metadata copies differ")
    summary = read_json(results / "summary.json")
    settings = selection_settings(bundle.metadata)
    selections_dir = raw / "selections"
    actual = (
        {p.name for p in selections_dir.iterdir()}
        if selections_dir.exists() else set()
    )
    _require(actual == {s.selection_id for s in settings},
             "Selection directories mismatch")
    candidates = _candidates(bundle.observed, settings)
    _match_records(_candidate_records(candidates), _read_candidate_records(raw),
                   "candidate")

    def check_selection(setting, selections):
        _match_records(_pair_records(selections), _read_pair_records(raw, setting),
                       "pair")

    summaries, histograms = _analysis(bundle, candidates, settings, check_selection)
    _check_summary(summary, bundle, summaries)
    path = results / "histograms.csv"
    if path.exists():
        _require(histogram_scale(bundle.metadata) is not None,
                 "Histogram scale is unavailable")
        _match_records(histograms, read_histograms(path), "histogram")
    return replace(bundle, summary=summary)


def _write_inputs(raw, bundle, source_raw):
    observed, truth = bundle.observed, bundle.truth
    tables = {
        "observations.csv": (
            (o.observation_id, o.duration_us) for o in observed.observations
        ),
        "hits.csv": (
            (o.observation_id, h.hit_id, h.time_us, h.detector_id, h.energy_mev)
            for o in observed.observations for h in o.hits
        ),
        "events.csv": (
            tuple(getattr(e, key) for key in EVENT_COLUMNS) for e in truth.events
        ),
        "hit_truth.csv": (
            tuple(getattr(h, key) for key in TRUTH_COLUMNS) for h in truth.hit_truth
        ),
    }
    for name, rows in tables.items():
        if source_raw is not None and (source_raw / name).is_file():
            shutil.copyfile(source_raw / name, raw / name)
        else:
            write_rows(raw / name, _INPUT_COLUMNS[name], rows)


def write_bundle(raw: Path, results: Path, bundle: Bundle, *, source_raw=None) -> None:
    """Write into caller-owned staging directories, leaving publication to CLI.

    Args:
        raw: Empty staging directory (may contain provenance source files).
        results: Empty result staging directory.
        bundle: Dataset and metadata for the new analysis.
        source_raw: Optional source's raw tables to copy byte-for-byte.
    """
    metadata = dict(bundle.metadata)
    metadata["counts"] = dataset_counts(bundle.observed, bundle.truth)
    metadata["total_observation_time_s"] = observation_time(bundle.observed)
    metadata["truth_status"] = bundle.truth.truth_status
    bundle = replace(bundle, metadata=metadata)
    validate_truth(bundle.observed, bundle.truth)
    _write_inputs(raw, bundle, source_raw)
    settings = selection_settings(metadata)
    candidates = _candidates(bundle.observed, settings)
    write_rows(raw / "candidates.csv", CANDIDATE_COLUMNS,
               _candidate_records(candidates))

    def save_selection(setting, selections):
        folder = raw / "selections" / setting.selection_id
        folder.mkdir(parents=True)
        write_rows(folder / "pairs.csv", PAIR_COLUMNS, _pair_records(selections))

    summaries, histograms = _analysis(bundle, candidates, settings, save_selection)
    if histogram_scale(metadata) is not None:
        write_rows(results / "histograms.csv", HIST_COLUMNS, histograms)
    write_json(results / "summary.json", {
        "schema_version": SCHEMA_VERSION, "run_id": metadata["run_id"],
        "generation_statistics": _generation_stats(bundle),
        "selections": summaries,
    })
    raw_files = [
        *(raw / name for name in (*_INPUT_COLUMNS, "candidates.csv")),
        *(raw / "selections" / s.selection_id / "pairs.csv" for s in settings),
    ]
    metadata["raw_artifacts_sha256"] = {
        p.relative_to(raw).as_posix(): sha256(p) for p in sorted(raw_files)
    }
    write_json(raw / "metadata.json", metadata)
    shutil.copyfile(raw / "metadata.json", results / "metadata.json")
