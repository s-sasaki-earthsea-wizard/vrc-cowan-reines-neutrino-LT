"""E05 native transport checks, response integration and event-level statistics."""

import math
from collections import Counter, defaultdict

import numpy as np
from scipy.stats import binomtest

from .bundle_io import read_json, read_rows, read_transport_deposits, read_transport_events
from .models import EventTruth, Hit, HitTruth, Observation, ObservationDataset, TruthDataset

BIN_US = 0.125
DURATION_US = 1.0
EDGES_MEV = np.arange(62) / 20
EVENT_COLUMNS = (
    "source_event_id,x_mm,y_mm,z_mm,ux,uy,uz,kinetic_mev,fate,end_volume,"
    "end_x_mm,end_y_mm,end_z_mm,target_mev,left_mev,right_mev,world_mev,escape_mev,"
    "left_ann_mev,left_other_mev,right_ann_mev,right_other_mev"
).split(",")
PHOTON_COLUMNS = ("source_event_id", "parent_id", "mode", "energy_mev", "ux", "uy", "uz")


def require(condition, message):
    """Reject inconsistent transport or observation data."""
    if not condition:
        raise ValueError(message)


def manifest(native):
    """Read the completion marker written after flushing every native event."""
    run = read_json(native / "run.json")
    n = run["requested"]
    require(type(n) is int and n > 0 and type(run["completed"]) is int
            and n == run["completed"], "Incomplete transport count")
    require(type(run["deposits"]) is int and run["deposits"] >= 0, "Invalid deposit count")
    require(type(run["seed"]) is int and run["seed"] > 0 and run["rng"] == "MTwistEngine",
            "Invalid E05 random configuration")
    require(run["mode"] in ("moving", "rest") and run["model"] == "e05-v1"
            and run["geant4_version"] == "1143", "Unsupported E05 transport configuration")
    require(math.isclose(run["electron_mass_mev"], 0.51099895, abs_tol=1e-6),
            "Invalid electron mass")
    return run


def integrate(native, run):
    """Construct independent observations and truth from native CSV records."""
    events = sorted(read_transport_events(native / "geant4_events.csv"))
    n = run["requested"]
    require(events == list(range(n)), "Missing or duplicate transport events")
    deposits = defaultdict(list)
    totals = np.zeros((n, 2))
    seen = set()
    for did, eid, tank, time, energy, stage in read_transport_deposits(native / "geant4_deposits.csv"):
        require(did not in seen and eid < n, "Duplicate deposit or unknown source event")
        require(tank in ("T0:L", "T0:R") and energy > 0, "Invalid tank or deposited energy")
        require(stage in ("prompt", "delayed", "other"), "Invalid deposit stage")
        seen.add(did)
        deposits[eid].append((did, tank, time, energy, stage))
    require(len(seen) == run["deposits"], "Deposit count disagrees with completion marker")
    observations, truth_events, contributions = [], [], []
    bins_per_interval = int(DURATION_US / BIN_US)
    rng = np.random.Generator(np.random.PCG64([run["seed"], 5, 1]))
    hit_ids = rng.permutation(n * bins_per_interval * 2).reshape(n, bins_per_interval, 2)
    for eid in events:
        hits, energies, groups = [], defaultdict(list), defaultdict(list)
        for _, tank, time, energy, stage in sorted(deposits.pop(eid, [])):
            energies[tank].append(energy)
            if time < DURATION_US:
                # Scaling by this exact power of two preserves the half-open bin edges.
                groups[int(time / BIN_US), tank].append((energy, stage))
        for side, tank in enumerate(("T0:L", "T0:R")):
            totals[eid, side] = math.fsum(energies[tank])
        for (k, tank), group in sorted(groups.items()):
            hit_id = int(hit_ids[eid, k, int(tank == "T0:R")])
            hits.append(Hit(hit_id, k * BIN_US, tank, math.fsum(e for e, _ in group)))
            for stage in sorted({stage for _, stage in group}):
                contributions.append(HitTruth(hit_id, eid, stage))
        observations.append(Observation(eid, DURATION_US, tuple(hits)))
        truth_events.append(EventTruth(eid, eid, "calibration", 0, source_event_id=eid))
    return (ObservationDataset(tuple(observations), observation_mode="independent"),
            TruthDataset(tuple(truth_events), tuple(contributions)), totals)


def finite(row, *keys):
    """Parse finite signed native diagnostic coordinates and energies."""
    values = [float(row[key]) for key in keys]
    require(all(map(math.isfinite, values)), "Non-finite transport diagnostic")
    return np.asarray(values)


def check_photons(native, run, fates):
    """Check every annihilation and reconcile primary fates with its photons."""
    n = run["requested"]
    photons = defaultdict(list)
    for row in read_rows(native / "annihilation_photons.csv", PHOTON_COLUMNS):
        eid, parent = int(row["source_event_id"]), int(row["parent_id"])
        require(0 <= eid < n and parent > 0 and row["mode"] in ("rest", "flight"),
                "Unknown annihilation parent or mode")
        energy, *direction = finite(row, "energy_mev", "ux", "uy", "uz")
        require(energy > 0 and abs(np.linalg.norm(direction) - 1) <= 1e-9,
                "Invalid annihilation photon")
        photons[eid, parent].append((row["mode"], energy, direction))
    flights = Counter()
    rest_count = 0
    for (eid, _), group in photons.items():
        require(len(group) == 2 and group[0][0] == group[1][0],
                f"Invalid two-photon final state in event {eid}")
        a, b = group
        if a[0] == "rest":
            require(max(abs(v[1] - run["electron_mass_mev"]) for v in group) <= 1e-6
                    and abs(np.dot(a[2], b[2]) + 1) <= 1e-9,
                    f"Rest annihilation kinematics failed in event {eid}")
            rest_count += 1
        else:
            flights[eid] += 1
    for eid, fate in enumerate(fates):
        primary = photons.get((eid, 1), [])
        require((not primary and fate == "escaped") or (primary and primary[0][0] == fate),
                f"Primary fate disagrees with annihilation in event {eid}")
    checked = Counter()
    for row in read_rows(native / "flight_checks.csv", (
        "source_event_id", "kinetic_mev", "energy_residual_mev", "momentum_residual_mev_c",
    )):
        eid = int(row["source_event_id"])
        kinetic, delta_e, delta_p = finite(row, "kinetic_mev", "energy_residual_mev",
                                          "momentum_residual_mev_c")
        require(kinetic > 0 and abs(delta_e) <= 1e-6 and 0 <= delta_p <= 1e-6,
                f"In-flight four-momentum check failed in event {eid}")
        checked[eid] += 1
    require(checked == flights, "In-flight samples disagree with photon records")
    return {"rest_annihilations": rest_count, "flight_annihilations": sum(flights.values())}


def check_transport(native, run, totals):
    """Verify source settings, all-volume energy balance and lineage scoring."""
    n = run["requested"]
    moving = run["mode"] == "moving"
    source = np.zeros((n, 6))
    fates = [None] * n
    max_residual = 0.0
    ledger_sum = np.zeros(5)
    lineage_sum = np.zeros(4)
    fate_volumes = Counter()
    for row in read_rows(native / "diagnostics.csv", EVENT_COLUMNS):
        eid = int(row["source_event_id"])
        require(0 <= eid < n and fates[eid] is None, "Invalid diagnostic event ID")
        position = finite(row, "x_mm", "y_mm", "z_mm")
        direction = finite(row, "ux", "uy", "uz")
        kinetic, = finite(row, "kinetic_mev")
        require(np.all(np.abs(position) <= [38, 500, 500]) and
                abs(kinetic - (2 if moving else 0)) < 1e-12, "Source configuration mismatch")
        if moving:
            require(abs(np.linalg.norm(direction) - 1) < 1e-9, "Invalid primary direction")
        else:
            require(not any(position) and row["fate"] == "rest", "Invalid at-rest source")
        source[eid] = np.r_[position / [38, 500, 500], direction]
        fate = row["fate"]
        require(fate in ("rest", "flight", "escaped") and
                row["end_volume"] in ("World", "Target", "T0:L", "T0:R"), "Invalid primary fate")
        finite(row, "end_x_mm", "end_y_mm", "end_z_mm")
        fates[eid] = fate
        fate_volumes[f"{fate}/{row['end_volume']}"] += 1
        budget = finite(row, "target_mev", "left_mev", "right_mev", "world_mev", "escape_mev")
        lineage = finite(row, "left_ann_mev", "left_other_mev", "right_ann_mev", "right_other_mev")
        require(np.all(budget >= 0) and np.all(lineage >= 0), "Negative energy in ledger")
        for measured in (totals[eid], lineage.reshape(2, 2).sum(axis=1)):
            require(np.allclose(measured, budget[1:3], rtol=1e-11, atol=1e-12),
                    f"Tank score mismatch in event {eid}")
        ledger_sum += budget
        lineage_sum += lineage
        residual = abs(budget.sum() - kinetic - 2 * run["electron_mass_mev"])
        require(residual <= 0.001, f"Energy imbalance in event {eid}: {residual} MeV")
        max_residual = max(max_residual, residual)
    require(None not in fates, "Missing event diagnostics")
    if moving and n >= 1000:
        # Each normalized coordinate and each isotropic direction cosine is U[-1,1].
        require(np.all(np.abs(source.mean(axis=0)) <= 5 / math.sqrt(3 * n)) and
                np.all(np.abs(np.mean(source**2, axis=0) - 1/3) <= 5 * math.sqrt(4/(45*n))),
                "Primary distribution moment check failed")
    return {
        "max_abs_energy_residual_mev": max_residual, "primary_fates": dict(Counter(fates)),
        "fate_volumes": dict(fate_volumes),
        "energy_ledger_mev": dict(zip(("target", "left", "right", "world", "escaped"), ledger_sum)),
        "lineage_deposit_mev": dict(zip(("left_ann", "left_other", "right_ann", "right_other"),
                                        lineage_sum)),
        **check_photons(native, run, fates),
    }


def wilson(k, n):
    """Report a 95 percent binomial interval for independent transport events."""
    ci = binomtest(k, n).proportion_ci(0.95, method="wilson")
    return {"k": k, "n": n, "fraction": k/n, "wilson95": [float(ci.low), float(ci.high)]}


def response_summary(observed, totals, candidates):
    """Count event-level losses and bin the positive two-tank response."""
    n = len(totals)
    left, right = (totals > 0).T
    both = left & right
    classes = {"zero": int(sum(~left & ~right)), "left_only": int(sum(left & ~right)),
               "right_only": int(sum(right & ~left)), "both": int(sum(both))}
    live = sum(len({h.detector_id for h in o.hits}) == 2 for o in observed.observations)
    same_bin, prompt = set(), set()
    for oid, candidate in candidates:
        same_bin.add(oid)
        if candidate.classification == "prompt":
            prompt.add(oid)
    flow = [n, classes["both"], live, len(same_bin), len(prompt)]
    require(sum(classes.values()) == n and flow == sorted(flow, reverse=True),
            "Inconsistent E05 event counts")
    hist, _, _ = np.histogram2d(*totals[both].T, bins=(EDGES_MEV, EDGES_MEV))
    require(int(hist.sum()) == classes["both"], "Tank histogram overflow")
    axes = {}
    for label, energies in (("left_only", totals[left & ~right, 0]),
                            ("right_only", totals[right & ~left, 1])):
        counts, _ = np.histogram(energies, bins=EDGES_MEV)
        require(int(counts.sum()) == classes[label], "Single-tank histogram overflow")
        axes[label] = counts.tolist()
    return {
        "flow": dict(zip(("generated", "both_deposit", "both_in_time", "same_bin", "prompt"), flow)),
        "tank_classes": classes, "prompt": wilson(len(prompt), n),
        "energy_edges_mev": EDGES_MEV.tolist(), "axis_histograms": axes,
        "both_bins": [[int(i), int(j), int(hist[i, j])] for i, j in zip(*hist.nonzero())],
    }
