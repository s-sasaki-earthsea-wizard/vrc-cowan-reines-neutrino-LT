"""Render slide figures from the formal Python and Geant4 experiments."""

import argparse
import csv
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib import font_manager
from matplotlib.lines import Line2D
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


def save(fig, output: Path, name: str) -> None:
    """Save a slide-ready PNG and a portable path-based SVG."""
    output.mkdir(parents=True, exist_ok=True)
    fig.savefig(output / f"{name}.png", dpi=120)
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
        Hit(3, 5, "T0:L", 2), Hit(4, 5, "T0:R", 3),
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
                        xytext=(2.9, 1.8), arrowprops={"arrowstyle": "->", "color": GRAY},
                        color=GRAY)
            ax.annotate("遅延候補", (5.1, 2), xytext=(5.65, 2.5),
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
    ax.set_xlabel("離散ヒットの記録時刻 (µs)   ｜   Δt = 4 µs   ｜   0 < Δt ≤ W")
    save(fig, output, "F3_waveform_and_windows")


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
        return
    if data.get("experiment_id") == "E06":
        figure_e06(args.output_dir, data)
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


if __name__ == "__main__":
    main()
