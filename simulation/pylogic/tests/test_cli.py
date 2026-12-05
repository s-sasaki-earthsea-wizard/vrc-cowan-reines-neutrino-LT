"""Exercise the public CLI using small predefined inputs and stored records."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
CLI = ROOT / "scripts/run_coincidence_sim.py"
FIXTURE = ROOT / "docs/examples/common_data_v1"


def run(*args, cwd=ROOT):
    return subprocess.run(
        [sys.executable, str(CLI), *map(str, args)], cwd=cwd,
        capture_output=True, text=True,
    )


def ok(*args, cwd=ROOT):
    result = run(*args, cwd=cwd)
    assert result.returncode == 0, result.stderr
    return result


def data(path):
    return json.loads(path.read_text())


@pytest.fixture
def generate(tmp_path):
    def factory(config, *, run_id="test", seed=42, out=None):
        path = tmp_path / "experiment settings.json"
        path.write_text(json.dumps(config))
        out = out if out is not None else tmp_path / "out"
        result = run("generate", "--config", path, "--seed", seed,
                     "--run-id", run_id, "--data-dir", out)
        return result, out / "raw" / run_id, out / "results" / run_id
    return factory


def spec(mode, **kwargs):
    return {"experiment_id": "test", "rng_experiment_id": 1,
            "observation_mode": mode, **kwargs}


@pytest.mark.parametrize("config", [
    spec("truth_only", signal_count=10),
    spec("continuous", duration_s=0.05,
         generation={"prompt_rate_hz": 400, "delayed_rate_hz": 400},
         windows_us=[0, 4, 16]),
    spec("independent", duration_us=64, signal_count=20, windows_us=[1, 4, 32]),
    spec("continuous", duration_s=0.05, generation={
        "signal_rate_hz": 200, "prompt_rate_hz": 2000, "delayed_rate_hz": 2000,
    }, windows_us=[1, 4, 32]),
])
def test_generate_validate_reproducible(generate, tmp_path, config):
    result, raw, results = generate(config)
    assert result.returncode == 0, result.stderr
    ok("validate", "--input", raw, "--results", results)
    assert (raw / "metadata.json").read_bytes() == (results / "metadata.json").read_bytes()
    metadata = data(raw / "metadata.json")
    summary = data(results / "summary.json")
    assert metadata["random"]["seed"] == 42
    assert metadata["observation_mode"] == config["observation_mode"]
    assert len(summary["selections"]) == len(config.get("windows_us", []))
    if config["observation_mode"] == "truth_only":
        assert metadata["total_observation_time_s"] is None
        assert summary["generation_statistics"]["sample_count"] == 10
        assert not (raw / "selections").exists()
    replay, raw2, results2 = generate(config, out=tmp_path / "replay")
    assert replay.returncode == 0, replay.stderr
    assert data(raw2 / "metadata.json")["raw_artifacts_sha256"] == metadata["raw_artifacts_sha256"]
    assert (results / "summary.json").read_bytes() == (results2 / "summary.json").read_bytes()
    assert (results / "histograms.csv").read_bytes() == (results2 / "histograms.csv").read_bytes()


def test_analyze_fixture_and_preserve_original(tmp_path):
    out = tmp_path / "analysis"
    originals = {p: p.read_bytes() for p in FIXTURE.rglob("*") if p.is_file()}
    ok("analyze", "--input", FIXTURE, "--window-us", 2, 4,
       "--data-dir", out)
    raw = out / "raw/fixture-m0-03"
    results = out / "results/fixture-m0-03"
    ok("validate", "--input", raw)
    metadata = data(raw / "metadata.json")
    assert metadata["run_kind"] == "fixture"
    assert metadata["random"]["seed"] is None
    assert {s["selection_id"] for s in metadata["selection_settings"]}.isdisjoint({"w4"})
    assert (raw / "hits.csv").read_bytes() == originals[FIXTURE / "hits.csv"]
    assert (raw / "source/input_metadata.json").read_bytes() == originals[FIXTURE / "metadata.json"]
    items = data(results / "summary.json")["selections"]
    assert [s["counts"]["true_pairs"] for s in items] == [0, 1]
    assert [s["counts"]["false_pairs"] for s in items] == [1, 1]
    assert not (results / "histograms.csv").exists()
    assert all(p.read_bytes() == original for p, original in originals.items())


def test_analysis_histogram_scale_without_fabricating_tau(tmp_path):
    out = tmp_path / "analysis"
    ok("analyze", "--input", FIXTURE, "--window-us", 4,
       "--histogram-scale-us", 4, "--data-dir", out)
    raw = out / "raw/fixture-m0-03"
    results = out / "results/fixture-m0-03"
    metadata = data(raw / "metadata.json")
    assert metadata["histogram_scale_us"] == 4
    assert "tau_us" not in metadata["parameters"]["generation"]
    text = (results / "histograms.csv").read_text()
    assert ",observable_true_delay,4.0,8.0,1,1" in text
    ok("validate", "--input", raw)


def test_incomplete_and_no_truth_keep_observed_results(tmp_path):
    import shutil

    source = tmp_path / "fixture"
    shutil.copytree(FIXTURE, source)
    metadata = data(source / "metadata.json")
    metadata["truth_status"] = "incomplete"
    (source / "metadata.json").write_text(json.dumps(metadata))
    (source / "hit_truth.csv").unlink()
    out = tmp_path / "out"
    ok("analyze", "--input", source, "--window-us", 4, "--data-dir", out)
    result = data(out / "results/fixture-m0-03/summary.json")["selections"][0]
    assert result["counts"]["accepted_pairs"] == 2
    assert result["counts"]["true_pairs"] is None
    assert result["metrics"]["purity"]["denominator"] == 2
    assert result["metrics"]["purity"]["value"] is None
    assert result["validation"]["truth_unavailable_reason"] == "incomplete_truth"
    ok("validate", "--input", out / "raw/fixture-m0-03")


def test_nonoverwriting_output(generate):
    config = spec("truth_only", signal_count=0)
    result, raw, results = generate(config)
    assert result.returncode == 0, result.stderr
    before = {p: p.read_bytes() for root in (raw, results)
              for p in root.rglob("*") if p.is_file()}
    again, _, _ = generate(config, seed=43)
    assert again.returncode != 0
    assert all(p.read_bytes() == text for p, text in before.items())


@pytest.mark.parametrize("config", [
    spec("truth_only", signal_count=5, windows_us=[4]),
    spec("truth_only", signal_count=True),
    spec("independent", signal_count=2, duration_us=64, duration_s=1),
    spec("continuous", duration_s=0, windows_us=[4, 4.0]),
    spec("continuous", duration_s=-1),
    spec("continuous", duration_s=1, unexpected=2),
    spec("unknown"),
])
def test_invalid_config_leaves_no_run(generate, config):
    result, raw, results = generate(config)
    assert result.returncode != 0
    assert not raw.exists()
    assert not results.exists()


def test_changed_energy_cuts_require_new_run_id(tmp_path):
    cuts = tmp_path / "cuts.json"
    cuts.write_text(json.dumps({"prompt_min_mev": 0.3}))
    out = tmp_path / "out"
    args = ("analyze", "--input", FIXTURE, "--window-us", 4,
            "--energy-cuts", cuts, "--data-dir", out)
    assert run(*args).returncode != 0
    ok(*args, "--run-id", "changed-cuts")
    raw = out / "raw/changed-cuts"
    assert data(raw / "metadata.json")["run_id"] == "changed-cuts"
    ok("validate", "--input", raw)


def test_generation_without_selection_and_histogram_mutation(generate):
    config = spec("independent", signal_count=4, duration_us=64, windows_us=[])
    result, raw, results = generate(config)
    assert result.returncode == 0, result.stderr
    assert len((raw / "candidates.csv").read_text().splitlines()) == 1
    assert not (raw / "selections").exists()
    assert not data(results / "summary.json")["selections"]
    ok("validate", "--input", raw)
    original = (results / "histograms.csv").read_bytes()
    assert len(original.splitlines()) == 8
    (results / "histograms.csv").write_bytes(original.splitlines(keepends=True)[0])
    failure = run("validate", "--input", raw)
    assert failure.returncode != 0 and "histogram" in failure.stderr


def test_result_metadata_copy_and_generation_statistics_are_required(generate):
    result, raw, results = generate(spec("truth_only", signal_count=4))
    assert result.returncode == 0, result.stderr
    path = results / "metadata.json"
    original = path.read_bytes()
    path.write_bytes(original + b"\n")
    assert run("validate", "--input", raw).returncode != 0
    path.write_bytes(original)
    summary = data(results / "summary.json")
    summary["generation_statistics"] = None
    (results / "summary.json").write_text(json.dumps(summary))
    assert run("validate", "--input", raw).returncode != 0


def test_observation_only_input_and_truth_permutation(tmp_path):
    import shutil

    source = tmp_path / "source"
    shutil.copytree(FIXTURE, source)
    baseline = tmp_path / "baseline"
    ok("analyze", "--input", source, "--window-us", 2, 4,
       "--data-dir", baseline)
    # Relabel the two signal parent IDs in every contribution, while keeping
    # the generated ledger valid. No observation or selected pair may change.
    truth = source / "hit_truth.csv"
    rows = truth.read_text().splitlines()
    changed = [rows[0]]
    for row in rows[1:]:
        hit, event, stage = row.split(",")
        changed.append(",".join([hit, {"100": "200", "200": "100"}.get(event, event), stage]))
    truth.write_text("\n".join(changed) + "\n")
    swap = tmp_path / "swap"
    ok("analyze", "--input", source, "--window-us", 2, 4, "--data-dir", swap)
    # Remove the entire truth dataset with an explicit incomplete declaration.
    d = data(source / "metadata.json")
    d["truth_status"] = "incomplete"
    for key in d["counts"]:
        if key.startswith("generated_"):
            d["counts"][key] = 0
    d["additional_metadata"] = {"opaque": "preserved in source"}
    (source / "metadata.json").write_text(json.dumps(d))
    (source / "events.csv").unlink()
    truth.unlink()
    without = tmp_path / "without"
    ok("analyze", "--input", source, "--window-us", 2, 4,
       "--data-dir", without)
    before = baseline / "raw/fixture-m0-03"
    for out in (swap, without):
        raw = out / "raw/fixture-m0-03"
        for path in [before / "candidates.csv", *before.glob("selections/*/pairs.csv")]:
            assert path.read_bytes() == (raw / path.relative_to(before)).read_bytes()
    assert data(without / "raw/fixture-m0-03/source/input_metadata.json")[
        "additional_metadata"] == {"opaque": "preserved in source"}
    summary = data(without / "results/fixture-m0-03/summary.json")
    assert [item["counts"]["true_pairs"] for item in summary["selections"]] == [None, None]


def test_result_only_collision(generate, tmp_path):
    out = tmp_path / "out"
    existing = out / "results/test"
    existing.mkdir(parents=True)
    (existing / "sentinel").write_text("keep")
    result, raw, results = generate(spec("truth_only", signal_count=0), out=out)
    assert result.returncode != 0
    assert not raw.exists()
    assert (results / "sentinel").read_text() == "keep"


def test_publication_failure_removes_own_run(tmp_path, monkeypatch):
    import importlib

    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    driver = importlib.import_module("run_coincidence_sim")
    config = tmp_path / "config.json"
    config.write_text(json.dumps(spec("truth_only", signal_count=1)))
    out = tmp_path / "out"
    args = driver.parser().parse_args([
        "generate", "--config", str(config), "--seed", "42",
        "--run-id", "test", "--data-dir", str(out),
    ])
    bundle = driver.generated_bundle(args)
    original_rename = Path.rename

    def fail_second(path, target):
        if target == out / "results/test":
            raise OSError("Simulated publication failure")
        return original_rename(path, target)
    monkeypatch.setattr(Path, "rename", fail_second)
    with pytest.raises(OSError, match="Simulated"):
        driver.publish(args, bundle)
    for subdir in ("raw", "results"):
        assert not list((out / subdir).iterdir())


def test_split_stage_destinations_and_dirty_snapshot(tmp_path, monkeypatch):
    import importlib
    import shlex
    from hashlib import sha256

    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    driver = importlib.import_module("run_coincidence_sim")
    config = tmp_path / "config with spaces.json"
    config.write_text(json.dumps(spec("truth_only", signal_count=1)))
    out = tmp_path / "output with spaces"
    out.mkdir()
    external = tmp_path / "separate-raw"
    external.mkdir()
    (out / "raw").symlink_to(external, target_is_directory=True)
    args = driver.parser().parse_args([
        "generate", "--config", str(config), "--seed", "42",
        "--run-id", "test", "--data-dir", str(out),
    ])
    monkeypatch.setattr(sys, "orig_argv", [
        sys.executable, str(CLI), "generate", "--config", str(config),
    ])
    original_check_output = subprocess.check_output

    def dirty_status(command, **kwargs):
        if command == ["git", "status", "--porcelain"]:
            return " M scripts/run_coincidence_sim.py"
        return original_check_output(command, **kwargs)

    monkeypatch.setattr(subprocess, "check_output", dirty_status)
    original_rename = Path.rename

    def same_parent(path, target):
        assert path.parent.resolve() == target.parent.resolve()
        return original_rename(path, target)
    monkeypatch.setattr(Path, "rename", same_parent)
    driver.publish(args, driver.generated_bundle(args))
    raw = external / "test"
    p = data(raw / "metadata.json")["provenance"]
    assert str(config) in shlex.split(p["command"][0])
    assert p["git_dirty"] is True
    for name, digest in p["source_sha256"].items():
        snapshot = raw / p["source_snapshot"] / name
        assert sha256(snapshot.read_bytes()).hexdigest() == digest
    ok("validate", "--input", raw, "--results", out / "results/test")
    snapshot.write_bytes(snapshot.read_bytes() + b"\n")
    result = run("validate", "--input", raw, "--results", out / "results/test")
    assert result.returncode != 0 and "SHA-256 mismatch" in result.stderr


@pytest.mark.parametrize("change", [
    lambda d: d["random"]["streams"][0]["seed_material"].__setitem__(0, 43),
    lambda d: d["random"]["streams"][0]["seed_material"].__setitem__(2, 3.0),
    lambda d: d["random"]["streams"].clear(),
    lambda d: d["parameters"]["generation"].update(tau_us="4"),
    lambda d: d["parameters"]["generation"].update(fixed_signal_count=99),
    lambda d: d["parameters"]["background"].update(prompt_rate_hz=1.0),
    lambda d: d["parameters"]["response"].update(
        aggregation="fixed_time_bin", bin_width_us=0.5,
    ),
])
def test_invalid_ideal_metadata(generate, change):
    result, raw, results = generate(spec("truth_only", signal_count=4))
    assert result.returncode == 0, result.stderr
    d = data(raw / "metadata.json")
    change(d)
    for path in (raw, results):
        (path / "metadata.json").write_text(json.dumps(d))
    assert run("validate", "--input", raw).returncode != 0


def test_window_option_overrides_configuration(tmp_path):
    config = tmp_path / "config.json"
    config.write_text(json.dumps(spec(
        "independent", signal_count=4, duration_us=64, windows_us=[4, 8],
    )))
    out = tmp_path / "out"
    ok("generate", "--config", config, "--seed", 42, "--run-id", "test",
       "--data-dir", out, "--window-us", 0, 0.125)
    raw = out / "raw/test"
    settings = data(raw / "metadata.json")["selection_settings"]
    assert [s["window_us"] for s in settings] == [0, 0.125]
    assert [s["selection_id"] for s in settings] == ["w0", "w0p125"]
    ok("validate", "--input", raw)
    assert run("analyze", "--input", raw, "--window-us", 1, "--run-id",
               "different-id", "--data-dir", tmp_path / "other").returncode != 0


def test_find_results_from_shallow_relative_paths(generate):
    result, raw, _ = generate(spec("truth_only", signal_count=4))
    assert result.returncode == 0, result.stderr
    ok("validate", "--input", raw.name, cwd=raw.parent)
    ok("validate", "--input", ".", cwd=raw)
    ok("validate", "--input", ".", cwd=FIXTURE)


def test_default_results_preserves_split_raw_symlink(generate, tmp_path):
    out = tmp_path / "symlink-layout"
    out.mkdir()
    external = tmp_path / "separate-storage"
    external.mkdir()
    (out / "raw").symlink_to(external, target_is_directory=True)
    result, raw, _ = generate(spec("truth_only", signal_count=4), out=out)
    assert result.returncode == 0, result.stderr
    ok("validate", "--input", Path("raw") / raw.name, cwd=out)
    ok("validate", "--input", raw)


def test_null_histogram_scale_falls_back_to_tau(generate):
    result, raw, results = generate(spec("truth_only", signal_count=4))
    assert result.returncode == 0, result.stderr
    metadata = data(raw / "metadata.json")
    metadata["histogram_scale_us"] = None
    for path in (raw, results):
        (path / "metadata.json").write_text(json.dumps(metadata))
    ok("validate", "--input", raw)


@pytest.mark.parametrize("config", [
    spec("continuous", duration_s=0.001, windows_us=[4]),
    spec("independent", signal_count=2, duration_us=64, windows_us=[4]),
    spec("truth_only", signal_count=4),
])
def test_known_ideal_rejects_inconsistent_event_placement(generate, config):
    result, raw, results = generate(config)
    assert result.returncode == 0, result.stderr
    metadata = data(raw / "metadata.json")
    metadata["parameters"]["generation"]["event_placement"] = None
    for path in (raw, results):
        (path / "metadata.json").write_text(json.dumps(metadata))
    result = run("validate", "--input", raw)
    assert result.returncode != 0 and "event placement" in result.stderr


@pytest.mark.parametrize("style", [
    "relative", "absolute", "external_relative", "external_absolute",
])
def test_source_bundle_path_is_portable(tmp_path, style):
    import shutil

    if style.startswith("external"):
        source = tmp_path / "fixture"
        shutil.copytree(FIXTURE, source)
        cwd = tmp_path
        argument = Path("fixture") if style == "external_relative" else source
        expected = str(argument)
    else:
        cwd = ROOT
        expected = FIXTURE.relative_to(ROOT).as_posix()
        argument = Path(expected) if style == "relative" else FIXTURE
    out = tmp_path / "out"
    ok("analyze", "--input", argument, "--window-us", 4, "--data-dir", out,
       cwd=cwd)
    provenance = data(out / "raw/fixture-m0-03/metadata.json")["provenance"]
    assert provenance["source_bundle_path"] == expected
    ok("validate", "--input", out / "raw/fixture-m0-03")
