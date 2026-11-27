"""Make every figure from the existing result CSVs.

Reads only files under --results-dir (default results/) and writes a vector PDF and a
300-dpi PNG per figure to --out-dir (default figures/), plus CAPTIONS.md.
A figure whose source file is absent is skipped and reported; nothing is invented.

    uv run --locked python -m src.commands.make_figures
    uv run --locked python -m src.commands.make_figures --only fig_value_curve_impl fig_saving_days

Style: one palette (Okabe-Ito subset, colour-blind safe), the same hue for the same
entity in every figure, a second encoding (line style or marker) next to colour, 7 pt text,
column width 3.5 in, double column 7.2 in.
"""

import argparse
import csv
import sys
from pathlib import Path

from ._run_info import read_json

COL = 3.5
WIDE = 7.2

# One palette. Hue follows the entity, never the rank.
BLUE = "#0072B2"      # same-side cancel / learned tree / posting / 2025
VERMILION = "#D55E00"  # other-side cancel / 5% MSL / protection / 2026
GREEN = "#009E73"      # next sweep / 2019-2021 style third series
INK = "#222222"
GREY = "#6f6f6f"
SHADE = "#bdbdbd"

STYLE = {
    "font.family": "DejaVu Sans",
    "font.size": 7,
    "axes.titlesize": 7.5,
    "axes.labelsize": 7,
    "xtick.labelsize": 6.5,
    "ytick.labelsize": 6.5,
    "legend.fontsize": 6.2,
    "legend.frameon": False,
    "axes.linewidth": 0.6,
    "axes.edgecolor": INK,
    "axes.labelcolor": INK,
    "text.color": INK,
    "xtick.color": INK,
    "ytick.color": INK,
    "xtick.major.width": 0.6,
    "ytick.major.width": 0.6,
    "xtick.minor.width": 0.4,
    "ytick.minor.width": 0.4,
    "axes.spines.top": False,
    "axes.spines.right": False,
    "axes.grid": True,
    "grid.color": "#e6e6e6",
    "grid.linewidth": 0.4,
    "axes.axisbelow": True,
    "lines.linewidth": 1.2,
    "lines.markersize": 4,
    "figure.dpi": 100,
    "savefig.dpi": 300,
    "pdf.fonttype": 42,
    "ps.fonttype": 42,
    "figure.constrained_layout.use": True,
}

RACES = {  # key -> (label, colour, density reaction name)
    "same_side_cancel": ("same-side cancel", BLUE, "touch_cancel_same_side"),
    "other_side_cancel": ("other-side cancel", VERMILION, "touch_cancel_other_side"),
    "follow_on_sweep": ("next sweep", GREEN, "sweep_same_side"),
}

PNG_META = {"Software": None}
PDF_META = {"Creator": "make_figures", "Producer": "matplotlib", "CreationDate": None}


# ---------------------------------------------------------------- plain-value helpers

def read_csv(path):
    with open(path, newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def num(text):
    """float() that accepts 'inf' and empty strings (empty -> nan)."""
    return float("nan") if text in ("", None) else float(text)


def column(rows, name):
    return [num(row[name]) for row in rows]






def us(ns_values):
    return [value / 1000.0 for value in ns_values]


# ---------------------------------------------------------------- plotting helpers

def new_figure(width, height, **kwargs):
    import matplotlib.pyplot as plt
    return plt.subplots(figsize=(width, height), **kwargs)




def log_us_axis(axis, low, high):
    from matplotlib.ticker import FuncFormatter
    axis.set_xscale("log")
    axis.set_xlim(low, high)
    axis.xaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:g}"))




# ---------------------------------------------------------------- figures
# Each figure function: (results_dir) -> matplotlib Figure. REQUIRES lists files under
# results_dir that must exist; a missing file skips the figure.

def fig_reaction_density(res):
    rows = read_csv(res / "race-timing-summary/density.csv")
    fig, ax = new_figure(COL, 2.5)
    ax.axvspan(20, 50, color=SHADE, alpha=0.3, linewidth=0, zorder=0)
    ax.text(31.6, 0.99, "20–50 µs", transform=ax.get_xaxis_transform(), ha="center", va="top",
            fontsize=6, color=GREY)
    styles = {"touch_cancel_same_side": "-", "touch_cancel_other_side": "--",
              "sweep_same_side": "-."}
    peak = None
    for key, (label, color, reaction) in RACES.items():
        sel = [r for r in rows if r["reaction"] == reaction and r["placebo"] == "jitter"]
        x = [(num(r["lag_start_ns"]) + num(r["lag_end_ns"])) / 2000.0 for r in sel]
        y = column(sel, "excess_density_per_us")
        ax.plot(x, y, styles[reaction], color=color, label=label, linewidth=1.1)
        if reaction == "touch_cancel_same_side":
            top = max(range(len(y)), key=y.__getitem__)
            peak = (x[top], y[top])
    sel = [r for r in rows if r["reaction"] == "touch_cancel_same_side"
           and r["placebo"] == "placebo_gate"]
    ax.plot([(num(r["lag_start_ns"]) + num(r["lag_end_ns"])) / 2000.0 for r in sel],
            column(sel, "excess_density_per_us"), ":", color=GREY, linewidth=1.1,
            label="placebo gate (same-side)")
    if peak:
        ax.plot(*peak, "o", color=INK, markersize=3.5, zorder=5)
        ax.annotate(f"peak {peak[0]:.1f} µs", peak, xytext=(14, -14), textcoords="offset points",
                    fontsize=6.5, ha="left", va="top", arrowprops={
                        "arrowstyle": "-", "lw": 0.5, "color": INK})
    log_us_axis(ax, 0.5, 2000)
    top = ax.get_ylim()[1]
    ax.set_ylim(-0.0004, top * 1.1)
    ax.axhline(0, color=INK, linewidth=0.4)
    ax.set_xlabel("lag after trigger (µs)")
    ax.set_ylabel("excess reaction density (per trigger per µs)")
    ax.legend(loc="upper left", bbox_to_anchor=(0.0, 0.93))
    return fig



IMPL_LABELS = {
    "tree (FPGA, model only)": "tree (FPGA)",
    "pipelined MLP (FPGA, model only)": "pipelined MLP (FPGA)",
    "serial MLP (FPGA, model only)": "serial MLP (FPGA)",
    "ITCH byte to verdict, tree (FPGA)": "on-chip ITCH-to-verdict",
    "tree (CPU, C++ reference)": "CPU tree",
    "mlp (CPU, C++ reference)": "CPU MLP",
}


def fig_value_curve_impl(res):
    data = read_json(res / "itch-curve/curve.json")
    lat = sorted(int(k) for k in data["curve"]["pessimistic"])
    fig, ax = new_figure(WIDE, 2.7)
    window = data.get("race_window_ns") or 30000
    ax.axvspan(10, window, color=SHADE, alpha=0.3, linewidth=0, zorder=0,
               label=f"±{window / 1000:g} µs race window")
    ax.plot(lat, [data["curve"]["optimistic"][str(v)] for v in lat], "--", color=BLUE,
            label="optimistic bound")
    ax.plot(lat, [data["curve"]["pessimistic"][str(v)] for v in lat], "-", color=BLUE,
            label="pessimistic bound")
    impls = sorted(data["implementations"], key=lambda r: r["latency_ns"])
    height = [0.90, 0.74, 0.58, 0.42, 0.90, 0.74]
    for row, frac in zip(impls, height):
        cpu = "CPU" in row["name"]
        e2e = "ITCH" in row["name"]
        ax.plot(row["latency_ns"], row["value_pessimistic"], "s" if cpu else ("D" if e2e else "o"),
                color=VERMILION if cpu else BLUE, markersize=4, zorder=5,
                markerfacecolor="white" if e2e else (VERMILION if cpu else BLUE))
        ax.annotate(IMPL_LABELS.get(row["name"], row["name"]),
                    (row["latency_ns"], row["value_pessimistic"]),
                    xytext=(row["latency_ns"] * 1.25, frac),
                    textcoords=("data", "axes fraction"), fontsize=6.3, va="center",
                    arrowprops={"arrowstyle": "-", "lw": 0.4, "color": GREY,
                                "shrinkA": 1, "shrinkB": 2})
    ax.set_xscale("log")
    ax.set_xlim(30, 1.2e7)
    ax.set_xlabel("decision latency (ns)")
    ax.set_ylabel("posting value per candidate")
    low = min(data["curve"]["pessimistic"].values())
    ax.set_ylim(low - 0.35, max(data["curve"]["optimistic"].values()) + 0.4)
    from matplotlib.lines import Line2D
    handles, labels = ax.get_legend_handles_labels()
    handles += [Line2D([], [], marker="o", color=BLUE, linestyle=""),
                Line2D([], [], marker="D", markerfacecolor="white", color=BLUE, linestyle=""),
                Line2D([], [], marker="s", color=VERMILION, linestyle="")]
    labels += ["FPGA model only", "FPGA on-chip, ITCH byte to verdict", "CPU model only"]
    fig.legend(handles, labels, loc="outside lower center", ncols=3)
    return fig


CENTS_PER_UNIT = 0.00005  # half price(4) unit x shares per 100-share candidate -> cents/share


def fig_saving_latency(res):
    """Saving against taking now (cents per share) against latency, T66 out of time."""
    rows = [r for r in read_csv(res / "t66-saving-oot/curve.csv")
            if r["group"] == "all" and r["fit"] == "f2f4__contract"]
    fig, ax = new_figure(COL, 2.5)
    ax.axvspan(0.05, 30, color=SHADE, alpha=0.3, linewidth=0, zorder=0)
    ax.text(1.2, 0.5, "±30 µs: bracketed,\nnot resolved", transform=ax.get_xaxis_transform(),
            ha="center", va="center", fontsize=6, color=GREY)
    lines = (("saving_teacher_zero", "saving", "saving model", BLUE, "o"),
             ("saving_tree_int8_zero", "saving", "INT8 tree", GREEN, "^"),
             ("saving_teacher_zero", "always_post", "always post", VERMILION, "s"))
    for policy, column_name, label, color, marker in lines:
        for bound, style in (("pessimistic", "-"), ("optimistic", ":")):
            sel = sorted((r for r in rows if r["policy"] == policy and r["bound"] == bound),
                         key=lambda r: num(r["latency_ns"]))
            ax.plot(us(column(sel, "latency_ns")),
                    [v * CENTS_PER_UNIT for v in column(sel, column_name)], style, color=color,
                    marker=marker, markersize=3,
                    label=f"{label} ({bound[:3]}.)" if policy != "saving_tree_int8_zero"
                    or bound == "pessimistic" else None)
    log_us_axis(ax, 0.05, 20000)
    ax.set_ylim(bottom=0)
    ax.set_xlabel("decision latency (µs)")
    ax.set_ylabel("saving vs taking now (¢ per share)")
    ax.legend(loc="lower left", ncols=2)
    return fig


def fig_saving_days(res):
    """Gain over always-post per day: T66 out of time and the fresh days (T70, T72 if run)."""
    oot = read_json(res / "t66-saving-oot/report.json")
    oot = oot["fits"]["f2f4__contract"]["all"]["saving_teacher_zero"]["gain"]
    fresh_path = res / "t72-pooled/report.json"
    if not fresh_path.exists():
        fresh_path = res / "t70-fresh-days/report.json"
    fresh = read_json(fresh_path)["groups"]["primary"]["gain"]["short_k0.5"]["saving_teacher_zero"]
    groups = (("out-of-time days", oot, BLUE),
              ("fresh days\n(0.5-tick haircut)", fresh, GREEN))
    fig, ax = new_figure(COL * 1.6, 2.6)
    x = 0
    for label, stats, color in groups:
        days = sorted(stats["day_means"].items())
        xs = list(range(x, x + len(days)))
        ax.bar(xs, [v for _, v in days], color=color, width=0.7)
        low, high = stats["day_mean_t_ci95_low"], stats["day_mean_t_ci95_high"]
        mean = sum(v for _, v in days) / len(days)
        ax.plot([xs[0] - 0.4, xs[-1] + 0.4], [mean, mean], color=INK, linewidth=0.8)
        ax.fill_between([xs[0] - 0.4, xs[-1] + 0.4], low, high, color=color, alpha=0.15,
                        linewidth=0)
        ax.text((xs[0] + xs[-1]) / 2, 0.98, label, transform=ax.get_xaxis_transform(),
                ha="center", va="top", fontsize=6.2, color=color)
        for xi, (day, _) in zip(xs, days):
            ax.text(xi, -0.03, day, transform=ax.get_xaxis_transform(), rotation=40,
                    ha="right", va="top", fontsize=5.8)
        x += len(days) + 1
    ax.axhline(0, color=INK, linewidth=0.6)
    ax.set_ylim(top=ax.get_ylim()[1] * 1.2)  # room for the group labels
    ax.set_xticks([])
    ax.set_ylabel("gain over always-post\n(half price(4) units per candidate)")
    return fig


FIGURES = {
    "fig_reaction_density": (fig_reaction_density, ["race-timing-summary/density.csv"],
        "Excess reaction density per microsecond after a trigger, against the lag on a log "
        "axis, for same-side cancel, other-side cancel and the next sweep, with the placebo "
        "gate for same-side cancel (dotted). The 20–50 µs band is shaded and the same-side "
        "peak at 33.5 µs is marked."),
    "fig_value_curve_impl": (fig_value_curve_impl, ["itch-curve/curve.json"],
        "Posting value per candidate against decision latency (optimistic and pessimistic "
        "bounds, held-out test) with the ±30 µs race window shaded and the six measured "
        "implementations placed on the curve."),
    "fig_saving_latency": (fig_saving_latency, ["t66-saving-oot/curve.csv"],
        "Saving of the must-complete policy against taking now, in cents per share, against "
        "decision latency (log axis), pooled over the 111 out-of-time symbol-days (T66): the "
        "frozen saving model, its INT8 tree and always-post, pessimistic (solid) and "
        "optimistic (dotted) race bounds. Below 30 µs (shaded) the bounds bracket the value "
        "without resolving it."),
    "fig_saving_days": (fig_saving_days, ["t66-saving-oot/report.json",
                                          "t70-fresh-days/report.json"],
        "Gain of the frozen saving model over always-post per day: the six out-of-time days "
        "(T66, contract fees) and the seven fresh days under the conservative shortfall "
        "pricing with a 0.5-tick haircut (T70 and T72). Lines are the mean of the "
        "day means; shaded bands are the 95% t intervals over day means."),
}

def save(fig, out_dir, name):
    import matplotlib.pyplot as plt
    fig.savefig(out_dir / f"{name}.pdf", metadata=PDF_META)
    fig.savefig(out_dir / f"{name}.png", dpi=300, metadata=PNG_META)
    plt.close(fig)


def write_captions(out_dir, made):
    lines = ["# Figure captions", "",
             "Generated by `python -m src.commands.make_figures`; do not edit by hand.", ""]
    for name in made:
        _, files, caption = FIGURES[name]
        lines += [f"## {name}", "", f"- File: `{name}.png`",
                  f"- Caption: {caption}",
                  "- Source: " + ", ".join(f"`results/{f}`" for f in files), ""]
    (out_dir / "CAPTIONS.md").write_text("\n".join(lines), encoding="utf-8", newline="\n")


def make_all(results_dir, out_dir, only=None):
    """Return (made, skipped) lists; skipped holds (name, reason)."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    results_dir, out_dir = Path(results_dir), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    made, skipped = [], []
    with plt.rc_context(STYLE):
        for name, (func, files, _) in FIGURES.items():
            if only and name not in only:
                continue
            absent = [f for f in files if not (results_dir / f).exists()]
            if absent:
                skipped.append((name, "missing " + ", ".join(absent)))
                continue
            save(func(results_dir), out_dir, name)
            made.append(name)
    if made:
        # Every figure present in out_dir, so an --only run keeps the other captions.
        write_captions(out_dir, [n for n in FIGURES if (out_dir / f"{n}.png").exists()])
    return made, skipped


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--results-dir", type=Path, default=Path("results"))
    parser.add_argument("--out-dir", type=Path, default=Path("figures"))
    parser.add_argument("--only", nargs="*", help="figure names to make")
    args = parser.parse_args(argv)
    made, skipped = make_all(args.results_dir, args.out_dir, args.only)
    for name in made:
        print(f"made    {name}")
    for name, reason in skipped:
        print(f"skipped {name}: {reason}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
