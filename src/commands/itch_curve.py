"""Place each implementation's decision latency on the latency-to-value curve.

Usage::

    python -m src.commands.itch_curve results/itch-models/report.json \
        --models rtl/generated/fpgafin_itch_models.json \
        --cpu results/itch-models/cpu-benchmark.json \
        --output-dir results/itch-curve

The value curve is the sealed-test realized value per candidate of one fixed
posting policy (by default the tree student's top 10% by score, held-out
symbols) at each grid latency, with optimistic and pessimistic race bounds.
Implementation latencies are decision-compute latencies: simulated cycles
converted at the 50 MHz board core clock, and the C++ benchmark for the CPU.
The model cores and the full ITCH system on the board run at 50 MHz, so
``TARGET_CLOCK_NS`` converts both generated-core cycles and the board's
on-chip counter cycles. The latencies exclude the network and the host; every
point below the race window is inside one replay-ambiguity band, which the
plot shows.
"""

import argparse
import json
import math
from pathlib import Path

from ..research.simulator_mode import simulator_record
from ._run_info import command_line, read_json, write_run_info

RUN_INFO = {
    "name": "itch-curve",
    "title": "Latency-to-value curve and implementations placed on it",
    "hypothesis": (
        "Decision latency between about 60 ns and tens of us makes no measurable difference "
        "to the value of the tree policy's decisions in replay; the first measurable decay "
        "appears between about 100 us and 1 ms. So the four implementations (CPU, serial MLP, "
        "pipelined MLP, tree) all sit on the flat part and are not separable by value."),
    "how_to_analyse": {
        "tables": {
            "implementations.csv": "export table: each implementation's decision latency (ns), "
                                   "source and its value on the curve (optimistic and "
                                   "pessimistic bound); CPU per-call timings",
            "value_curves.csv": "export table: value per candidate against latency_ns per "
                                "policy and race bound",
            "curve.json": "source: curve points, always_post and oracle references, "
                          "implementations list"},
        "plots": ["value_mean (pessimistic and optimistic) against latency_ns, log x, with the "
                  "implementations as points and the 30 us race window shaded (curve.png)"],
        "confirms_if": "the pessimistic curve is flat from the fastest implementation to "
                       "tens of us (differences inside value_ci95) and decays beyond ~100 us",
        "refutes_if": "value changes beyond the CI between the implementations' latencies, or "
                      "the curve is not monotone-flat below the race window"},
    "evidence_label": "research-model-one-week",
    "caveats": ["Latencies are decision-compute only (cycles at 50 MHz, C++ benchmark for "
                "CPU), excluding network and host; none is end-to-end.",
                "Every point below the 30 us race window is inside one replay-ambiguity band.",
                "One sealed test day; held-out symbols n=4."],
}

TARGET_CLOCK_NS = 20.0          # 50 MHz system core on the board (since 2026-10-09)
BOOK_PATH_CYCLES = (22, 27)     # last ITCH byte to verdict, tree, measured on the board


def interpolate_log_latency(curve, latency_ns):
    points = sorted((int(key), value) for key, value in curve.items())
    if latency_ns <= points[0][0]:
        return points[0][1]
    for (left, a), (right, b) in zip(points, points[1:]):
        if latency_ns <= right:
            weight = (math.log(latency_ns) - math.log(left)) / (math.log(right) - math.log(left))
            return a + weight * (b - a)
    return points[-1][1]




def implementations(models, cpu):
    cycles = models["latency_cycles"]
    rows = [
        {"name": "tree (FPGA, model only)", "latency_ns": cycles["tree"] * TARGET_CLOCK_NS,
         "source": "generated RTL, fixed cycles"},
        {"name": "pipelined MLP (FPGA, model only)",
         "latency_ns": cycles["pipelined_mlp"] * TARGET_CLOCK_NS, "source": "generated RTL"},
        {"name": "serial MLP (FPGA, model only)",
         "latency_ns": cycles["serial_mlp"] * TARGET_CLOCK_NS, "source": "generated RTL"},
        {"name": "ITCH byte to verdict, tree (FPGA)",
         "latency_ns": BOOK_PATH_CYCLES[1] * TARGET_CLOCK_NS,
         "source": "board on-chip counter (eth, 50 MHz), includes book update"},
    ]
    if cpu:
        for name in ("tree", "mlp"):
            rows.append({"name": f"{name} (CPU, C++ reference)",
                         "latency_ns": cpu[name]["batch_ns_per_call"]["p50"],
                         "source": "cpp/apps/model_benchmark.cpp, model only"})
    return rows


def build(report, models, cpu, *, label, policy, fraction):
    section = report[label]["ranking"][policy][str(fraction)]
    values = section["value"]
    curve = {bound: {latency: cell[bound] for latency, cell in values.items()}
             for bound in ("optimistic", "pessimistic")}
    oracle = report[label]["curve"]["oracle_reference_cell"]
    always = report[label]["curve"]["always_post"]
    rows = []
    for row in implementations(models, cpu):
        latency = max(row["latency_ns"], 1.0)
        rows.append({**row, **{f"value_{bound}": interpolate_log_latency(curve[bound], latency)
                               for bound in curve}})
    return {"label": label, "policy": policy, "fraction": fraction,
            "posted_fraction": section["posted_fraction"],
            "race_window_ns": report["contract"].get("race_window_ns"),
            "curve": curve,
            "always_post": {lat: cell["pessimistic"]["value_per_candidate_mean"]
                            for lat, cell in always.items()},
            "oracle": {lat: cell["pessimistic"]["value_per_candidate_mean"]
                       for lat, cell in oracle.items()},
            "implementations": rows}


def plot(result, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    latencies = sorted(int(key) for key in result["curve"]["pessimistic"])
    figure, axis = plt.subplots(figsize=(7.5, 4.2))
    for bound, style in (("optimistic", "--"), ("pessimistic", "-")):
        axis.plot(latencies, [result["curve"][bound][str(lat)] for lat in latencies],
                  style, color="#1f5fa8",
                  label=f"{result['policy']} top {int(result['fraction'] * 100)}% ({bound})")
    window = result.get("race_window_ns")
    if window:
        axis.axvspan(latencies[0], window, color="#999999", alpha=0.15,
                     label=f"replay race window ({window / 1000:g} us)")
    for row in result["implementations"]:
        axis.scatter([row["latency_ns"]], [row["value_pessimistic"]], zorder=3, s=18)
        axis.annotate(row["name"], (row["latency_ns"], row["value_pessimistic"]),
                      fontsize=7, rotation=30, xytext=(3, 3), textcoords="offset points")
    axis.set_xscale("log")
    axis.set_xlabel("decision latency (ns)")
    axis.set_ylabel("value per candidate (half price(4) x shares)")
    axis.set_title(f"Latency to value, sealed test ({result['label']})")
    axis.legend(fontsize=7, loc="upper left")
    figure.tight_layout()
    figure.savefig(path, dpi=160)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("report", type=Path)
    parser.add_argument("--models", type=Path, required=True)
    parser.add_argument("--cpu", type=Path)
    parser.add_argument("--label", default="test_held_out")
    parser.add_argument("--policy", default="tree_int8")
    parser.add_argument("--fraction", type=float, default=0.10)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    report = read_json(args.report)
    models = read_json(args.models)
    cpu = read_json(args.cpu) if args.cpu else None
    result = build(report, models, cpu, label=args.label, policy=args.policy,
                   fraction=args.fraction)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    (args.output_dir / "curve.json").write_text(json.dumps(result, indent=1) + "\n")
    plot(result, args.output_dir / "curve.png")
    write_run_info(args.output_dir, command=command_line("src.commands.itch_curve", argv),
                   inputs=[str(args.report), str(args.models)]
                   + ([str(args.cpu)] if args.cpu else []),
                   simulator=simulator_record(), args=vars(args), **RUN_INFO)
    for row in result["implementations"]:
        print(f"{row['name']:40s} {row['latency_ns']:12.1f} ns  "
              f"value {row['value_pessimistic']:8.1f} / {row['value_optimistic']:8.1f}")


if __name__ == "__main__":
    main()
