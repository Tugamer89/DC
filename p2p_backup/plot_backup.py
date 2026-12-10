#!/usr/bin/env python3

import argparse
import collections
import csv
import math
import os
from pathlib import Path
from typing import Literal

import numpy as np
from humanfriendly import format_size, parse_timespan
from matplotlib import pyplot as plt
from matplotlib.axes import Axes
from matplotlib.figure import Figure
from matplotlib.scale import FuncScale
from matplotlib.ticker import FixedLocator, FuncFormatter, MaxNLocator

from p2p_backup.storage import CSV_COLUMNS

Row = collections.namedtuple("Row", CSV_COLUMNS)
TIME_UNITS = ["seconds", "minutes", "hours", "days", "years"]
SCALE_CHOICES = ("linear", "log", "logit")
ScaleMode = Literal["linear", "log", "logit"]

_PCT_EPS = 1e-2  # 0.01% clamp boundary for log and logit scales


def parse_rows(reader):
    """Parse the rows of the CSV file."""
    for row in reader:
        if not row or row[0].strip() == CSV_COLUMNS[0]:
            continue
        row = Row(*row)
        yield Row(
            time=float(row.time),
            net_backup_pct=float(row.net_backup_pct),
            net_restore_pct=float(row.net_restore_pct),
            net_wasted_pct=float(row.net_wasted_pct),
            net_idle_pct=float(row.net_idle_pct),
            backup_pct=float(row.backup_pct),
            backup_copies_pct=float(row.backup_copies_pct),
            lost_nodes=int(row.lost_nodes),
            lost_bytes=int(row.lost_bytes),
        )


def read_csv(filename: str) -> list[Row]:
    with open(filename, "r") as f:
        data = list(parse_rows(csv.reader(f)))
    data.sort(key=lambda r: r.time)
    return data


def resolve_time_scale(max_t_sec: float, requested_unit: str) -> tuple[float, str]:
    if requested_unit != "auto":
        return parse_timespan(f"1 {requested_unit}"), requested_unit

    if max_t_sec >= parse_timespan("2 years"):
        unit = "years"
    elif max_t_sec >= parse_timespan("3 days"):
        unit = "days"
    elif max_t_sec >= parse_timespan("3 hours"):
        unit = "hours"
    elif max_t_sec >= parse_timespan("3 minutes"):
        unit = "minutes"
    else:
        unit = "seconds"

    return parse_timespan(f"1 {unit}"), unit


def _apply_percentage_scale(ax: Axes, scale: ScaleMode) -> None:
    """Configure y-axis scaling, bounds, and percentage ticks."""
    pct_formatter = FuncFormatter(lambda y, _: f"{y:g}%")

    if scale == "linear":
        ax.set_yscale("linear")
        ax.set_ylim(-2.0, 103.0)
        ax.yaxis.set_major_locator(FixedLocator([0, 20, 40, 60, 80, 100]))
        ax.yaxis.set_minor_locator(FixedLocator([10, 30, 50, 70, 90]))
        ax.yaxis.set_major_formatter(pct_formatter)
        return

    if scale == "log":
        def log_forward(y: np.ndarray) -> np.ndarray:
            clipped = np.clip(np.asarray(y, dtype=float), _PCT_EPS, 100.0)
            return np.log10(clipped)

        def log_inverse(z: np.ndarray) -> np.ndarray:
            return np.power(10.0, np.asarray(z, dtype=float))

        ax.set_yscale(FuncScale(ax.yaxis, (log_forward, log_inverse)))
        ax.set_ylim(_PCT_EPS * 0.75, 130.0)
        ax.yaxis.set_major_locator(FixedLocator([0.01, 0.1, 1.0, 10.0, 100.0]))
        ax.yaxis.set_minor_locator(FixedLocator([0.02, 0.05, 0.2, 0.5, 2.0, 5.0, 20.0, 50.0]))
        ax.yaxis.set_major_formatter(pct_formatter)
        return

    # Logit scale: stretches both 0% and 100% tails while compressing the 50% center
    eps_p = _PCT_EPS / 100.0

    def logit_forward(y: np.ndarray) -> np.ndarray:
        p = np.clip(np.asarray(y, dtype=float) / 100.0, eps_p, 1.0 - eps_p)
        return np.log10(p / (1.0 - p))

    def logit_inverse(z: np.ndarray) -> np.ndarray:
        p = 1.0 / (1.0 + np.power(10.0, -np.asarray(z, dtype=float)))
        return 100.0 * p

    ax.set_yscale(FuncScale(ax.yaxis, (logit_forward, logit_inverse)))
    pad = 0.2
    y_min = float(logit_inverse(logit_forward(np.array(_PCT_EPS)) - pad))
    y_max = float(logit_inverse(logit_forward(np.array(100.0 - _PCT_EPS)) + pad))
    ax.set_ylim(y_min, y_max)
    ax.yaxis.set_major_locator(
        FixedLocator([0.01, 0.1, 1.0, 10.0, 50.0, 90.0, 99.0, 99.9, 99.99])
    )
    ax.yaxis.set_minor_locator(FixedLocator([0.03, 0.3, 3.0, 25.0, 75.0, 97.0, 99.7, 99.97]))
    ax.yaxis.set_major_formatter(pct_formatter)


def _apply_loss_axis(ax: Axes, max_val: int, is_bytes: bool = False) -> None:
    """Configure a strictly non-negative y-axis with zero anchored at the bottom."""
    if is_bytes:
        ax.yaxis.set_major_formatter(
            FuncFormatter(lambda x, _: format_size(max(0, int(round(x))), binary=True))
        )
        if max_val <= 0:
            ax.set_ylim(0, 1024)
            ax.yaxis.set_major_locator(FixedLocator([0, 1024]))
        else:
            top = max(1024, int(math.ceil(max_val * 1.1)))
            ax.set_ylim(0, top)
            ax.yaxis.set_major_locator(MaxNLocator(nbins=5, integer=True))
        return

    if max_val <= 0:
        ax.set_ylim(0, 1)
        ax.yaxis.set_major_locator(FixedLocator([0, 1]))
    else:
        top = max(1, int(math.ceil(max_val * 1.1)))
        ax.set_ylim(0, top)
        ax.yaxis.set_major_locator(MaxNLocator(nbins=5, integer=True))


def _style_axis(ax: Axes, title: str, ylabel: str, xlabel: str | None = None) -> None:
    """Apply consistent grid, spine, and label styling to an axis."""
    ax.set_title(title)
    ax.set_ylabel(ylabel)
    if xlabel is not None:
        ax.set_xlabel(xlabel)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.grid(True, which="major", linestyle="--", alpha=0.5)
    ax.grid(True, which="minor", linestyle=":", alpha=0.25)


def _plot_network_panel(
    ax: Axes,
    data: dict[str, list[Row]],
    time_div: float,
    stacked: bool,
    scale: ScaleMode,
) -> None:
    """Render the network bandwidth breakdown subplot."""
    net_series = [
        ("net_backup_pct", "Backup (%)", "tab:blue"),
        ("net_restore_pct", "Restore (%)", "tab:green"),
        ("net_wasted_pct", "Wasted (%)", "tab:red"),
        ("net_idle_pct", "Idle (%)", "tab:gray"),
    ]
    file_linestyles = ["-", "--", "-.", ":"]
    multi_file = len(data) > 1

    for file_idx, (label, rows) in enumerate(data.items()):
        times = [r.time / time_div for r in rows]
        ls = file_linestyles[file_idx % len(file_linestyles)]

        if stacked and not multi_file:
            ys = [[getattr(r, col) for r in rows] for col, _, _ in net_series]
            labels = [title for _, title, _ in net_series]
            colors = [color for _, _, color in net_series]
            ax.stackplot(times, ys, labels=labels, colors=colors, alpha=0.8)
        else:
            for col, title, color in net_series:
                vals = [getattr(r, col) for r in rows]
                series_label = f"{title} [{label}]" if multi_file else title
                ax.plot(times, vals, label=series_label, color=color, linestyle=ls, linewidth=1.6)

    scale_suffix = f" [{scale}]" if scale != "linear" else ""
    _style_axis(ax, f"Network Bandwidth Efficiency{scale_suffix}", "Network capacity (%)")
    _apply_percentage_scale(ax, scale)
    ax.legend(loc="upper right", ncol=2 if multi_file else 4)


def plot(
    data: dict[str, list[Row]],
    time_unit: str = "auto",
    stacked_net: bool = False,
    show_net: bool = True,
    net_scale: ScaleMode = "linear",
    backup_scale: ScaleMode = "linear",
) -> Figure:
    """Plot the simulation metrics in the dictionary."""
    max_t = max((rows[-1].time for rows in data.values() if rows), default=0.0)
    time_div, unit_label = resolve_time_scale(max_t, time_unit)

    fig_height = 10.0 if show_net else 7.2
    fig = plt.figure(figsize=(14, fig_height), constrained_layout=True)

    if fig.canvas.manager is not None:
        fig.canvas.manager.set_window_title("P2P Backup Simulation Metrics")

    if show_net:
        gs = fig.add_gridspec(3, 2)
        ax_net = fig.add_subplot(gs[0, :])
        ax_backup = fig.add_subplot(gs[1, 0], sharex=ax_net)
        ax_copies = fig.add_subplot(gs[1, 1], sharex=ax_net)
        ax_lost_nodes = fig.add_subplot(gs[2, 0], sharex=ax_net)
        ax_lost_bytes = fig.add_subplot(gs[2, 1], sharex=ax_net)
        _plot_network_panel(ax_net, data, time_div, stacked=stacked_net, scale=net_scale)
    else:
        gs = fig.add_gridspec(2, 2)
        ax_backup = fig.add_subplot(gs[0, 0])
        ax_copies = fig.add_subplot(gs[0, 1], sharex=ax_backup)
        ax_lost_nodes = fig.add_subplot(gs[1, 0], sharex=ax_backup)
        ax_lost_bytes = fig.add_subplot(gs[1, 1], sharex=ax_backup)

    max_lost_nodes = 0
    max_lost_bytes = 0

    for label, rows in data.items():
        times = [r.time / time_div for r in rows]
        lost_nodes = [r.lost_nodes for r in rows]
        lost_bytes = [r.lost_bytes for r in rows]

        max_lost_nodes = max(max_lost_nodes, max(lost_nodes, default=0))
        max_lost_bytes = max(max_lost_bytes, max(lost_bytes, default=0))

        ax_backup.plot(times, [r.backup_pct for r in rows], label=label, linewidth=1.8)
        ax_copies.plot(times, [r.backup_copies_pct for r in rows], label=label, linewidth=1.8)
        ax_lost_nodes.step(
            times, lost_nodes, where="post", label=label, linewidth=1.8, clip_on=False, zorder=3
        )
        ax_lost_bytes.step(
            times, lost_bytes, where="post", label=label, linewidth=1.8, clip_on=False, zorder=3
        )

    backup_suffix = f" [{backup_scale}]" if backup_scale != "linear" else ""
    _style_axis(
        ax_backup,
        f"Primary Data Backed Up (at least 1 copy){backup_suffix}",
        "Data backed up (%)",
    )
    _apply_percentage_scale(ax_backup, backup_scale)

    _style_axis(
        ax_copies,
        f"Target Replicas Completed (all copies){backup_suffix}",
        "Target replicas (%)",
    )
    _apply_percentage_scale(ax_copies, backup_scale)

    _style_axis(ax_lost_nodes, "Permanently Lost Nodes", "Nodes", xlabel=f"Time ({unit_label})")
    _apply_loss_axis(ax_lost_nodes, max_lost_nodes, is_bytes=False)

    _style_axis(ax_lost_bytes, "Permanently Lost Data", "Lost data", xlabel=f"Time ({unit_label})")
    _apply_loss_axis(ax_lost_bytes, max_lost_bytes, is_bytes=True)

    if len(data) > 1:
        for ax in (ax_backup, ax_copies, ax_lost_nodes, ax_lost_bytes):
            ax.legend(loc="best")

    return fig


def main() -> None:
    """Plot periodic simulation metrics generated by p2p_backup/storage.py."""
    parser = argparse.ArgumentParser(
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
        description="Plot periodic metrics from one or more P2P backup CSV files.",
    )
    parser.add_argument(
        "filenames",
        nargs="+",
        help="CSV file(s) generated by storage.py --csv",
    )
    parser.add_argument(
        "--labels",
        nargs="*",
        default=None,
        help="custom legend labels corresponding to the input CSV files",
    )
    parser.add_argument(
        "--time-unit",
        choices=["auto", *TIME_UNITS],
        default="auto",
        help="unit used to scale the time x-axis",
    )
    parser.add_argument(
        "--stacked",
        action="store_true",
        help="render network bandwidth efficiency as a stacked area chart (single CSV only)",
    )
    parser.add_argument(
        "--no-net",
        action="store_true",
        help="omit the network bandwidth efficiency subplot",
    )
    parser.add_argument(
        "--net-scale",
        choices=SCALE_CHOICES,
        default="linear",
        help="y-axis scale for network bandwidth efficiency (logit expands both 0%% and 100%%)",
    )
    parser.add_argument(
        "--backup-scale",
        choices=SCALE_CHOICES,
        default="linear",
        help="y-axis scale for backup percentage plots (logit expands both 0%% and 100%%)",
    )
    parser.add_argument(
        "--save",
        default=None,
        help="save the figure to an image file (e.g., metrics.png)",
    )
    args = parser.parse_args()

    if args.labels is not None and len(args.labels) != len(args.filenames):
        parser.error("--labels must provide the exact same number of names as filenames")

    labels = args.labels if args.labels is not None else [Path(f).stem for f in args.filenames]
    datasets: dict[str, list[Row]] = {}

    for label, filename in zip(labels, args.filenames):
        if not os.path.exists(filename):
            parser.error(f"CSV file not found: {filename}")
        rows = read_csv(filename)
        if not rows:
            parser.error(f"CSV file contains no data rows: {filename}")
        datasets[label] = rows

    fig = plot(
        datasets,
        time_unit=args.time_unit,
        stacked_net=args.stacked,
        show_net=not args.no_net,
        net_scale=args.net_scale,
        backup_scale=args.backup_scale,
    )

    output_path = args.save or "backup_metrics.png"
    fig.savefig(output_path, dpi=150)
    print(f"Plot saved to {output_path}")


if __name__ == "__main__":
    main()
