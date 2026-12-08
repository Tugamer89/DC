#!/usr/bin/env python3

import argparse
import collections
import csv
import os
from pathlib import Path

import matplotlib
from matplotlib import pyplot as plt
from matplotlib.ticker import FuncFormatter, MaxNLocator
from humanfriendly import format_size, parse_timespan

from p2p_backup.storage import CSV_COLUMNS

Row = collections.namedtuple('Row', CSV_COLUMNS)
TIME_UNITS = ["seconds", "minutes", "hours", "days", "years"]

def parse_rows(reader: csv.reader):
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
            lost_bytes=int(row.lost_bytes)
        )


def read_csv(filename: str) -> list[Row]:
    with open(filename, 'r') as f:
        data = list(parse_rows(csv.reader(f)))
    data.sort(key = lambda r: r.time)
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

def plot(data: dict[str, list[Row]], time_unit: str="auto", stacked_net: bool = False):
    """Plot the data in the dictionary."""
    max_t = max((rows[-1].time for rows in data.values() if rows), default=0.0)

    time_div, unit_label = resolve_time_scale(max_t, time_unit)

    fig = plt.figure(figsize=(14, 10), constrained_layout=True)

    if fig.canvas.manager is not None:
        fig.canvas.manager.set_window_title("P2P Backup Simulation Metrics")

    gs = fig.add_gridspec(3, 2)
    ax_net = fig.add_subplot(gs[0, :])
    ax_backup = fig.add_subplot(gs[1, 0], sharex=ax_net)
    ax_copies = fig.add_subplot(gs[1, 1], sharex=ax_net)
    ax_lost_nodes = fig.add_subplot(gs[2, 0], sharex=ax_net)
    ax_lost_bytes = fig.add_subplot(gs[2, 1], sharex=ax_net)

    net_series = [
        ("net_backup_pct", "Backup (%)", "tab:blue"),
        ("net_restore_pct", "Restore (%)", "tab:green"),
        ("net_wasted_pct", "Wasted (%)", "tab:red"),
        ("net_idle_pct", "Idle (%)", "tab:gray"),
    ]
    file_linestyles = ["-", "--", "-.", ":"]
    multi_file = len(data) > 1

    # Network bandwidth breakdown (all 4 percentages on a single plot)
    for file_idx, (label, rows) in enumerate(data.items()):
        times = [r.time / time_div for r in rows]
        ls = file_linestyles[file_idx % len(file_linestyles)]

        if stacked_net and not multi_file:
            ys = [[getattr(r, col) for r in rows] for col, _, _ in net_series]
            labels = [title for _, title, _ in net_series]
            colors = [color for _, _, color in net_series]
            ax_net.stackplot(times, ys, labels=labels, colors=colors, alpha=0.8)
        else:
            for col, title, color in net_series:
                vals = [getattr(r, col) for r in rows]
                series_label = f"{title} [{label}]" if multi_file else title
                ax_net.plot(times, vals, label=series_label, color=color, linestyle=ls, linewidth=1.6)

    ax_net.set_title("Network Bandwidth Efficiency")
    ax_net.set_ylabel("Network capacity (%)")
    ax_net.set_ylim(0, 105)
    ax_net.grid(True, linestyle="--", alpha=0.5)
    ax_net.legend(loc="upper right", ncol=2 if multi_file else 4)

    # Separate plots for backup_pct, backup_copies_pct, lost_nodes, and lost_bytes
    for label, rows in data.items():
        times = [r.time / time_div for r in rows]

        ax_backup.plot(times, [r.backup_pct for r in rows], label=label, linewidth=1.8)
        ax_copies.plot(times, [r.backup_copies_pct for r in rows], label=label, linewidth=1.8)
        ax_lost_nodes.step(times, [r.lost_nodes for r in rows], where="post", label=label, linewidth=1.8)
        ax_lost_bytes.step(times, [r.lost_bytes for r in rows], where="post", label=label, linewidth=1.8)

    ax_backup.set_title("Primary Data Backed Up (at least 1 copy)")
    ax_backup.set_ylabel("Data backed up (%)")
    ax_backup.set_ylim(0, 105)
    ax_backup.grid(True, linestyle="--", alpha=0.5)

    ax_copies.set_title("Target Replicas Completed (all copies)")
    ax_copies.set_ylabel("Target replicas (%)")
    ax_copies.set_ylim(0, 105)
    ax_copies.grid(True, linestyle="--", alpha=0.5)

    ax_lost_nodes.set_title("Permanently Lost Nodes")
    ax_lost_nodes.set_xlabel(f"Time ({unit_label})")
    ax_lost_nodes.set_ylabel("Nodes")
    ax_lost_nodes.yaxis.set_major_locator(MaxNLocator(integer=True))
    ax_lost_nodes.set_ylim(bottom=0)
    ax_lost_nodes.grid(True, linestyle="--", alpha=0.5)

    ax_lost_bytes.set_title("Permanently Lost Data")
    ax_lost_bytes.set_xlabel(f"Time ({unit_label})")
    ax_lost_bytes.set_ylabel("Lost data")
    ax_lost_bytes.yaxis.set_major_formatter(
        FuncFormatter(lambda x, _: format_size(max(0, int(x)), binary=True))
    )
    ax_lost_bytes.set_ylim(bottom=0)
    ax_lost_bytes.grid(True, linestyle="--", alpha=0.5)

    if multi_file:
        for ax in (ax_backup, ax_copies, ax_lost_nodes, ax_lost_bytes):
            ax.legend(loc="best")

    return fig
    

def main():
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
        default= None,
        help="custom legend labels corresponding to the input CSV files",
    )
    parser.add_argument(
        "--time-unit",
        choices=["auto",*TIME_UNITS],
        default="auto",
        help="unit used to scale the time x-axis",
    )
    parser.add_argument(
        "--stacked",
        action="store_true",
        help="render network bandwidth efficiency as a stacked area chart (single CSV only)",
    )
    parser.add_argument(
        "--save",
        default=None,
        help="save the figure to an image file (e.g., metrics.png) instead of only displaying it",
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

    fig = plot(datasets, time_unit=args.time_unit, stacked_net=args.stacked)

    
    output_path = args.save or "backup_metrics.png"

    fig.savefig(output_path, dpi=150)
    print(f"Plot saved to {output_path}")


if __name__ == '__main__':
    main()