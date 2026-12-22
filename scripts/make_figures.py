"""Render slide figures from the formal Python and Geant4 experiments.

F3-F7b are 16:9 plates that carry their own title. The figures named after their content
sit inside a slide: they are drawn at their displayed size, so 18 pt is 24 px on the slide.
"""

import argparse
import csv
import hashlib
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib import font_manager
from matplotlib.lines import Line2D
from matplotlib.patches import ConnectionPatch
from matplotlib.ticker import PercentFormatter

from cowan_reines.coincidence import build_candidates, pair_candidates
from cowan_reines.models import Hit, Observation
from cowan_reines.pulse_shape import render_waveform

ROOT = Path(__file__).resolve().parents[1]
BLUE = "#176b9e"
ORANGE = "#c65a19"
TEAL = "#147f72"
INK = "#21334a"
GRAY = "#6e7987"
GRID = "#e0e6ec"
BG = "#ffffff"
BIN_LABELS = ("0–1", "1–2", "2–4", "4–8", "8–16", "16–32", "32+")
BIN_EDGES = (0, 1, 2, 4, 8, 16, 32, None)
WINDOW_US = 8


def set_style(font_family: str | None) -> None:
    """Choose an installed Japanese font, failing rather than dropping glyphs."""
    installed = {f.name for f in font_manager.fontManager.ttflist}
    candidates = (
        (font_family,) if font_family else
        ("Hiragino Sans", "Noto Sans CJK JP", "IPAexGothic", "Yu Gothic")
    )
    font = next((f for f in candidates if f in installed), None)
    if font is None:
        raise RuntimeError("Install a Japanese font or use --font-family")
    plt.rcParams.update({
        "font.family": ["DejaVu Sans", font],
        "font.size": 15,
        "axes.titlesize": 20,
        "axes.titleweight": "bold",
        "axes.labelsize": 15,
        "axes.labelcolor": INK,
        "text.color": INK,
        "xtick.color": INK,
        "ytick.color": INK,
        "axes.edgecolor": GRID,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.grid": True,
        "axes.axisbelow": True,
        "grid.color": GRID,
        "grid.linewidth": 0.8,
        "axes.facecolor": BG,
        "figure.facecolor": BG,
        "legend.frameon": False,
        "legend.fontsize": 13,
        "savefig.facecolor": BG,
        "svg.fonttype": "path",
        "svg.hashsalt": "cowan-reines-formal-v1",
    })


def layout(title: str, subtitle: str, footer: str):
    """Create a consistent widescreen slide asset."""
    fig = plt.figure(figsize=(16, 9))
    fig.text(.05, .955, title, fontsize=27, weight="bold", va="top")
    fig.text(.05, .891, subtitle, fontsize=15, color=GRAY, va="top")
    fig.text(.05, .035, footer, fontsize=12, color=GRAY, va="bottom")
    return fig


def save(fig, output: Path, name: str, dpi: int = 120) -> None:
    """Save a slide-ready PNG and a portable path-based SVG."""
    output.mkdir(parents=True, exist_ok=True)
    fig.savefig(output / f"{name}.png", dpi=dpi)
    svg = output / f"{name}.svg"
    fig.savefig(svg, metadata={"Date": None})
    # Matplotlib emits trailing spaces in multiline path data.
    # Retain the line separators while normalizing generated whitespace.
    svg.write_text(
        "\n".join(line.rstrip() for line in svg.read_text(encoding="utf-8").splitlines())
        + "\n",
        encoding="utf-8",
    )
    plt.close(fig)
    print(f"Saved {name}.png / .svg")


def figure_f3(output: Path) -> None:
    """Draw the schematic waveform and a separate observation-only selection."""
    obs = Observation(0, 8, (
        Hit(0, 1, "T0:L", 0.3), Hit(1, 1, "T0:R", 0.4),
        Hit(2, 2.5, "T0:L", 0.7),
        Hit(3, 4, "T0:L", 2), Hit(4, 4, "T0:R", 3),
    ))
    candidates = build_candidates(
        obs.hits, duration_us=obs.duration_us, triad_ids=("T0",),
    )
    windows = (2, 4)
    pairs = [pair_candidates(candidates, window_us=w) for w in windows]
    if (len(candidates), tuple(map(len, pairs))) != (2, (0, 1)):
        raise RuntimeError("Unexpected schematic selection")
    prompt, delayed = sorted(candidates, key=lambda c: c.time_us)
    fig = layout(
        "F3  二槽の同時信号と、遅延同時計測",
        "Python 理想モデルの手製模式例  |  波形は説明用・選別器の入力ではない",
        "表示モデル：立上り 0.1 µs、減衰 0.2 µs  ｜  時刻・エネルギー条件で候補化  ｜  実測波形ではない",
    )
    gs = fig.add_gridspec(3, 1, left=.11, right=.95, top=.82, bottom=.13,
                          hspace=.21, height_ratios=[1, 1, 1.3])
    times = np.arange(0, obs.duration_us, .01)
    for i, detector in enumerate(("T0:L", "T0:R")):
        ax = fig.add_subplot(gs[i])
        ax.plot(times, render_waveform(obs, times, detector_id=detector),
                color=BLUE, lw=2.6)
        for t, color in ((prompt.time_us, BLUE), (delayed.time_us, ORANGE)):
            ax.axvline(t, color=color, ls=":", lw=1.7)
        ax.set_xlim(0, 8)
        ax.set_ylim(0, 3.35)
        ax.set_yticks([0, 1, 2, 3])
        ax.set_ylabel(("左槽" if i == 0 else "右槽") + "\n振幅 (a.u.)")
        ax.tick_params(labelbottom=False)
        if i == 0:
            ax.annotate("即発候補", (1.05, .35), xytext=(.2, 2.2),
                        arrowprops={"arrowstyle": "->", "color": BLUE}, color=BLUE)
            ax.annotate("片槽だけの孤立ヒット\n→ 候補にならない", (2.6, .7),
                        xytext=(1.5, 1.8), arrowprops={"arrowstyle": "->", "color": GRAY},
                        color=GRAY)
            ax.annotate("遅延候補", (4.1, 2), xytext=(4.65, 2.5),
                        arrowprops={"arrowstyle": "->", "color": ORANGE}, color=ORANGE)
    ax = fig.add_subplot(gs[2])
    ax.grid(axis="x")
    ax.axvline(prompt.time_us, color=BLUE, ls=":", lw=2)
    ax.axvline(delayed.time_us, color=ORANGE, ls=":", lw=2)
    for y, window, selected in zip((1, 0), windows, pairs, strict=True):
        ax.hlines(y, prompt.time_us, prompt.time_us + window,
                  color=TEAL if selected else GRAY, lw=5)
        ax.scatter([prompt.time_us], [y], facecolors=BG, edgecolors=BLUE,
                   linewidth=2, s=100, zorder=4)
        ax.scatter([prompt.time_us + window], [y],
                   color=TEAL if selected else GRAY, s=85, zorder=4)
        ax.scatter([delayed.time_us], [y], marker="D",
                   facecolors=ORANGE if selected else BG, edgecolors=ORANGE,
                   linewidth=2, s=95, zorder=5)
        ax.text(5.35, y, "受理" if selected else "不受理", va="center",
                weight="bold", color=TEAL if selected else GRAY)
    ax.set_yticks([1, 0], ["W = 2 µs", "W = 4 µs"])
    ax.set_ylim(-.45, 1.5)
    ax.set_xlim(0, 8)
    ax.set_xticks(range(9))
    ax.set_xlabel("離散ヒットの記録時刻 (µs)   ｜   Δt = 3 µs   ｜   0 < Δt ≤ W")
    save(fig, output, "F3_waveform_and_windows")


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def pool_histogram(results: Path, run_ids: list[str], name: str,
                   selection_id: str = "") -> tuple[np.ndarray, int]:
    """Pool matching histogram counts, validating edges and denominators."""
    pooled = np.zeros(len(BIN_LABELS), dtype=np.int64)
    total = 0
    for run_id in run_ids:
        with (results / run_id / "histograms.csv").open(encoding="utf-8", newline="") as f:
            rows = [r for r in csv.DictReader(f)
                    if r["distribution"] == name and r["selection_id"] == selection_id]
        edges = tuple(float(r["bin_left_us"]) for r in rows) + (None,)
        rights = tuple(float(r["bin_right_us"]) if r["bin_right_us"] else None for r in rows)
        counts = np.array([int(r["count"]) for r in rows], dtype=np.int64)
        if edges != BIN_EDGES or rights != BIN_EDGES[1:]:
            raise ValueError(f"Unexpected histogram bins: {run_id}/{name}")
        n = int(counts.sum())
        if any(int(r["total_count"]) != n for r in rows):
            raise ValueError(f"Histogram denominator mismatch: {run_id}/{name}")
        pooled += counts
        total += n
    if total == 0:
        raise ValueError(f"Undefined relative frequency: {name}")
    return pooled / total, total


def figure_f4(output, results, experiments, batch):
    """Contrast uncensored, truncated, and competing delay distributions."""
    x = np.arange(len(BIN_LABELS))
    fig = layout(
        "F4  遅延時間分布は、選別によってどう変わる？",
        "Python 理想モデル  |  τ = 4 µs  |  E03・E04 は W = 8 µs  |  3 seed 合計",
        f"{batch}  ｜  各色の全標本で正規化（ビン別割合、密度・真偽比ではない）  ｜  32+ はオーバーフロー",
    )
    axes = fig.subplots(3, 1, sharex=True)
    fig.subplots_adjust(left=.10, right=.95, top=.82, bottom=.13, hspace=.38)
    p, n = pool_histogram(results, experiments["E01"]["run_ids"], "generated_delay")
    edge = np.array([0, 1, 2, 4, 8, 16, 32, np.inf])
    theory = np.exp(-edge[:-1] / 4) - np.exp(-edge[1:] / 4)
    axes[0].bar(x - .18, p, .36, color=BLUE, label=f"生成遅延 D  (n={n:,})")
    axes[0].bar(x + .18, theory, .36, color="none", edgecolor=INK,
                linewidth=1.6, hatch="//", label="指数分布の理論")
    axes[0].set_title("E01  生成段階：観測端・選別の影響なし", loc="left", fontsize=17)
    p, n = pool_histogram(results, experiments["E03"]["run_ids"],
                          "accepted_true", f"w{WINDOW_US}")
    trunc = np.maximum(0, np.exp(-edge[:-1] / 4)
                       - np.exp(-np.minimum(edge[1:], WINDOW_US) / 4))
    trunc /= -np.expm1(-WINDOW_US / 4)
    axes[1].bar(x - .18, p, .36, color=BLUE, label=f"真の受理 Δt  (n={n:,})")
    axes[1].bar(x + .18, trunc, .36, color="none", edgecolor=INK,
                linewidth=1.6, hatch="//", label="窓で条件付けた理論")
    axes[1].set_title("E03  信号のみ：独立観測 100,000 件 × 3・窓打ち切り", loc="left", fontsize=17)
    true, nt = pool_histogram(results, experiments["E04"]["run_ids"],
                              "accepted_true", f"w{WINDOW_US}")
    false, nf = pool_histogram(results, experiments["E04"]["run_ids"],
                               "accepted_false", f"w{WINDOW_US}")
    axes[2].bar(x - .18, true, .36, color=BLUE, label=f"真ペア  (n={nt:,})")
    axes[2].bar(x + .18, false, .36, color=ORANGE, hatch="//", label=f"誤ペア  (n={nf:,})")
    axes[2].set_title("E04  混在：信号 100 Hz・合成背景 各 2,000 Hz・100 s × 3", loc="left", fontsize=17)
    for ax in axes:
        ax.set_ylim(0, .55)
        ax.set_yticks([0, .25, .5])
        ax.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
        ax.set_ylabel("割合")
        ax.legend(loc="upper right", ncol=2, fontsize=12)
        ax.grid(axis="y")
    axes[-1].set_xticks(x, BIN_LABELS)
    axes[-1].set_xlabel("遅延時間の区間 (µs、左閉右開)")
    save(fig, output, "F4_delay_distributions")


def window_axis(ax, windows):
    ax.set_xscale("log", base=2)
    ax.set_xticks(windows, [str(w) for w in windows])
    ax.set_xlim(.85, 38)
    ax.set_xlabel("時間窓 W (µs)")
    ax.grid(axis="both")


def figure_f5(output, experiments, windows, batch):
    """Compare E02 counts and E03 acceptance with their distinct references."""
    fig = layout(
        "F5  時間窓の基本性質を独立に検証",
        "Python 理想モデル  |  τ = 4 µs  |  seed 42 / 43 / 44、3 試行合計",
        f"{batch}  ｜  E02 の帯は理論 X の ±4 SD（工学的許容差）  ｜  E03 は中央 99.875% 二項予測範囲",
    )
    ax, bx = fig.subplots(1, 2)
    fig.subplots_adjust(left=.085, right=.955, top=.77, bottom=.16, wspace=.28)
    e2 = experiments["E02"]["windows"]
    expected = np.array([w["reference"]["expected_eligible_pairs"] for w in e2])
    bounds = np.array([w["reference"]["eligible_count_4sd_bounds"] for w in e2])
    ax.fill_between(windows, bounds[:, 0], bounds[:, 1], color=BLUE, alpha=.13)
    ax.plot(windows, expected, "--", color=INK, lw=2, label="全適格対 X の理論")
    ax.plot(windows, [w["counts"]["eligible_pairs"] for w in e2],
            "o-", color=BLUE, lw=2, ms=8, label="全適格対 X（実行）")
    ax.plot(windows, [w["counts"]["accepted_pairs"] for w in e2],
            "^", mfc="none", mec=ORANGE, color=ORANGE, mew=2, ms=12,
            label="一対一受理 K（実行）")
    ax.set_title("E02  背景だけ：偶発ペア数", loc="left")
    ax.text(.02, .99, "各 200 Hz / 1,000 s × 3", transform=ax.transAxes,
            va="top", color=GRAY, fontsize=14)
    ax.set_ylabel("3 試行のペア数 (件)")
    ax.set_ylim(bottom=0)
    ax.legend(loc="center left")
    e3 = experiments["E03"]["windows"]
    p = np.array([w["reference"]["probability"] for w in e3])
    bounds = np.array([w["reference"]["prediction_count"] for w in e3])
    n = np.array([w["counts"]["generated_signal_events"] for w in e3])
    bx.fill_between(windows, bounds[:, 0] / n, bounds[:, 1] / n,
                    color=BLUE, alpha=.20)
    bx.plot(windows, p, "--", color=INK, lw=2.5, label="理論 1 − exp(−W/τ)")
    bx.plot(windows, [w["metrics"]["true_acceptance"]["value"] for w in e3],
            "o", color=BLUE, ms=9, label="真の受理率（実行）")
    bx.set_title("E03  信号だけ：真の受理率", loc="left")
    bx.text(.02, .99, "独立観測 100,000 件 × 3", transform=bx.transAxes,
            va="top", color=GRAY, fontsize=14)
    bx.set_ylabel("真の受理率")
    bx.set_ylim(0, 1.08)
    bx.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    bx.legend(loc="lower right")
    for panel in (ax, bx):
        window_axis(panel, windows)
    save(fig, output, "F5_reference_checks")


def figure_f6(output, results, experiment, windows, batch):
    """Show the three seeds and their sample standard deviations separately."""
    trials = [read_json(results / r / "summary.json") for r in experiment["run_ids"]]
    wins = experiment["windows"]
    fig = layout(
        "F6  窓を広げる利点と、誤ペアの増加",
        "Python 混在モデル E04  |  信号 100 Hz、合成背景 各 2,000 Hz  |  100 s × 3 seed、τ = 4 µs",
        f"{batch}  ｜  seed 別の点は横に微小オフセット  ｜  濃い点・エラーバー = seed 平均 ± 標本 SD（信頼区間ではない）",
    )
    axes = fig.subplots(1, 3)
    fig.subplots_adjust(left=.075, right=.96, top=.74, bottom=.16, wspace=.32)
    specs = (
        ("真の受理率", "true_acceptance", BLUE, True),
        ("純度", "purity", TEAL, True),
        ("誤ペア数 / 100 s", "false_pairs", ORANGE, False),
    )
    for ax, (title, key, color, is_ratio) in zip(axes, specs, strict=True):
        for trial, marker, shift, seed in zip(
            trials, ("o", "s", "^"), (-.075, 0, .075), (42, 43, 44), strict=True,
        ):
            y = [s["metrics"][key]["value"] if is_ratio else s["counts"][key]
                 for s in trial["selections"]]
            ax.plot(np.asarray(windows) * 2**shift, y, marker=marker, color=GRAY,
                    alpha=.65, lw=1, ms=6, mfc=BG, mew=1.2, label=f"seed {seed}")
        stats = [w["metrics"][key] if is_ratio else
                 w["count_seed_spread"][key] for w in wins]
        means = [s["mean"] for s in stats]
        sd = [s["sample_sd"] for s in stats]
        ax.errorbar(windows, means, yerr=sd, color=color, lw=2.5,
                    marker="o", ms=7, capsize=4, zorder=5, label="平均 ± SD")
        ax.set_title(title, color=color, loc="left")
        ax.set_ylabel("割合" if is_ratio else "件数")
        if is_ratio:
            ax.set_ylim(0, 1.05)
            ax.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
        else:
            ax.set_ylim(bottom=0)
        window_axis(ax, windows)
    handles, labels = axes[0].get_legend_handles_labels()
    # The three panels use different colors for the same statistic.
    handles[-1] = Line2D([], [], color=INK, lw=2.5, marker="o", ms=7)
    labels[-1] = "平均 ± SD（各パネル色）"
    fig.legend(handles, labels, loc="upper right", bbox_to_anchor=(.96, .86),
               ncol=4, fontsize=13)
    save(fig, output, "F6_mixed_tradeoff")


def figure_e05(output, data):
    """Show the detector scale, all-event response and event-level acceptance."""
    from matplotlib.colors import LogNorm
    from matplotlib.patches import Rectangle

    trials = data["runs"]
    if [t["seed"] for t in trials] != [10501, 10502, 10503]:
        raise ValueError("Expected the three E05 formal seeds")
    stats, flow = data["prompt"], data["flow"]
    n, k = stats["n"], stats["k"]
    if n != 30000 or k != flow["prompt"] or sum(data["tank_classes"].values()) != n:
        raise ValueError("Inconsistent formal E05 counts")
    lo, hi = stats["wilson95"]
    fig = layout("F7  陽電子から両槽の即発候補ができるまで",
                 f"Geant4 11.4.3  |  標的内で一様・等方的に生成した 2 MeV の陽電子 {n:,} 件",
                 f"{data['batch_id']}  ｜  槽への付与を観測量の代理とする  ｜  区間は乱数標本の統計的不確かさ")
    geom = data["geometry"]
    target, tank = geom["target_thickness_mm"], geom["tank_thickness_mm"]
    ax = fig.add_axes([.06, .60, .37, .18])
    ax.set_title("簡略検出器の断面（模式図）", loc="left", fontsize=17)
    for start, width, color, label in [
        (-tank-target/2, tank, BLUE, "左槽"), (-target/2, target, ORANGE, ""),
        (target/2, tank, TEAL, "右槽"),
    ]:
        ax.add_patch(Rectangle((start, 0), width, 1, color=color))
        ax.text(start + width/2, .5, label, ha="center", va="center", color="white")
    ax.set_xlim(-tank-target/2, tank+target/2)
    ax.set_ylim(-.3, 1.2)
    ax.axis("off")
    ax.text(.5, -.10, f"検出槽 {tank} mm  ／  水溶液標的 {target} mm  ／  検出槽 {tank} mm",
            transform=ax.transAxes, ha="center", fontsize=13)

    fig.text(.06, .47, f"即発候補あり   {k:,} / {n:,} 件", fontsize=21, weight="bold")
    fig.text(.06, .40, f"{100*stats['fraction']:.2f}%    （95% 区間  {100*lo:.2f}–{100*hi:.2f}%）", color=TEAL)
    for i, (label, key) in enumerate([("両槽に付与", "both_deposit"),
                                      ("両槽で区間内に付与", "both_in_time"),
                                      ("左右が同じビン", "same_bin"),
                                      ("各槽 0.15〜0.50 MeV", "prompt")]):
        fig.text(.065, .33-i*.055, label, fontsize=14)
        fig.text(.40, .33-i*.055, f"{flow[key]:,} 件", ha="right", fontsize=14)
    edges = np.asarray(data["energy_edges_mev"])
    # Reserve one extra cell on each axis for exactly zero energy.
    counts = np.zeros((len(edges), len(edges)), dtype=int)
    counts[0, 0] = data["tank_classes"]["zero"]
    counts[1:, 0] = data["axis_histograms"]["left_only"]
    counts[0, 1:] = data["axis_histograms"]["right_only"]
    for i, j, count in data["both_bins"]:
        counts[i+1, j+1] = count
    if counts.sum() != n:
        raise ValueError("Incomplete E05 energy histogram")
    hist_ax = fig.add_axes([.52, .24, .39, .55])
    mesh_edges = np.r_[-edges[1], edges]
    mesh = hist_ax.pcolormesh(mesh_edges, mesh_edges, np.ma.masked_equal(counts.T, 0),
                              norm=LogNorm(vmin=1, vmax=counts.max()), cmap="viridis",
                              rasterized=True)
    hist_ax.axvline(0, color=GRAY, lw=0.8)
    hist_ax.axhline(0, color=GRAY, lw=0.8)
    hist_ax.set_title("イベントごとの全付与（両槽）", fontsize=17, loc="left")
    hist_ax.set_xlabel("左槽の付与エネルギー [MeV]")
    hist_ax.set_ylabel("右槽の付与エネルギー [MeV]")
    hist_ax.grid(False)
    fig.colorbar(mesh, cax=fig.add_axes([.925, .24, .014, .55]), label="件数 / ビン")
    c = data["tank_classes"]
    fig.text(.52, .12, f"ゼロ専用ビン   左のみ {c['left_only']:,} 件   右のみ {c['right_only']:,} 件   両方ゼロ {c['zero']:,} 件", fontsize=13)
    save(fig, output, "F7_positron_response")


def figure_e06(output, data):
    """Show the distribution of capture times and the capture-photon response."""
    n = data["generated"]
    groups = data["tank_counts"]
    if sum(sum(group.values()) for group in groups.values()) != n:
        raise ValueError("E06 tank classes do not cover all generated neutrons")
    upper = min(1, max(sum(group.values()) for group in groups.values()) / n + .08)
    energy = data["runs"][0]["conditions"]["energy_keV"]
    fig = layout("中性子はいつ捕獲され、どの槽にエネルギーを渡すか",
                 f"Geant4 11.4.3  ｜  標的内で一様・等方的に発生させた {energy:g} keV の中性子 {n:,} 件",
                 "簡略検出器のシミュレーション  ｜  捕獲時刻は輸送の真値  ｜  槽への付与は閾値なし")
    timing = fig.add_axes([.10, .22, .40, .52])
    timing.set_title("捕獲時刻の累積分布", loc="left", fontsize=17, pad=14)
    edges = data["capture_time_edges_us"]
    for category, label, color in [
        ("cadmium", "Cd 捕獲", BLUE),
        ("other", "その他の捕獲", ORANGE),
    ]:
        distribution = data["capture_timing"][category]
        if sum(distribution["bins"]) + distribution["overflow"] != sum(groups[category].values()):
            raise ValueError("E06 timing histogram does not match the capture count")
        timing.step(edges[1:], np.cumsum(distribution["bins"]) / n, where="post",
                    label=label, color=color, lw=3)
    timing.set(xscale="log", xlim=(edges[1], edges[-1]), ylim=(0, upper),
               xlabel="生成から捕獲まで [µs]", ylabel="全生成に占める割合")
    timing.set_xticks([.5, 1, 4, 16, 64, 256, 1024], ["0.5", "1", "4", "16", "64", "256", "1,024"])
    timing.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    timing.legend(loc="upper left")

    response = fig.add_axes([.66, .22, .27, .52])
    response.set_title("捕獲ガンマ線による槽への付与", loc="left", fontsize=17, pad=14)
    categories = ("uncaptured", "other", "cadmium")
    no_deposits = np.array([groups[key]["none"] for key in categories])
    one_tank = np.array([groups[key]["left"] + groups[key]["right"] for key in categories])
    both_tanks = np.array([groups[key]["both"] for key in categories])
    response.barh(categories, no_deposits / n, color="#c7d1da", label="付与ゼロ")
    response.barh(categories, one_tank / n, left=no_deposits / n, color="#74628c", label="片槽のみ")
    response.barh(categories, both_tanks / n, left=(no_deposits + one_tank) / n,
                  color=TEAL, label="両槽")
    response.set_yticks(range(len(categories)), ["未捕獲", "その他の捕獲", "Cd 捕獲"])
    response.set(xlim=(0, upper), xlabel="全生成に占める割合")
    response.xaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    response.yaxis.grid(False)
    response.legend(loc="lower center", ncol=3, bbox_to_anchor=(.5, -.26), fontsize=11)
    save(fig, output, "F7b_neutron_capture")


def slide_figure(width: int, height: int):
    """Create a figure measured in slide pixels (96 px per inch)."""
    plt.rcParams.update({"font.size": 18, "axes.labelsize": 18, "axes.titlesize": 19,
                         "xtick.labelsize": 18, "ytick.labelsize": 18})
    return plt.figure(figsize=(width / 96, height / 96))


def local_observation(candidates: list[dict], origin_us: float, duration_us: float) -> Observation:
    """Rebuild the observed hits of a short stretch on its own clock."""
    hits = []
    for c in candidates:
        time_us = c["time_us"] - origin_us
        hits += [Hit(c["left_hit_id"], time_us, "T0:L", c["energy_left_mev"]),
                 Hit(c["right_hit_id"], time_us, "T0:R", c["energy_right_mev"])]
    return Observation(0, duration_us, tuple(hits))


def summed_waveform(obs: Observation, step_us: float = .02):
    """Render the illustrative pulses of both tanks added together."""
    times = np.arange(0, obs.duration_us, step_us)
    return times, sum(render_waveform(obs, times, detector_id=d) for d in ("T0:L", "T0:R"))


def energy(candidate: dict) -> float:
    """Return the energy of both tanks."""
    return candidate["energy_left_mev"] + candidate["energy_right_mev"]


def mark(ax, x, y, stage, size=10, **kwargs):
    """Mark a candidate: a blue circle for prompt, an orange diamond for delayed."""
    marker, color = ("o", BLUE) if stage == "prompt" else ("D", ORANGE)
    ax.plot([x], [y], marker, color=color, ms=size if stage == "prompt" else size * .85,
            clip_on=False, zorder=6, **kwargs)


def figure_record(output: Path, example: dict) -> None:
    """Show 2 ms of the mixed record, then zoom into a false and a true pair."""
    start, window = example["start_us"], example["window_us"]
    by_id = {c["left_hit_id"]: c for c in example["candidates"]}
    fig = slide_figure(1152, 360)
    top = fig.add_axes([.062, .65, .885, .265])
    for c in example["candidates"]:
        x = c["time_us"] - start
        top.plot([x, x], [0, energy(c)], color=INK, lw=2)
        mark(top, x, energy(c), c["stage"], 9)
    top.set(xlim=(0, example["duration_us"]), ylim=(0, 7.4), yticks=[0, 3, 6])
    top.set_xticks([0, 1000, 2000], ["0", "1,000", "2,000 µs"])
    top.grid(False)
    top.set_ylabel("MeV")
    lead, span = 3, 15
    pairs = sorted(example["pairs"], key=lambda p: by_id[p["prompt"]]["time_us"])
    for i, (pair, letter) in enumerate(zip(pairs, "AB", strict=True)):
        prompt, delayed = by_id[pair["prompt"]], by_id[pair["delayed"]]
        origin = prompt["time_us"] - lead
        near = [c for c in example["candidates"] if origin <= c["time_us"] < origin + span]
        obs = local_observation(near, origin, span)
        found = pair_candidates(build_candidates(obs.hits, duration_us=span, triad_ids=("T0",)),
                                window_us=window)
        if [(p.prompt_candidate_id[0], p.delayed_candidate_id[0]) for p in found] != [(pair["prompt"], pair["delayed"])]:
            raise RuntimeError("The selector does not reproduce the stored pair")
        ax = fig.add_axes([.062 + .48 * i, .125, .42, .30])
        times, wave = summed_waveform(obs)
        ax.axvspan(0, window, color=TEAL, alpha=.13, lw=0)
        ax.plot(times - lead, wave, color=INK, lw=2.2)
        delta = delayed["time_us"] - prompt["time_us"]
        mark(ax, .1, energy(prompt) + .9, "prompt")
        mark(ax, delta + .1, energy(delayed) + .9, "delayed")
        ax.annotate("", (delta, 2.6), (0, 2.6), arrowprops={"arrowstyle": "<->", "color": INK, "lw": 1.8})
        ax.text(delta / 2, 2.9, f"Δt = {delta:.1f} µs", ha="center", va="bottom", fontsize=18)
        ax.text(.2, 7.1, f"窓 W = {window} µs", va="top", color=TEAL, weight="bold", fontsize=17)
        ax.set(xlim=(-lead, span - lead), ylim=(0, 7.4), yticks=[0, 3, 6])
        ax.set_xticks([0, 4, 8, 12], ["0", "4", "8", "12 µs"])
        ax.grid(False)
        label = top.text(prompt["time_us"] - start, 7.5, letter, ha="center", va="bottom",
                         fontsize=20, weight="bold", color=INK)
        label.set_clip_on(False)
        ax.text(-lead + .25, 6.9, letter, va="top", fontsize=23, weight="bold")
        for corner in (0, 1):
            fig.add_artist(ConnectionPatch(
                (prompt["time_us"] - start + delta / 2, 0), (corner, 1.02),
                coordsA=top.transData, coordsB=ax.transAxes, color=GRAY, lw=1.1, ls=(0, (4, 4)), zorder=0))
    save(fig, output, "record_and_pairs", 192)


def aligned_rows(ax, example: dict, windows=(8, 16, 32)) -> None:
    """Stack waveforms with every prompt at zero and shade the nested windows."""
    span, rows = example["span_us"], example["rows"]
    lead, height = 1.5, 7.5
    partners = []
    for i, row in enumerate(rows):
        origin = row["candidates"][0]["time_us"]
        obs = local_observation(row["candidates"], origin - lead, span + lead)
        if origin < lead:
            # Independent E03 intervals start at their prompt: draw it after the same lead.
            obs = local_observation([{**c, "time_us": c["time_us"] + lead} for c in row["candidates"]],
                                    origin, span + lead)
        times, wave = summed_waveform(obs)
        base = len(rows) - 1 - i
        ax.plot(times - lead, base + wave / height, color=INK, lw=1.6, zorder=4)
        mark(ax, 0, base, "prompt", 8)
        for c in row["candidates"][1:]:
            mark(ax, c["time_us"] - origin, base, c["stage"], 8)
        partners.append(min(c["time_us"] - origin for c in row["candidates"] if c["stage"] == "delayed"))
    previous = 0
    for window, alpha in zip(windows, (.30, .17, .08), strict=True):
        ax.axvspan(previous, window, color=TEAL, alpha=alpha, lw=0)
        ax.axvline(window, color=TEAL, lw=1.6)
        count = sum(delta <= window for delta in partners)
        ax.text(window, len(rows) + .12, f"W = {window}\n{count} 組", ha="center", va="bottom",
                color=TEAL, weight="bold", linespacing=1.15)
        previous = window
    ax.set(xlim=(-lead, span + .6), ylim=(-.35, len(rows)), yticks=[])
    ax.set_xticks(range(0, span + 1, 8))
    ax.set_xlabel("即発からの時間 (µs)")
    ax.grid(False)
    ax.spines["left"].set_visible(False)


def window_panels(output: Path, name: str, example: dict, title: str, ylabel: str):
    """Lay out aligned waveforms next to a result that shares the same time scale."""
    fig = slide_figure(1152, 364)
    left = fig.add_axes([.012, .205, .455, .615])
    aligned_rows(left, example)
    right = fig.add_axes([.595, .205, .385, .615])
    right.set_xlim(0, 34)
    right.set_xticks(range(0, 33, 8))
    right.set_xlabel("窓幅 W (µs)")
    right.set_ylabel(ylabel)
    fig.text(.595, .955, title, va="top", weight="bold", fontsize=19)
    return fig, right


def figure_background(output: Path, example: dict, experiment: dict) -> None:
    """Pair unrelated background candidates by chance (E02)."""
    fig, ax = window_panels(output, "background_pairs", example, "FP は窓に比例して増え続ける", "ペアの数 (組)")
    wins = experiment["windows"]
    windows = [w["window_us"] for w in wins]
    counts = [w["counts"]["eligible_pairs"] for w in wins]
    expected = [w["reference"]["expected_eligible_pairs"] for w in wins]
    ax.plot([0, *windows], [0, *expected], "--", color=GRAY, lw=2.2, label="理論")
    ax.plot(windows, counts, "o", color=BLUE, ms=10, label="数値実験")
    for window, count in zip(windows, counts, strict=True):
        if window >= 8:
            ax.annotate(f"{count:,}", (window, count), xytext=(-9, 6), textcoords="offset points",
                        ha="right", weight="bold", color=BLUE)
    ax.set_ylim(0, 4400)
    ax.set_yticks([0, 1000, 2000, 3000, 4000], ["0", "1,000", "2,000", "3,000", "4,000"])
    ax.legend(loc="lower right", fontsize=17)
    save(fig, output, "background_pairs", 192)


def figure_signal(output: Path, example: dict, experiment: dict, tau: float) -> None:
    """Collect delayed signals as the window grows, without background (E03)."""
    fig, ax = window_panels(output, "signal_pairs", example, "FN が減り、受理率は頭打ちに", "真の受理率")
    wins = experiment["windows"]
    if {w["counts"]["generated_signal_events"] for w in wins} != {300000}:
        raise ValueError("Unexpected E03 sample size")
    windows = [w["window_us"] for w in wins]
    rates = [w["metrics"]["true_acceptance"]["value"] for w in wins]
    grid = np.linspace(0, 34, 341)
    ax.plot(grid, 1 - np.exp(-grid / tau), "--", color=GRAY, lw=2.2, label="理論")
    ax.plot(windows, rates, "o", color=BLUE, ms=10, label="数値実験")
    for window, rate in zip(windows, rates, strict=True):
        if window >= 8:
            # One decimal would round the last point up to 100 percent.
            digits = 2 if rate > .999 else 1
            ax.annotate(f"{100 * rate:.{digits}f}%", (window, rate), xytext=(12 if window == 8 else 0, -11),
                        textcoords="offset points", ha={8: "left", 32: "right"}.get(window, "center"),
                        va="top", weight="bold", color=BLUE)
    ax.set_ylim(0, 1.08)
    ax.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    ax.legend(loc="lower right", fontsize=17)
    save(fig, output, "signal_pairs", 192)


def figure_tradeoff(output: Path, experiment: dict) -> None:
    """Plot acceptance (recall) and purity (precision), and mark the best F1 (E04)."""
    wins = experiment["windows"]
    windows = [w["window_us"] for w in wins]
    recall, precision = ([w["metrics"][key]["value"] for w in wins] for key in ("true_acceptance", "purity"))
    f1 = [2 * r * p / (r + p) for r, p in zip(recall, precision, strict=True)]
    best = windows[f1.index(max(f1))]
    fig = slide_figure(640, 424)
    ax = fig.add_axes([.14, .155, .84, .815])
    ax.axvspan(16, 32, color=ORANGE, alpha=.10, lw=0)
    ax.text(24, .06, "受理率は頭打ち\n純度だけ下がる", ha="center", va="bottom", color=ORANGE, weight="bold")
    ax.axvline(best, color=INK, ls=":", lw=2.2, zorder=0)
    ax.text(best + .5, .06, f"F1 最大\n({max(f1):.2f})", ha="left", va="bottom", weight="bold")
    for values, name, marker, color, labels in (
        (recall, "受理率 (Recall)", "o", BLUE, {8: (-4, 12), 16: (0, 12), 32: (2, 12)}),
        (precision, "純度 (Precision)", "s", TEAL, {8: (8, 5), 16: (0, 12), 32: (2, 12)}),
    ):
        ax.plot(windows, values, marker=marker, color=color, lw=3, ms=10)
        for window, offset in labels.items():
            value = values[windows.index(window)]
            ax.annotate(f"{100 * value:.1f}%", (window, value), xytext=offset, textcoords="offset points",
                        ha={8: "right" if values is recall else "left"}.get(window, "center"),
                        weight="bold", color=color)
        ax.text(24, .86 if values is recall else .385, name, color=color, weight="bold",
                ha="center", va="center")
    ax.set(xlim=(0, 35), ylim=(0, 1.1), xlabel="窓幅 W (µs)")
    ax.set_xticks([1, 4, 8, 16, 32])
    ax.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    save(fig, output, "tradeoff", 192)


def figure_stolen(output: Path, example: dict) -> None:
    """Show a real case where a wider window breaks a true pair (E04)."""
    thief, prompt, delayed = example["candidates"]
    if [(c["stage"], c["origin"]) for c in example["candidates"]] != [
            ("prompt", "background"), ("prompt", "signal"), ("delayed", "signal")]:
        raise ValueError("Unexpected order of the stolen-pair example")
    narrow, wide = example["windows_us"]
    lead, span = 4, 44
    origin = thief["time_us"]
    obs = local_observation(example["candidates"], origin - lead, span)
    candidates = build_candidates(obs.hits, duration_us=span, triad_ids=("T0",))
    for window, first in ((narrow, prompt), (wide, thief)):
        found = [(p.prompt_candidate_id[0], p.delayed_candidate_id[0]) for p in pair_candidates(candidates, window_us=window)]
        if found != [(first["left_hit_id"], delayed["left_hit_id"])]:
            raise RuntimeError("The selector does not reproduce the stolen pair")
    at_prompt, at_delayed = prompt["time_us"] - origin, delayed["time_us"] - origin
    fig = slide_figure(1152, 290)
    ax = fig.add_axes([.135, .58, .585, .40])
    times, wave = summed_waveform(obs)
    ax.plot(times - lead, wave, color=INK, lw=2.2)
    ax.set(xlim=(-lead, span - lead), ylim=(0, 6.2))
    ax.axis("off")
    ax.axhline(0, color=INK, lw=1.2)
    for x, c, text, color in ((0, thief, "背景の即発", GRAY), (at_prompt, prompt, "真の即発", BLUE),
                              (at_delayed, delayed, "真の遅延", ORANGE)):
        shift = {"真の即発": -.6, "真の遅延": .8}.get(text, 0)
        ha = {"真の即発": "right", "真の遅延": "left"}.get(text, "center")
        size = "小さいパルス" if c["stage"] == "prompt" else "大きいパルス"
        ax.text(x + shift, 3.9, text, color=color, weight="bold", ha=ha)
        ax.text(x + shift, 2.15, size, color=GRAY, ha=ha, fontsize=16.5)
    lanes = fig.add_axes([.135, .15, .585, .43], sharex=ax)
    lanes.set_ylim(-.55, 3.55)
    for x in (0, at_prompt, at_delayed):
        lanes.axvline(x, color=GRAY, ls=":", lw=1.6, zorder=0)
    for y, window in ((2.4, narrow), (.35, wide)):
        fig.text(.005, .15 + .43 * (y + .55 + .28) / 4.1, f"W = {window} µs", va="center", weight="bold")
        hit = prompt if window == narrow else thief
        color = TEAL if window == narrow else ORANGE
        for x, c, row in ((0, thief, y + .55), (at_prompt, prompt, y)):
            end = min(x + window, span - lead)
            owner = c is hit
            lanes.plot([x, end], [row, row], color=color if owner else "#b9c1ca", lw=9 if owner else 6,
                       solid_capstyle="butt", zorder=2)
            lanes.plot([x], [row], "o", color=BLUE if c is prompt else GRAY, ms=11, zorder=5)
            if owner:
                lanes.plot([at_delayed], [row], "D", color=ORANGE, mec=BG, mew=1.5, ms=11, zorder=6)
    fig.text(.74, .15 + .43 * 3.23 / 4.1, "→ 真のペア", va="center", color=TEAL, weight="bold")
    fig.text(.74, .15 + .43 * 1.18 / 4.1, "→ 偶発のペア（横取り）", va="center", color=ORANGE, weight="bold")
    lanes.set_yticks([])
    lanes.grid(False)
    lanes.spines["left"].set_visible(False)
    lanes.set_xticks([0, at_prompt, at_delayed], ["0", f"{at_prompt:.1f}", f"{at_delayed:.1f} µs"])
    for label, ha in zip(lanes.get_xticklabels(), ("center", "right", "left"), strict=True):
        label.set_ha(ha)
    save(fig, output, "stolen_pair", 192)


def figure_positron(output: Path, data: dict) -> None:
    """Split every generated positron by what reached the two tanks (E05)."""
    classes, stats = data["tank_classes"], data["prompt"]
    n, k = stats["n"], stats["k"]
    rows = [
        ("両槽で条件どおり\n（即発の候補）", k, BLUE),
        ("両槽に届いたが\nエネルギーが条件外", classes["both"] - k, "#8fb4cf"),
        ("片方の槽だけ", classes["left_only"] + classes["right_only"], "#b9c1ca"),
        ("どちらにも届かない", classes["zero"], "#b9c1ca"),
    ]
    if sum(count for _, count, _ in rows) != n:
        raise ValueError("E05 outcomes do not cover all generated positrons")
    fig = slide_figure(640, 400)
    ax = fig.add_axes([.375, .02, .50, .96])
    for y, (label, count, color) in enumerate(reversed(rows)):
        ax.barh(y, count / n, color=color, height=.62)
        ax.text(count / n + .008, y, f"{100 * count / n:.{2 if color == BLUE else 1}f}%", va="center",
                weight="bold", fontsize=23 if color == BLUE else 18, color=BLUE if color == BLUE else INK)
    ax.set_yticks(range(len(rows)), [label for label, _, _ in reversed(rows)])
    ax.tick_params(length=0)
    ax.set_xlim(0, .45)
    ax.set_xticks([])
    ax.grid(False)
    for spine in ax.spines.values():
        spine.set_visible(False)
    save(fig, output, "positron_outcomes", 192)


def figure_cadmium(output: Path, data: dict) -> None:
    """Show how cadmium sets the number and the timing of delayed signals (E10)."""
    levels = {level["cdcl2_mass_fraction"]: level for level in data["levels"]}
    if list(levels) != [0, .005, .0484, .1691]:
        raise ValueError("Expected the four E10 cadmium levels")
    edges = data["curve_edges_us"]
    fig = slide_figure(640, 424)
    ax = fig.add_axes([.125, .155, .84, .815])
    styles = {
        0: (GRAY, ":", "Cd なし", (31, .018)),
        .005: ("#e0a47c", "-", "Cd/H = 0.00025", (24, .062)),
        .0484: ("#d07a42", "-", "Cd/H = 0.0025", (14, .228)),
        .1691: ("#9c3d0a", "-", "Cd/H = 0.010", (8, .325)),
    }
    for salt, level in levels.items():
        color, dash, name, place = styles[salt]
        if salt and abs(level["cd_per_h"] / float(name.split("= ")[1]) - 1) > .02:
            raise ValueError("Cadmium label does not match the transported target")
        share = np.asarray(level["delayed_cumulative"]) / level["generated"]
        ax.plot(edges, share, dash, color=color, lw=3.6)
        ax.text(*place, name, va="center", color=INK, weight="bold")
    ax.set(xlim=(0, 40), xlabel="中性子の発生からの時間 (µs)")
    ax.set_ylim(-.008, .36)
    ax.set_xticks([0, 8, 16, 24, 32, 40])
    ax.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    save(fig, output, "cadmium_dependence", 192)


E09_WINDOWS = (1, 2, 4, 8, 16, 32)


def window_log_axis(ax) -> None:
    """Spread the doubling windows evenly."""
    ax.set_xscale("log", base=2)
    ax.set_xticks(E09_WINDOWS, [str(w) for w in E09_WINDOWS])
    ax.minorticks_off()
    ax.set(xlim=(.8, 40), xlabel="窓幅 W (µs)")


def axis_label(fig, text: str) -> None:
    """Put the quantity above the plot, where a rotated label would not fit."""
    fig.text(.02, .975, text, ha="left", va="top", fontsize=17, color=INK)


def figure_correlated_purity(output: Path, data: dict, e04: dict) -> None:
    """Show that the purity stops at the correlated-background ceiling (E09 question 1)."""
    levels = {level["condition"]: level for level in data["question_1_levels"]}
    reference = [w["metrics"]["purity"]["value"] for w in e04["windows"]]
    if [w["window_us"] for w in e04["windows"]] != list(E09_WINDOWS) or list(levels) != ["cos25", "cos100"]:
        raise ValueError("Expected the six E04 windows and the two E09 levels")
    fig = slide_figure(640, 424)
    ax = fig.add_axes([.125, .155, .84, .745])
    axis_label(fig, "純度 = 本物の信号の対 / 受理したペア")
    rows = (
        (reference, None, INK, "o", "相関背景なし (E04)", (1.12, .905)),
        ([w["purity"] for w in levels["cos25"]["windows"]], .8, TEAL, "s", "相関背景 25 Hz", (1.12, .745)),
        ([w["purity"] for w in levels["cos100"]["windows"]], .5, ORANGE, "D", "相関背景 100 Hz", (1.12, .395)),
    )
    for values, ceiling, color, marker, name, place in rows:
        if ceiling is not None:
            if any(value > ceiling for value in values):
                raise ValueError("Purity above the correlated ceiling")
            ax.axhline(ceiling, color=color, ls="--", lw=2, zorder=0)
            ax.text(38 if ceiling > .6 else .9, ceiling + .012, f"上限 {100 * ceiling:.0f}%",
                    ha="right" if ceiling > .6 else "left", va="bottom", color=color, weight="bold",
                    fontsize=16)
        ax.plot(E09_WINDOWS, values, marker=marker, color=color, lw=3, ms=9)
        ax.text(*place, name, color=color, weight="bold", va="center")
    window_log_axis(ax)
    ax.set_ylim(.2, 1)
    ax.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    save(fig, output, "correlated_purity", 192)


def figure_correlated_delta_t(output: Path, data: dict, window: int = 32) -> None:
    """Overlay the accepted time differences of signal, correlated and accidental pairs."""
    level = next(level for level in data["question_1_levels"] if level["condition"] == "cos100")
    entry = next(w for w in level["windows"] if w["window_us"] == window)
    hist = entry["delta_t_histogram_1us"]
    fig = slide_figure(640, 424)
    ax = fig.add_axes([.125, .155, .84, .745])
    axis_label(fig, f"1 µs ごとの割合（相関背景 100 Hz、W = {window} µs）")
    edges = np.arange(window + 1)
    for key, name, color, style in (
        ("signal", "本物の信号", TEAL, "-"),
        ("correlated:cosmic", "相関背景", ORANGE, "--"),
        ("accidental", "偶発", INK, ":"),
    ):
        counts = np.asarray(hist[key][:window], dtype=float)
        if counts.sum() != entry["classes"][key]:
            raise ValueError("Histogram does not cover the accepted pairs")
        ax.stairs(counts / counts.sum(), edges, color=color, ls=style, lw=3.2, label=name)
    ax.text(31, .145, f"信号と相関背景の KS 検定\np = {entry['a2']['p_value']:.2f}",
            ha="right", va="top", fontsize=16)
    ax.set(xlim=(0, window), ylim=(0, .24), xlabel="受理した対の時間差 Δt (µs)")
    ax.set_xticks([0, 4, 8, 16, 24, 32])
    ax.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    ax.legend(loc="upper right", bbox_to_anchor=(1, 1.0))
    save(fig, output, "correlated_delta_t", 192)


def figure_on_off(output: Path, data: dict) -> None:
    """Show what remains after the reactor on-minus-off subtraction (E09 question 2)."""
    rows = data["question_2_subtraction"]
    if [row["window_us"] for row in rows] != list(E09_WINDOWS):
        raise ValueError("Expected the six E09 windows")
    fig = slide_figure(640, 424)
    ax = fig.add_axes([.125, .155, .84, .745])
    axis_label(fig, "差引き後の率 − 本物の対 (Hz)、誤差棒 ±3σ")
    ax.axhline(0, color=INK, lw=1.2, zorder=0)
    for key, name, color, marker, shift in (
        ("cos100", "炉連動の背景なし", TEAL, "o", .94),
        ("cos100-rx25", "炉連動の背景あり", ORANGE, "D", 1.06),
    ):
        values = [row[key]["accidental_subtracted_hz"] - row[key]["signal_pairs_hz"] for row in rows]
        errors = [3 * row[key]["accidental_subtracted_sigma_hz"] for row in rows]
        ax.errorbar([w * shift for w in E09_WINDOWS], values, yerr=errors, color=color, marker=marker,
                    ms=9, lw=0, elinewidth=2.4, capsize=4, label=name)
    truth = [row["cos100-rx25"]["reactor_correlated_pairs_hz"] for row in rows]
    ax.plot(E09_WINDOWS, truth, color=ORANGE, ls="--", lw=2, label="炉連動の対（真値）")
    ax.axvspan(11.3, 40, color=GRAY, alpha=.10, lw=0)
    ax.text(21, -12.5, "偶発を\n引きすぎる", ha="center", va="center", color=GRAY, weight="bold",
            fontsize=16)
    window_log_axis(ax)
    ax.set(ylim=(-16, 36))
    ax.legend(loc="upper left", fontsize=15)
    save(fig, output, "on_off_subtraction", 192)


def figure_external_shield(output: Path, data: dict) -> None:
    """Show how the hydrogenous shield and cadmium set the delayed-type events (E11)."""
    levels = {level["level"]: level for level in data["levels"]}
    rows = (("t0", "遮蔽なし", BLUE), ("t500", "遮蔽\n500 mm", "#5b93bd"),
            ("t1016", "遮蔽\n1,016 mm", "#9fc0d8"), ("nocd", "遮蔽なし\nCd なし", GRAY))
    if list(levels) != [key for key, _, _ in rows]:
        raise ValueError("Expected the four E11 levels")
    fig = slide_figure(640, 424)
    ax = fig.add_axes([.15, .2, .83, .70])
    axis_label(fig, "遅延型の候補を含むイベント / 入射中性子（各 30,000）")
    for x, (key, _, color) in enumerate(rows):
        stats = levels[key]["delayed_events"]
        low, high = stats["wilson95"]
        if stats["k"]:
            ax.bar(x, stats["fraction"], color=color, width=.62)
            ax.errorbar(x, stats["fraction"], yerr=[[stats["fraction"] - low], [high - stats["fraction"]]],
                        color=INK, capsize=5, lw=0, elinewidth=2)
            percent = 100 * stats["fraction"]
            label = f"{percent:.1f}%" if percent >= 1 else f"{percent:.2g}%"
            ax.text(x, high * 1.35, label, ha="center", va="bottom", weight="bold", fontsize=17)
        else:
            ax.annotate("", (x, high / 3), (x, high), arrowprops={"arrowstyle": "-|>", "color": INK, "lw": 2})
            ax.plot([x - .2, x + .2], [high, high], color=INK, lw=2.4)
            ax.text(x, high * 1.35, f"0 件\n(< {100 * high:.2g}%)", ha="center", va="bottom",
                    weight="bold", fontsize=16)
    ax.set_xticks(range(len(rows)), [name for _, name, _ in rows], fontsize=16)
    ax.set_yscale("log")
    ax.set_ylim(1e-5, .3)
    ax.yaxis.set_major_formatter(PercentFormatter(1, decimals=3))
    ax.set_yticks([1e-4, 1e-3, 1e-2, 1e-1], ["0.01%", "0.1%", "1%", "10%"])
    ax.minorticks_off()
    ax.xaxis.grid(False)
    save(fig, output, "external_neutron_shield", 192)


def figure_muon_veto(output: Path, data: dict) -> None:
    """Split the upper-triad coincidences by the energy cut and the third-tank veto (E12)."""
    bins, n = data["coincidence_bins"], data["generated"]
    if sum(bins.values()) != data["events"]["coincidence"]["k"]:
        raise ValueError("Expected one coincidence bin per coincident event")
    fig = slide_figure(640, 424)
    ax = fig.add_axes([.27, .02, .72, .80])
    cells = {("fail", "vetoed"): (0, 1), ("pass", "vetoed"): (1, 1),
             ("fail", "kept"): (0, 0), ("pass", "kept"): (1, 0)}
    for (energy, veto), (x, y) in cells.items():
        count = bins[f"{energy}_{veto}"]
        survive = energy == "pass" and veto == "kept"
        ax.add_patch(plt.Rectangle((x + .03, y + .03), .94, .94, lw=0,
                                   color="#f5d9c6" if survive else ("#e8edf2" if count else "#f7f9fb")))
        share = f"{100 * count / n:.3f}%" if survive else f"{100 * count / n:.1f}%"
        ax.text(x + .5, y + .58, f"{count:,}", ha="center", va="center", fontsize=30, weight="bold",
                color=ORANGE if survive else INK)
        ax.text(x + .5, y + .3, f"残る {share}" if survive else (share if count else ""), ha="center",
                va="center", fontsize=17, color=ORANGE if survive else GRAY, weight="bold")
    ax.set(xlim=(0, 2), ylim=(0, 2))
    ax.set_xticks([.5, 1.5], ["条件外", "条件を通る"])
    ax.set_yticks([.5, 1.5], ["veto なし", "3 槽目も\n同時 (veto)"])
    ax.xaxis.tick_top()
    ax.tick_params(length=0)
    ax.text(1, 2.27, "エネルギーの条件", ha="center", va="bottom", fontsize=18, weight="bold")
    fig.text(.02, .975, f"I・II が同時\n{data['events']['coincidence']['k']:,} 本の内訳\n% は生成した\n{n:,} 本に対して",
             ha="left", va="top", fontsize=13, color=GRAY)
    ax.grid(False)
    for spine in ax.spines.values():
        spine.set_visible(False)
    save(fig, output, "muon_veto", 192)


E07_STYLES = {"cd005": ("#e0a47c", "--", "Cd/H = 0.005"), "cd010": ("#9c3d0a", "-", "Cd/H = 0.010")}


def e07_levels(data: dict) -> dict:
    """Return the two cadmium levels compared in E07, checked against the plan."""
    levels = {level["label"]: level for level in data["levels"]}
    if list(levels) != ["cd0", "cd005", "cd010"] or data["bin_width_us"] != .125:
        raise ValueError("Expected the three E07 levels on the 0.125 us lattice")
    return data["stage1"]


def figure_ibd_delay(output: Path, data: dict, group: int = 4) -> None:
    """Compare the stage 1 delay distributions of the two cadmium levels (E07)."""
    stage1 = e07_levels(data)
    fig = slide_figure(640, 424)
    ax = fig.add_axes([.125, .155, .84, .745])
    axis_label(fig, f"対 / 生成した事象（{group * .125:g} µs ごと、各約 10 万事象）")
    for low, high, name in ((.75, 7, "0.75〜7 µs"), (11, 25, "11〜25 µs")):
        ax.axvspan(low, high, color="#eef2f6", lw=0, zorder=0)
        ax.text((low + high) / 2, .0076, name, ha="center", va="top", fontsize=15, color=GRAY)
    for key, (color, dash, name) in E07_STYLES.items():
        level = stage1[key]["main"]
        counts = np.asarray(level["delta_t_histogram"][1:])
        if len(counts) != 240 or counts.sum() != level["pairs"]:
            raise ValueError("Expected 240 delay bins holding every pair")
        share = counts.reshape(-1, group).sum(axis=1) / level["events"]
        edges = np.arange(len(share) + 1) * group * .125
        ax.stairs(share, edges, color=color, ls=dash, lw=3)
        mean = level["m1_us"]["mean"]
        ax.axvline(mean, ymax=.9, color=color, ls=dash, lw=1.4)
    ax.text(8.2, .0058, "Cd/H = 0.010\n" f"m₁ = {stage1['cd010']['main']['m1_us']['mean']:.2f} µs",
            color="#9c3d0a", weight="bold", fontsize=16, va="center")
    ax.text(12.6, .0030, "Cd/H = 0.005\n" f"m₁ = {stage1['cd005']['main']['m1_us']['mean']:.2f} µs",
            color="#b8693b", weight="bold", fontsize=16, va="center")
    ax.set(xlim=(0, 30), xlabel="即発から遅延までの時間差 Δt (µs)")
    ax.set_ylim(0, .0078)
    ax.set_xticks([0, 7, 11, 25, 30])
    ax.yaxis.set_major_formatter(PercentFormatter(1, decimals=1))
    ax.xaxis.grid(False)
    save(fig, output, "ibd_delay_cadmium", 192)


def figure_ibd_ratios(output: Path, data: dict) -> None:
    """Split the 0.010 / 0.005 ratio into detection and capture factors (E07 stage 1)."""
    stage1 = e07_levels(data)
    low, high = stage1["cd005"], stage1["cd010"]

    def counts(level, key):
        main, truth = level["main"], level["truth"]
        return {
            "prompt": main["prompt_events"], "delayed": main["delayed_events"],
            "capture": truth["target_cadmium_0.75_7us"],
            "pairs_short": main["ranges"]["0.75-7"], "pairs_long": main["ranges"]["0-30"],
        }[key]

    rows = [
        ("即発の候補", "prompt", INK),
        ("遅延の候補", "delayed", INK),
        ("Cd 捕獲\n（0.75〜7 µs）", "capture", TEAL),
        ("対\n（0.75〜7 µs）", "pairs_short", "#9c3d0a"),
        ("対\n（0〜30 µs）", "pairs_long", "#9c3d0a"),
    ]
    fig = slide_figure(640, 424)
    ax = fig.add_axes([.3, .155, .67, .72])
    axis_label(fig, "Cd/H 0.010 / 0.005 の比（段階 1、誤差棒 ±3σ）")
    for y, (label, key, color) in enumerate(reversed(rows)):
        a, b = counts(high, key), counts(low, key)
        if high["truth"]["events"] != low["truth"]["events"]:
            raise ValueError("Both levels must use the same primaries")
        value = a / b
        sigma = value * np.sqrt(1 / a + 1 / b)
        ax.errorbar(value, y, xerr=3 * sigma, fmt="o", color=color, ms=10, capsize=5, lw=2.4)
        ax.text(1.255, y, f"{value:.3f}", va="center", ha="right", fontsize=17, weight="bold",
                color=color)
    ax.axvline(1, color=INK, lw=1.4)
    ax.set_yticks(range(len(rows)), [label for label, _, _ in reversed(rows)], fontsize=16)
    ax.set_xlim(.84, 1.26)
    ax.set_xticks([.9, 1, 1.1, 1.2])
    ax.set_xlabel("比")
    ax.tick_params(axis="y", length=0)
    ax.yaxis.grid(False)
    save(fig, output, "ibd_cadmium_ratios", 192)


E07_CD113_ROWS = (
    ("Cd-113 を 2 倍\n（材料 0.005）", "A5", TEAL),
    ("Cd-113 を 2 倍\n（材料 0.010）", "A10", TEAL),
    ("材料を 0.010 に\n（Cd-113 0.005）", "B5", "#9c3d0a"),
    ("材料を 0.010 に\n（Cd-113 0.010）", "B10", "#9c3d0a"),
)


def figure_ibd_cd113(output: Path, data: dict, natural: dict) -> None:
    """Split R1 into the Cd-113 and target-material factors (E07 Cd-113 substitution)."""
    stage1 = e07_levels(natural)
    if (list(data["cells"]) != ["cd005", "m010c005", "m005c010", "cd010"]
            or not data["all_judgments_pass"]):
        raise ValueError("Expected the judged e07-cd113-v1 2x2")
    factors = data["factors"]["0.75-7"]
    low, high = (stage1[key]["main"]["ranges"]["0.75-7"] for key in ("cd005", "cd010"))
    r1 = high / low
    if not np.isclose(r1, factors["R1_check"]["R1"], rtol=1e-12):
        raise ValueError("The e07-v1 aggregate does not match the substitution's R1")
    rows = [(label, factors[key]["value"], factors[key]["sigma"], data["predictions"][key]["predicted"],
             color) for label, key, color in E07_CD113_ROWS]
    rows.append(("両方を変える\n（e07-v1 の R₁）", r1, r1 * np.sqrt(1 / high + 1 / low), None, INK))
    fig = slide_figure(640, 424)
    ax = fig.add_axes([.335, .155, .515, .72])
    axis_label(fig, "0.75〜7 µs の対の比（±3σ、帯は事前の予想）")
    for y, (label, value, sigma, predicted, color) in enumerate(reversed(rows)):
        if predicted is not None:
            ax.fill_betweenx([y - .3, y + .3], *predicted, color=color, alpha=.16, lw=0)
        ax.errorbar(value, y, xerr=3 * sigma, fmt="o", color=color, ms=10, capsize=5, lw=2.4)
        ax.text(1.03, y, f"{value:.3f}", va="center", ha="left", fontsize=17, weight="bold",
                color=color, transform=ax.get_yaxis_transform())
    ax.axvline(1, color=INK, lw=1.4)
    ax.set_yticks(range(len(rows)), [row[0] for row in reversed(rows)], fontsize=15)
    ax.set_xlim(.8, 1.25)
    ax.set_ylim(-.6, len(rows) - .4)
    ax.set_xticks([.8, .9, 1, 1.1, 1.2])
    ax.set_xlabel("比")
    ax.tick_params(axis="y", length=0)
    ax.yaxis.grid(False)
    save(fig, output, "ibd_cd113_factors", 192)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results-dir", type=Path, default=ROOT / "data/results")
    parser.add_argument("--batch-id", default="formal-v1")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "slides-jp/assets/images")
    parser.add_argument("--font-family", help="Installed Japanese font family")
    args = parser.parse_args()
    set_style(args.font_family)
    data = read_json(args.results_dir / args.batch_id / "aggregate.json")
    if data.get("experiment_id") == "E05":
        figure_e05(args.output_dir, data)
        figure_positron(args.output_dir, data)
        return
    if data.get("experiment_id") == "E06":
        figure_e06(args.output_dir, data)
        return
    if data.get("experiment_id") == "E10":
        figure_cadmium(args.output_dir, data)
        return
    if data.get("experiment_id") == "E09":
        # The no-correlated reference is the formal E04 batch that E09 reproduced byte for byte.
        if data["e04_check"]["reference"] != "formal-v1 E04" or not data["judgments"]["e04_reproduced"]:
            raise ValueError("E09 must reproduce the formal-v1 E04 runs")
        formal = read_json(args.results_dir / "formal-v1" / "aggregate.json")
        e04 = next(e for e in formal["experiments"] if e["experiment_id"] == "E04")
        figure_correlated_purity(args.output_dir, data, e04)
        figure_correlated_delta_t(args.output_dir, data)
        figure_on_off(args.output_dir, data)
        return
    if data.get("experiment_id") == "E11":
        figure_external_shield(args.output_dir, data)
        return
    if data.get("experiment_id") == "E12":
        figure_muon_veto(args.output_dir, data)
        return
    if data.get("experiment_id") == "E07" and data["batch_id"] == "e07-cd113-v1":
        reference = data["prerequisite_checks"]["e07_v1_aggregate"]
        path = args.results_dir / "e07-v1" / "aggregate.json"
        if not reference["pass"] or sha256(path) != reference["sha256"]:
            raise ValueError("The e07-v1 aggregate differs from the one the substitution used")
        figure_ibd_cd113(args.output_dir, data, read_json(path))
        return
    if data.get("experiment_id") == "E07":
        figure_ibd_delay(args.output_dir, data)
        figure_ibd_ratios(args.output_dir, data)
        return
    if (data["aggregation_version"], data["model"], data["tau_us"],
        data["seeds"], data["windows_us"], data["all_preregistered_checks_pass"]) != (
            "1.0.0", "python_ideal", 4.0, [42, 43, 44], [1, 2, 4, 8, 16, 32], True):
        raise ValueError("Expected a validated fixed E01–E04 batch")
    experiments = {e["experiment_id"]: e for e in data["experiments"]}
    figure_f3(args.output_dir)
    figure_f4(args.output_dir, args.results_dir, experiments, args.batch_id)
    figure_f5(args.output_dir, experiments, data["windows_us"], args.batch_id)
    figure_f6(args.output_dir, args.results_dir, experiments["E04"],
              data["windows_us"], args.batch_id)
    examples = read_json(args.results_dir / f"{args.batch_id}-waveforms/examples.json")
    if (examples["source_batch"], examples["seed"]) != (args.batch_id, 42):
        raise ValueError("Waveform examples belong to another batch")
    figure_record(args.output_dir, examples["mixed"])
    figure_background(args.output_dir, examples["background_rows"], experiments["E02"])
    figure_signal(args.output_dir, examples["signal_rows"], experiments["E03"], data["tau_us"])
    figure_tradeoff(args.output_dir, experiments["E04"])
    figure_stolen(args.output_dir, examples["stolen"])


if __name__ == "__main__":
    main()
