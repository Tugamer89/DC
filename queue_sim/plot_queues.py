#!/usr/bin/env python3

import argparse
import csv
import statistics
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import numpy as np
from matplotlib import pyplot as plt
from matplotlib.axes import Axes
from matplotlib.figure import Figure

ScaleMode = Literal["linear", "log"]

LB_POLICIES: list[tuple[str, str, str]] = [
    ("sm_d1", "Supermarket (d=1, Random)", "tab:red"),
    ("rr", "Round Robin", "tab:orange"),
    ("sm_d2", "Supermarket (d=2)", "tab:blue"),
    ("sm_d5", "Supermarket (d=5)", "tab:cyan"),
    ("scq", "Single Central Queue", "tab:green"),
]

LB_CORE_POLICIES: list[tuple[str, str, str]] = [
    ("sm_d1", "Supermarket (d=1)", "tab:red"),
    ("rr", "Round Robin", "tab:orange"),
    ("sm_d2", "Supermarket (d=2)", "tab:blue"),
    ("scq", "Single Central Queue", "tab:green"),
]

SCHED_POLICIES: list[tuple[str, str, str]] = [
    ("fifo", "FIFO", "tab:red"),
    ("sjf", "SJF (Non-Preemptive)", "tab:blue"),
    ("srpt", "SRPT (Preemptive)", "tab:green"),
]


@dataclass(frozen=True)
class StatSummary:
    """Mean and sample standard deviation across independent random seeds."""

    mean: float
    std: float
    count: int

    def fmt(self, decimals: int = 2) -> str:
        fmt = f".{decimals}f"
        return f"${self.mean:{fmt}} \\pm {self.std:{fmt}}$"


def summarize(values: list[float]) -> StatSummary:
    if not values:
        raise ValueError("Cannot summarize an empty list of values")
    std = statistics.stdev(values) if len(values) > 1 else 0.0
    return StatSummary(mean=statistics.fmean(values), std=std, count=len(values))


def read_scalar_seeds(raw_dir: Path, stem: str, seeds: list[int]) -> StatSummary:
    """Read scalar W values across per-seed CSV files matching `<stem>_s<seed>.csv`."""
    values: list[float] = []
    for seed in seeds:
        path = raw_dir / f"{stem}_s{seed}.csv"
        if not path.is_file():
            raise FileNotFoundError(f"Missing simulation output: {path}")
        line = path.read_text(encoding="utf-8").strip()
        if not line:
            raise ValueError(f"Empty simulation output: {path}")
        _, raw_w = line.split(",", maxsplit=1)
        values.append(float(raw_w))
    return summarize(values)


def read_qlen_seeds(
    raw_dir: Path,
    stem: str,
    seeds: list[int],
) -> tuple[list[int], list[float], list[float]]:
    """Aggregate queue-length tail fractions P(Q >= i) across seeds."""
    by_size: dict[int, list[float]] = {}
    for seed in seeds:
        path = raw_dir / f"{stem}_s{seed}.csv"
        if not path.is_file():
            raise FileNotFoundError(f"Missing queue-length output: {path}")
        with path.open("r", newline="", encoding="utf-8") as handle:
            for row in csv.reader(handle):
                if not row:
                    continue
                q_size = int(row[2])
                frac = float(row[3])
                by_size.setdefault(q_size, []).append(frac)

    xs = sorted(by_size)
    means = [summarize(by_size[i]).mean for i in xs]
    stds = [summarize(by_size[i]).std for i in xs]
    return xs, means, stds


def _style_axis(
    ax: Axes,
    title: str,
    xlabel: str,
    ylabel: str,
    scale: ScaleMode = "linear",
) -> None:
    """Apply consistent grid, spine, scale, and label styling."""
    ax.set_title(title)
    ax.set_xlabel(xlabel)
    ax.set_ylabel(ylabel)
    ax.set_yscale(scale)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.grid(True, which="major", linestyle="--", alpha=0.5)
    if scale == "log":
        ax.grid(True, which="minor", linestyle=":", alpha=0.25)


def plot_exp1_load_balancing(raw_dir: Path, seeds: list[int], scale: ScaleMode) -> tuple[Figure, str]:
    """Experiment 1: Load balancing policies across arrival rates lambda."""
    lambdas = [0.5, 0.7, 0.8, 0.9, 0.95]
    fig, ax = plt.subplots(figsize=(9.5, 5.5), constrained_layout=True)

    # Analytical M/M/1 reference curve W = 1 / (mu - lambda) for mu = 1.0
    l_dense = np.linspace(0.5, 0.95, 100)
    ax.plot(
        l_dense,
        1.0 / (1.0 - l_dense),
        linestyle=":",
        color="black",
        linewidth=1.3,
        label="Analytical M/M/1 ($1 / (\\mu - \\lambda)$)",
    )

    rows_md: list[str] = [
        "| Load $\\lambda$ | `sm` ($d=1$, Random) | `rr` (Round Robin) | `sm` ($d=2$) | `sm` ($d=5$) | `scq` (Central Queue) |",
        "| :--- | :---: | :---: | :---: | :---: | :---: |",
    ]
    stats_grid: dict[tuple[str, float], StatSummary] = {}

    for tag, label, color in LB_POLICIES:
        means, stds = [], []
        for l_val in lambdas:
            st = read_scalar_seeds(raw_dir, f"exp1_{tag}_l{l_val}", seeds)
            stats_grid[(tag, l_val)] = st
            means.append(st.mean)
            stds.append(st.std)

        ax.errorbar(
            lambdas,
            means,
            yerr=stds,
            marker="o",
            markersize=5,
            capsize=3.5,
            linewidth=1.8,
            color=color,
            label=label,
        )

    for l_val in lambdas:
        cells = [stats_grid[(tag, l_val)].fmt(2) for tag, _, _ in LB_POLICIES]
        rows_md.append(f"| **${l_val:.2f}$** | " + " | ".join(cells) + " |")

    _style_axis(
        ax,
        "Load Balancing Policies Across Arrival Rates ($n=20, \\mu=1.0$, FIFO, Exp)",
        "Arrival rate per server ($\\lambda$)",
        f"Mean time in system $W$ ({scale} scale)",
        scale=scale,
    )
    ax.set_xticks(lambdas)
    ax.legend(loc="upper left")
    return fig, "\n".join(rows_md)


def plot_exp2_qlen_tail(raw_dir: Path, seeds: list[int]) -> Figure:
    """Experiment 2: Stationary tail probability P(Q >= i) on linear and log scales."""
    fig, (ax_lin, ax_log) = plt.subplots(1, 2, figsize=(13, 5.2), constrained_layout=True)

    qlen_series = [
        ("sm_d1", "Supermarket (d=1, Random)", "tab:red"),
        ("rr_d1", "Round Robin", "tab:orange"),
        ("sm_d2", "Supermarket (d=2)", "tab:blue"),
        ("sm_d5", "Supermarket (d=5)", "tab:cyan"),
    ]

    rho = 0.9
    ks = np.arange(1, 15)
    # Theoretical Mitzenmacher asymptotes: rho^i for d=1 and rho^(2^i - 1) for d=2
    theory_d1 = rho**ks
    theory_d2 = rho ** (2**ks - 1)

    for ax, scale in ((ax_lin, "linear"), (ax_log, "log")):
        ax.plot(ks, theory_d1, linestyle=":", color="tab:red", alpha=0.7, label="Theory $d=1$ ($\\rho^i$)")
        ax.plot(ks, theory_d2, linestyle="--", color="tab:blue", alpha=0.7, label="Theory $d=2$ ($\\rho^{2^i - 1}$)")

        for tag, label, color in qlen_series:
            xs, means, stds = read_qlen_seeds(raw_dir, f"exp2_{tag}", seeds)
            ax.errorbar(
                xs,
                means,
                yerr=stds,
                marker="o",
                markersize=4,
                capsize=2.5,
                linewidth=1.7,
                color=color,
                label=label,
            )

        _style_axis(
            ax,
            f"Tail Decay [{scale}]",
            "Queue length threshold $i$",
            "Fraction of queues with length $\\geq i$",
            scale=scale,
        )
        ax.set_xlim(1, 14)
        if scale == "linear":
            ax.set_ylim(-0.02, 1.03)
        else:
            ax.set_ylim(1e-5, 1.3)

    ax_lin.legend(loc="upper right", fontsize=8.5)
    fig.suptitle("Queue Length Tail Distribution ($\\lambda=0.90, n=100, \\mu=1.0$, FIFO)")
    return fig


def plot_exp3_scheduling(raw_dir: Path, seeds: list[int]) -> tuple[Figure, str]:
    """Experiment 3: Scheduling disciplines (FIFO, SJF, SRPT) under sm(d=2) vs scq."""
    lambdas = [0.7, 0.85, 0.9, 0.95]
    arch_configs = [("sm", "Supermarket ($d=2$)"), ("scq", "Single Central Queue (scq)")]

    fig, axes = plt.subplots(1, 2, figsize=(12.5, 5.2), sharey=True, constrained_layout=True)

    rows_md: list[str] = [
        "| LB Policy | Load $\\lambda$ | `fifo` | `sjf` (Non-Preemptive) | `srpt` (Preemptive) | `srpt` vs `fifo` |",
        "| :--- | :---: | :---: | :---: | :---: | :---: |",
    ]

    for ax, (lb, lb_title) in zip(axes, arch_configs):
        grid: dict[tuple[str, float], StatSummary] = {}
        for sched, sched_label, color in SCHED_POLICIES:
            means, stds = [], []
            for l_val in lambdas:
                st = read_scalar_seeds(raw_dir, f"exp3_{lb}_l{l_val}_{sched}", seeds)
                grid[(sched, l_val)] = st
                means.append(st.mean)
                stds.append(st.std)

            ax.errorbar(
                lambdas,
                means,
                yerr=stds,
                marker="o",
                markersize=5,
                capsize=3.5,
                linewidth=1.8,
                color=color,
                label=sched_label,
            )

        for l_val in lambdas:
            st_fifo = grid[("fifo", l_val)]
            st_sjf = grid[("sjf", l_val)]
            st_srpt = grid[("srpt", l_val)]
            gain = 100.0 * (1.0 - st_srpt.mean / st_fifo.mean)
            rows_md.append(
                f"| **{lb_title}** | ${l_val:.2f}$ | {st_fifo.fmt(2)} | {st_sjf.fmt(2)} | "
                f"{st_srpt.fmt(2)} | $-{gain:.1f}\\%$ |"
            )

        _style_axis(
            ax,
            lb_title,
            "Arrival rate per server ($\\lambda$)",
            "Mean time in system $W$ (linear scale)" if ax is axes[0] else "",
            scale="linear",
        )
        ax.set_xticks(lambdas)
        ax.set_ylim(0.8, 4.2)
        ax.legend(loc="upper left")

    fig.suptitle("Scheduling Policies Under High Utilization ($n=20, \\mu=1.0$, Exponential Workload)")
    return fig, "\n".join(rows_md)


def plot_exp4_weibull(raw_dir: Path, seeds: list[int], scale: ScaleMode) -> tuple[Figure, str]:
    """Experiment 4: Weibull job-size variance (4a) and arrival burstiness (4b)."""
    fig, (ax_size, ax_arr) = plt.subplots(1, 2, figsize=(13, 5.2), constrained_layout=True)

    # Panel A: Job size shape k_size (ordered from lowest variance to heaviest tail)
    size_shapes = [2.0, 1.0, 0.7, 0.5]
    size_labels = [
        "$k_{\\text{size}}=2.0$\n(Low Var.)",
        "$k_{\\text{size}}=1.0$\n(Exp)",
        "$k_{\\text{size}}=0.7$\n(Moderate)",
        "$k_{\\text{size}}=0.5$\n(Heavy Tail)",
    ]
    x_size = np.arange(len(size_shapes))
    width_a = 0.25

    rows_md: list[str] = [
        "| Experiment Slice | Parameter | `fifo` | `sjf` | `srpt` | `srpt` vs `fifo` |",
        "| :--- | :---: | :---: | :---: | :---: | :---: |",
    ]

    for idx, (sched, sched_label, color) in enumerate(SCHED_POLICIES):
        means, stds = [], []
        for shape in size_shapes:
            st = read_scalar_seeds(raw_dir, f"exp4a_ksize{shape}_{sched}", seeds)
            means.append(st.mean)
            stds.append(st.std)
        ax_size.bar(
            x_size + (idx - 1) * width_a,
            means,
            width_a,
            yerr=stds,
            capsize=3,
            color=color,
            alpha=0.88,
            label=sched_label,
        )

    for shape in size_shapes:
        st_f = read_scalar_seeds(raw_dir, f"exp4a_ksize{shape}_fifo", seeds)
        st_j = read_scalar_seeds(raw_dir, f"exp4a_ksize{shape}_sjf", seeds)
        st_r = read_scalar_seeds(raw_dir, f"exp4a_ksize{shape}_srpt", seeds)
        gain = 100.0 * (1.0 - st_r.mean / st_f.mean)
        rows_md.append(
            f"| **Service Shape ($k_{{\\text{{arr}}}}=1.0$)** | $k_{{\\text{{size}}}}={shape:.1f}$ | "
            f"{st_f.fmt(2)} | {st_j.fmt(2)} | {st_r.fmt(2)} | $-{gain:.1f}\\%$ |"
        )

    _style_axis(
        ax_size,
        "(a) Service-Time Tail ($k_{\\text{arr}}=1.0$, sm $d=2$)",
        "Job-size Weibull shape $k_{\\text{size}}$",
        f"Mean time in system $W$ ({scale} scale)",
        scale=scale,
    )
    ax_size.set_xticks(x_size)
    ax_size.set_xticklabels(size_labels)
    ax_size.legend(loc="upper left")

    # Panel B: Arrival shape k_arr across load balancing policies (FIFO, k_size=1.0)
    arr_shapes = [2.0, 1.0, 0.5]
    arr_labels = ["$k_{\\text{arr}}=2.0$\n(Regular)", "$k_{\\text{arr}}=1.0$\n(Poisson)", "$k_{\\text{arr}}=0.5$\n(Bursty)"]
    x_arr = np.arange(len(arr_shapes))
    width_b = 0.19

    for idx, (tag, lb_label, color) in enumerate(LB_CORE_POLICIES):
        means, stds = [], []
        for shape in arr_shapes:
            st = read_scalar_seeds(raw_dir, f"exp4b_karr{shape}_{tag}", seeds)
            means.append(st.mean)
            stds.append(st.std)
        ax_arr.bar(
            x_arr + (idx - 1.5) * width_b,
            means,
            width_b,
            yerr=stds,
            capsize=3,
            color=color,
            alpha=0.88,
            label=lb_label,
        )

    _style_axis(
        ax_arr,
        "(b) Arrival Burstiness ($k_{\\text{size}}=1.0$, FIFO)",
        "Inter-arrival Weibull shape $k_{\\text{arr}}$",
        f"Mean time in system $W$ ({scale} scale)",
        scale=scale,
    )
    ax_arr.set_xticks(x_arr)
    ax_arr.set_xticklabels(arr_labels)
    ax_arr.legend(loc="upper left", fontsize=8.5)

    fig.suptitle("Sensitivity to Weibull Service Variance and Arrival Burstiness ($\\lambda=0.85, n=20$)")
    return fig, "\n".join(rows_md)


def plot_exp5_mustang(raw_dir: Path, seeds: list[int], scale: ScaleMode) -> tuple[Figure, str]:
    """Experiment 5: Real LANL Mustang trace vs Exponential across LB x Scheduling."""
    fig, axes = plt.subplots(1, 2, figsize=(13, 5.2), sharey=True, constrained_layout=True)
    workloads = [("exp", "(a) Exponential Baseline"), ("mustang", "(b) Real LANL Mustang Trace")]

    x = np.arange(len(LB_CORE_POLICIES))
    width = 0.25

    rows_md: list[str] = [
        "| Workload | Load Balancer | `fifo` | `sjf` | `srpt` | `srpt` vs `fifo` |",
        "| :--- | :--- | :---: | :---: | :---: | :---: |",
    ]

    for ax, (wl, wl_title) in zip(axes, workloads):
        grid: dict[tuple[str, str], StatSummary] = {}
        for idx, (sched, sched_label, color) in enumerate(SCHED_POLICIES):
            means, stds = [], []
            for tag, _, _ in LB_CORE_POLICIES:
                st = read_scalar_seeds(raw_dir, f"exp5_{wl}_{tag}_{sched}", seeds)
                grid[(tag, sched)] = st
                means.append(st.mean)
                stds.append(st.std)

            ax.bar(
                x + (idx - 1) * width,
                means,
                width,
                yerr=stds,
                capsize=3,
                color=color,
                alpha=0.88,
                label=sched_label,
            )

        for tag, lb_label, _ in LB_CORE_POLICIES:
            st_f = grid[(tag, "fifo")]
            st_j = grid[(tag, "sjf")]
            st_r = grid[(tag, "srpt")]
            gain = 100.0 * (1.0 - st_r.mean / st_f.mean)
            wl_tag = "Exponential" if wl == "exp" else "Mustang Trace"
            rows_md.append(
                f"| **{wl_tag}** | {lb_label} | {st_f.fmt(2)} | {st_j.fmt(2)} | "
                f"{st_r.fmt(2)} | $-{gain:.1f}\\%$ |"
            )

        _style_axis(
            ax,
            wl_title,
            "Load balancing policy",
            f"Mean time in system $W$ ({scale} scale)" if ax is axes[0] else "",
            scale=scale,
        )
        ax.set_xticks(x)
        ax.set_xticklabels([lbl for _, lbl, _ in LB_CORE_POLICIES])
        ax.legend(loc="upper right")

    fig.suptitle("Joint Load Balancing & Scheduling on Synthetic vs. LANL Mustang Trace ($\\lambda=0.85, n=20$)")
    return fig, "\n".join(rows_md)


def main() -> None:
    parser = argparse.ArgumentParser(
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
        description="Aggregate multi-seed queue_sim results into plots and Markdown tables.",
    )
    parser.add_argument(
        "--raw-dir",
        type=Path,
        default=Path("queue_sim/results/raw"),
        help="directory containing per-seed CSV outputs from run_experiments.sh",
    )
    parser.add_argument(
        "--plot-dir",
        type=Path,
        default=Path("queue_sim/results/plots"),
        help="directory where PNG figures will be saved",
    )
    parser.add_argument(
        "--seeds",
        type=int,
        nargs="+",
        default=[67, 104, 314, 404, 420],
        help="random seeds included in the aggregation",
    )
    parser.add_argument(
        "--scale",
        choices=("linear", "log"),
        default="log",
        help="y-axis scale for system response time W plots",
    )
    args = parser.parse_args()
    args.plot_dir.mkdir(parents=True, exist_ok=True)

    fig1, table1 = plot_exp1_load_balancing(args.raw_dir, args.seeds, args.scale)
    fig1.savefig(args.plot_dir / "exp1_load_balancing.png", dpi=150)

    fig2 = plot_exp2_qlen_tail(args.raw_dir, args.seeds)
    fig2.savefig(args.plot_dir / "exp2_qlen_tail.png", dpi=150)

    fig3, table3 = plot_exp3_scheduling(args.raw_dir, args.seeds)
    fig3.savefig(args.plot_dir / "exp3_scheduling.png", dpi=150)

    fig4, table4 = plot_exp4_weibull(args.raw_dir, args.seeds, args.scale)
    fig4.savefig(args.plot_dir / "exp4_weibull.png", dpi=150)

    fig5, table5 = plot_exp5_mustang(args.raw_dir, args.seeds, args.scale)
    fig5.savefig(args.plot_dir / "exp5_mustang.png", dpi=150)

    plt.close("all")

    print("\n### Table 1: Load Balancing Policies (Exp, FIFO)")
    print(table1)
    print("\n### Table 2: Scheduling Policies (sm d=2 vs scq)")
    print(table3)
    print("\n### Table 3: Weibull Service-Time Shape Sensitivity (sm d=2, lambda=0.85)")
    print(table4)
    print("\n### Table 4: Exponential vs. LANL Mustang Trace (lambda=0.85)")
    print(table5)
    print(f"\nSaved 5 figures to {args.plot_dir}/")


if __name__ == "__main__":
    main()
