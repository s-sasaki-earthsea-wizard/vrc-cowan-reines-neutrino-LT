"""Contract checks derived from the handcrafted v1 fixture."""

import csv
import json
import math
import shutil
from pathlib import Path

import pytest

from cowan_reines.bundle_io import read_bundle, validate_bundle

ROOT = Path(__file__).resolve().parents[3]
FIXTURE = ROOT / "docs/examples/common_data_v1"


@pytest.fixture
def bundle(tmp_path):
    target = tmp_path / "fixture"
    shutil.copytree(FIXTURE, target)
    return target


def change_json(path, change):
    data = json.loads(path.read_text())
    change(data)
    path.write_text(json.dumps(data))


def change_csv(path, change):
    with path.open(newline="") as stream:
        rows = list(csv.reader(stream))
    change(rows)
    with path.open("w", newline="") as stream:
        csv.writer(stream).writerows(rows)


def test_handcrafted_fixture(bundle):
    loaded = read_bundle(bundle)
    assert loaded.observed.observations[0].duration_us == 20
    assert len(loaded.observed.observations[0].hits) == 10
    assert {e.event_id for e in loaded.truth.events if e.origin == "signal"} == {
        100, 200, 300
    }
    checked = validate_bundle(bundle)
    counts = checked.summary["selections"][0]["counts"]
    assert (counts["prompt_candidates"], counts["delayed_candidates"],
            counts["eligible_pairs"], counts["accepted_pairs"]) == (3, 2, 2, 2)
    assert (counts["true_pairs"], counts["false_pairs"],
            counts["missed_signal_events"]) == (1, 1, 2)
    metrics = checked.summary["selections"][0]["metrics"]
    assert metrics["true_acceptance"]["value"] == 1 / 3
    assert metrics["purity"]["value"] == 0.5
    assert metrics["false_pair_rate_hz"]["value"] == 1 / 0.00002


def test_row_and_column_order_independent(bundle):
    for path in [*bundle.glob("*.csv"), *bundle.glob("selections/*/*.csv")]:
        change_csv(path, lambda rows: rows.__setitem__(
            slice(None), [rows[0][::-1], *[r[::-1] for r in rows[:0:-1]]]
        ))
    validate_bundle(bundle)


def test_metadata_extension_is_preserved(bundle):
    change_json(bundle / "metadata.json", lambda d: d.update(
        future_extension={"version": 1, "text": "opaque"}))
    loaded = validate_bundle(bundle)
    assert loaded.metadata["future_extension"] == {
        "version": 1, "text": "opaque"
    }


@pytest.mark.parametrize("field,value", [
    ("schema_version", "1.1.0"),
    ("run_id", "../other"),
    ("total_observation_time_s", 20),
    ("truth_status", "unknown"),
    ("triad_ids", ["T0", "T0"]),
    ("run_kind", False),
])
def test_bad_metadata(bundle, field, value):
    change_json(bundle / "metadata.json", lambda d: d.update({field: value}))
    with pytest.raises((ValueError, TypeError)):
        validate_bundle(bundle)


@pytest.mark.parametrize("filename,column,value", [
    ("hits.csv", "hit_id", "01"),
    ("hits.csv", "hit_id", "9007199254740992"),
    ("hits.csv", "hit_id", "1.0"),
    ("hits.csv", "hit_id", "+1"),
    ("hits.csv", "time_us", "nan"),
    ("hits.csv", "time_us", "1e999"),
    ("hits.csv", "time_us", "20"),
    ("hits.csv", "detector_id", "T1:L"),
    ("hits.csv", "observation_id", "999"),
    ("hits.csv", "energy_mev", ""),
    ("events.csv", "event_time_us", "20"),
    ("hit_truth.csv", "event_id", "999"),
    ("candidates.csv", "classification", "delayed"),
    ("candidates.csv", "energy_sum_mev", "100"),
    ("selections/w4/pairs.csv", "delta_t_us", "3"),
])
def test_corrupt_csv(bundle, filename, column, value):
    def change(rows):
        rows[1][rows[0].index(column)] = value
    change_csv(bundle / filename, change)
    with pytest.raises((ValueError, TypeError)):
        validate_bundle(bundle)


@pytest.mark.parametrize("filename", [
    "observations.csv", "hits.csv", "events.csv", "hit_truth.csv",
    "candidates.csv", "selections/w4/pairs.csv",
])
def test_missing_required_file(bundle, filename):
    (bundle / filename).unlink()
    with pytest.raises((ValueError, OSError)):
        validate_bundle(bundle)


@pytest.mark.parametrize("filename", [
    "observations.csv", "hits.csv", "events.csv", "hit_truth.csv",
    "candidates.csv", "selections/w4/pairs.csv",
])
def test_duplicate_row(bundle, filename):
    change_csv(bundle / filename, lambda rows: rows.append(rows[1][:]))
    with pytest.raises(ValueError):
        validate_bundle(bundle)


def test_complete_truth_cannot_omit_known_contribution(bundle):
    change_csv(bundle / "hit_truth.csv", lambda rows: rows.pop())
    with pytest.raises(ValueError):
        read_bundle(bundle)


def test_incomplete_truth_is_readable_but_corrupt_known_rows_are_not(bundle):
    change_json(bundle / "metadata.json",
                lambda d: d.update(truth_status="incomplete"))
    (bundle / "hit_truth.csv").unlink()
    loaded = read_bundle(bundle)
    assert loaded.truth.truth_status == "incomplete"
    assert not loaded.truth.hit_truth
    (bundle / "hit_truth.csv").write_text("hit_id,event_id,stage\n0,999,prompt\n")
    with pytest.raises(ValueError):
        read_bundle(bundle)


@pytest.mark.parametrize("value", [True, 1.0, 2, None])
def test_counts_are_exact_integers(bundle, value):
    change_json(bundle / "summary.json", lambda d: d["selections"][0][
        "counts"].update(true_pairs=value))
    with pytest.raises((ValueError, TypeError)):
        validate_bundle(bundle)


def test_metadata_counts_are_cross_checked(bundle):
    change_json(bundle / "metadata.json",
                lambda d: d["counts"].update(generated_signal_events=2))
    with pytest.raises(ValueError):
        read_bundle(bundle)


def test_raw_hash_verification(bundle):
    change_json(bundle / "metadata.json",
                lambda d: d.update(raw_artifacts_sha256={"hits.csv": "0"*64}))
    with pytest.raises(ValueError):
        read_bundle(bundle)


def test_json_duplicate_and_overflow(bundle):
    path = bundle / "metadata.json"
    original = path.read_text()
    for addition in ['"run_id": "duplicate", ', '"extra": 1e999, ',
                     '"extra": NaN, ']:
        path.write_text("{" + addition + original[1:])
        with pytest.raises(ValueError):
            read_bundle(bundle)


def test_binary64_boundary_not_rounded(bundle):
    # 20 us is excluded, the immediately preceding representable time is not.
    change_csv(bundle / "hits.csv", lambda rows: rows.append([
        "0", "9007199254740991", repr(math.nextafter(20.0, 0.0)),
        "T0:L", "0.0"
    ]))
    change_json(bundle / "metadata.json", lambda d: (
        d.update(truth_status="incomplete"), d["counts"].update(observed_hits=11)
    ))
    loaded = read_bundle(bundle)
    hit = next(h for h in loaded.observed.observations[0].hits
               if h.hit_id == 9007199254740991)
    assert hit.time_us == math.nextafter(20.0, 0.0)


def test_public_candidate_and_pair_readers(bundle):
    from cowan_reines.bundle_io import read_candidates, read_pairs

    assert [(oid, c.candidate_id, c.classification)
            for oid, c in read_candidates(bundle)] == [
        (0, (10, 2), "prompt"), (0, (8, 4), "delayed"),
        (0, (1, 9), "prompt"), (0, (7, 0), "delayed"),
        (0, (5, 3), "prompt"),
    ]
    assert [(oid, p.prompt_candidate_id, p.delayed_candidate_id, p.delta_t_us)
            for oid, p in read_pairs(bundle, "w4")] == [
        (0, (10, 2), (8, 4), 4.0),
        (0, (1, 9), (7, 0), 2.0),
    ]


def test_valid_manifest_rejects_semantically_equal_byte_change(bundle):
    from hashlib import sha256

    entries = {p.relative_to(bundle).as_posix(): sha256(p.read_bytes()).hexdigest()
               for p in bundle.rglob("*.csv")}
    change_json(bundle / "metadata.json",
                lambda d: d.update(raw_artifacts_sha256=entries))
    validate_bundle(bundle)
    # The reorder is semantically harmless, but no longer the recorded bytes.
    change_csv(bundle / "hits.csv", lambda rows: rows.__setitem__(
        slice(1, None), rows[:0:-1]))
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        read_bundle(bundle)


@pytest.mark.parametrize("column", ["hit_id", "observation_id"])
def test_noncanonical_decimal_for_same_id(bundle, column):
    def change(rows):
        idx = rows[0].index(column)
        rows[1][idx] = "0" + rows[1][idx]
    change_csv(bundle / "hits.csv", change)
    with pytest.raises(ValueError, match="Invalid integer"):
        read_bundle(bundle)


@pytest.mark.parametrize("malformed", [
    "hit_id,time_us,detector_id,energy_mev",
    "observation_id,hit_id,time_us,detector_id,hit_id",
    "observation_id,hit_id,time_us,detector_id,energy_mev,extra",
])
def test_bad_csv_header(bundle, malformed):
    path = bundle / "hits.csv"
    path.write_text(malformed + "\n")
    with pytest.raises(ValueError, match="CSV header"):
        read_bundle(bundle)


def test_summary_noncanonical_count_denominator(bundle):
    change_json(bundle / "summary.json", lambda d: d["selections"][0][
        "metrics"]["purity"].update(denominator=2.0))
    with pytest.raises(ValueError, match="denominator"):
        validate_bundle(bundle)


def test_selection_scope_mismatch(bundle):
    change_csv(bundle / "selections/w4/pairs.csv", lambda rows: rows[1].__setitem__(0, "1"))
    with pytest.raises(ValueError, match="pair"):
        validate_bundle(bundle)


def test_observation_mode_and_time_checked(bundle):
    change_json(bundle / "metadata.json",
                lambda d: d.update(observation_mode="truth_only",
                                   total_observation_time_s=None,
                                   selection_settings=[]))
    with pytest.raises(ValueError):
        read_bundle(bundle)


def test_provenance_reference_hash_checked(bundle):
    change_json(bundle / "metadata.json", lambda d: d["provenance"][
        "input_artifacts"][0].update(sha256="0"*64))
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        read_bundle(bundle)


def test_unsupported_rule_and_unsafe_selection_id(bundle):
    path = bundle / "metadata.json"
    original = path.read_bytes()
    for key, value in [("rule_version", "future-v2"), ("selection_id", "../w4")]:
        path.write_bytes(original)
        change_json(path, lambda d: d["selection_settings"][0].update({key: value}))
        with pytest.raises(ValueError):
            read_bundle(bundle)


def test_writer_roundtrips_max_id_and_adjacent_time(bundle, tmp_path):
    from cowan_reines.bundle_io import write_bundle

    right_before_end = math.nextafter(20.0, 0.0)
    change_csv(bundle / "hits.csv", lambda rows: rows.append([
        "0", "9007199254740991", repr(right_before_end), "T0:L", "0"
    ]))
    change_json(bundle / "metadata.json", lambda d: (
        d.update(truth_status="incomplete"), d["counts"].update(observed_hits=11)
    ))
    before = read_bundle(bundle)
    raw = tmp_path / "raw"
    results = tmp_path / "results"
    raw.mkdir()
    results.mkdir()
    shutil.copytree(bundle / "source", raw / "source")
    write_bundle(raw, results, before)
    after = validate_bundle(raw, results)
    assert set(after.metadata["raw_artifacts_sha256"]) == {
        "observations.csv", "hits.csv", "events.csv", "hit_truth.csv",
        "candidates.csv", "selections/w4/pairs.csv",
    }
    assert before.observed == after.observed
    assert before.truth == after.truth
    assert after.summary["selections"][0]["counts"]["true_pairs"] is None
    hit = after.observed.observations[0].hits[-1]
    assert hit.hit_id == 2**53 - 1 and hit.time_us == right_before_end


def test_incomplete_manifest_with_correct_digest(bundle):
    from hashlib import sha256

    digest = sha256((bundle / "hits.csv").read_bytes()).hexdigest()
    change_json(bundle / "metadata.json", lambda d: d.update(
        raw_artifacts_sha256={"hits.csv": digest},
    ))
    with pytest.raises(ValueError, match="Incomplete raw hash manifest"):
        read_bundle(bundle)


@pytest.mark.parametrize("kind", ["parent", "symlink"])
def test_artifact_reference_stays_in_bundle(bundle, tmp_path, kind):
    from hashlib import sha256

    # Use only a temporary, harmless test artifact to check path containment.
    outside = tmp_path / "unrelated.txt"
    outside.write_text("test fixture")
    digest = sha256(outside.read_bytes()).hexdigest()
    if kind == "parent":
        name, message = "../unrelated.txt", "Invalid relative artifact path"
    else:
        name, message = "source/unrelated.txt", "Artifact outside bundle"
        (bundle / name).symlink_to(outside)
    change_json(bundle / "metadata.json", lambda d: d["provenance"][
        "input_artifacts"].append({"path": name, "sha256": digest}))
    with pytest.raises(ValueError, match=message):
        read_bundle(bundle)


@pytest.mark.parametrize("snapshot", ["source/code", "../other", None])
def test_snapshot_requires_valid_path_and_nonempty_manifest(bundle, snapshot):
    change_json(bundle / "metadata.json", lambda d: d["provenance"].update(
        source_snapshot=snapshot, source_sha256={},
    ))
    with pytest.raises(ValueError):
        read_bundle(bundle)


@pytest.mark.parametrize("conflict", ["cuts", "id"])
def test_shared_cuts_and_unique_selections(bundle, conflict):
    def change(metadata):
        first = metadata["selection_settings"][0]
        second = json.loads(json.dumps(first))
        second["window_us"] = 8.0
        if conflict == "cuts":
            second["selection_id"] = "w8"
            second["energy_cuts"]["prompt_min_mev"] = 0.2
        metadata["selection_settings"].append(second)

    change_json(bundle / "metadata.json", change)
    with pytest.raises(ValueError, match=(
        "share energy cuts" if conflict == "cuts" else "Duplicate selection_id"
    )):
        read_bundle(bundle)


def test_extra_selection_directory(bundle):
    (bundle / "selections/extra").mkdir()
    with pytest.raises(ValueError, match="Selection directories mismatch"):
        validate_bundle(bundle)


@pytest.mark.parametrize("extra", [True, False])
def test_csv_row_length_mismatch(bundle, extra):
    def change(rows):
        if extra:
            rows[1].append("extra")
        else:
            rows[1].pop()

    change_csv(bundle / "hits.csv", change)
    with pytest.raises(ValueError, match="Invalid row length"):
        read_bundle(bundle)


@pytest.mark.parametrize("mut", [
    lambda d: d["parameters"]["response"].update(
        aggregation="none", bin_width_us=0.5,
    ),
    lambda d: d["parameters"]["response"].update(
        aggregation="fixed_time_bin", bin_width_us=0,
    ),
    lambda d: d["selection_settings"][0]["energy_cuts"].update(
        delayed_each_positive=False,
    ),
    lambda d: d["selection_settings"][0]["energy_cuts"].update(unknown_cut=1.0),
])
def test_response_and_energy_cuts_constraints(bundle, mut):
    change_json(bundle / "metadata.json", mut)
    with pytest.raises(ValueError):
        read_bundle(bundle)


@pytest.mark.parametrize("mut", [
    lambda s: s["selections"][0]["metrics"]["purity"].update(value=0.25),
    lambda s: s["selections"][0]["metrics"]["purity"].update(unit="Hz"),
    lambda s: s["selections"][0].update(
        validation={"has_unused_eligible_pair": True},
    ),
    lambda s: s["selections"][0].update(validation={"deterministic_pass": False}),
    lambda s: s["selections"][0].pop("validation"),
])
def test_summary_metrics_and_validation_fields_checked(bundle, mut):
    change_json(bundle / "summary.json", mut)
    with pytest.raises(ValueError):
        validate_bundle(bundle)


@pytest.mark.parametrize("stats", [{}, {"unexpected": 123}])
def test_generation_statistics_must_be_null_when_inapplicable(bundle, stats):
    change_json(bundle / "summary.json",
                lambda d: d.update(generation_statistics=stats))
    with pytest.raises(ValueError, match="Generation statistics"):
        validate_bundle(bundle)


def test_histogram_rejected_without_scale(bundle):
    (bundle / "histograms.csv").write_text(
        "selection_id,distribution,bin_left_us,bin_right_us,count,total_count\n"
    )
    with pytest.raises(ValueError, match="Histogram scale is unavailable"):
        validate_bundle(bundle)
