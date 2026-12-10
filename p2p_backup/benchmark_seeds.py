#!/usr/bin/env python3

import argparse
import csv
import statistics
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class RunMetrics:
    """Scalar summary metrics extracted from a single simulation CSV log."""

    primary_startup_sec: float | None
    full_startup_sec: float | None
    final_backup_pct: float
    final_copies_pct: float
    lost_nodes: int
    lost_bytes: int
    net_backup_pct: float
    net_restore_pct: float
    net_wasted_pct: float
    net_idle_pct: float


@dataclass(frozen=True)
class MetricSummary:
    """Descriptive statistics aggregated across multiple random seeds."""

    mean: float
    std: float
    count: int


def _parse_optional_float(raw: str | None) -> float | None:
    if raw is None:
        return None
    cleaned = raw.strip()
    if not cleaned or cleaned.lower() in {"none", "nan", "null", "n/a"}:
        return None
    return float(cleaned)


def parse_csv_metrics(csv_path: Path) -> RunMetrics:
    """Read a simulation monitor CSV and extract final and time-averaged metrics."""
    if not csv_path.is_file():
        raise FileNotFoundError(f"CSV file not found: {csv_path}")

    with csv_path.open("r", newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        rows = list(reader)

    if not rows:
        raise ValueError(f"CSV file is empty: {csv_path}")

    time_col = "time" if "time" in rows[0] else "t"
    if time_col not in rows[0]:
        raise ValueError(f"Missing time column ('time' or 't') in {csv_path}")

    prev_t = 0.0
    total_dt = 0.0
    weighted_bkp = 0.0
    weighted_rst = 0.0
    weighted_wst = 0.0
    weighted_idl = 0.0

    primary_startup: float | None = None
    fallback_full_startup: float | None = None

    for row in rows:
        t = float(row[time_col])
        bkp_pct = float(row["backup_pct"])
        copies_pct = float(row["backup_copies_pct"])

        if primary_startup is None and bkp_pct >= 100.0 - 1e-9:
            primary_startup = t
        if fallback_full_startup is None and copies_pct >= 100.0 - 1e-9:
            fallback_full_startup = t

        dt = t - prev_t
        if dt > 0.0:
            weighted_bkp += float(row["net_backup_pct"]) * dt
            weighted_rst += float(row["net_restore_pct"]) * dt
            weighted_wst += float(row["net_wasted_pct"]) * dt
            weighted_idl += float(row["net_idle_pct"]) * dt
            total_dt += dt
        prev_t = t

    last = rows[-1]
    if "startup_time" in last:
        full_startup = _parse_optional_float(last["startup_time"])
    else:
        full_startup = fallback_full_startup

    if total_dt > 0.0:
        avg_bkp = weighted_bkp / total_dt
        avg_rst = weighted_rst / total_dt
        avg_wst = weighted_wst / total_dt
        avg_idl = weighted_idl / total_dt
    else:
        n = len(rows)
        avg_bkp = sum(float(r["net_backup_pct"]) for r in rows) / n
        avg_rst = sum(float(r["net_restore_pct"]) for r in rows) / n
        avg_wst = sum(float(r["net_wasted_pct"]) for r in rows) / n
        avg_idl = sum(float(r["net_idle_pct"]) for r in rows) / n

    return RunMetrics(
        primary_startup_sec=primary_startup,
        full_startup_sec=full_startup,
        final_backup_pct=float(last["backup_pct"]),
        final_copies_pct=float(last["backup_copies_pct"]),
        lost_nodes=int(float(last["lost_nodes"])),
        lost_bytes=int(float(last["lost_bytes"])),
        net_backup_pct=avg_bkp,
        net_restore_pct=avg_rst,
        net_wasted_pct=avg_wst,
        net_idle_pct=avg_idl,
    )


def summarize(values: list[float]) -> MetricSummary | None:
    """Compute mean and sample standard deviation for a non-empty list."""
    if not values:
        return None
    std = statistics.stdev(values) if len(values) > 1 else 0.0
    return MetricSummary(
        mean=statistics.fmean(values),
        std=std,
        count=len(values),
    )


def _fmt_mean_std(summary: MetricSummary | None, decimals: int = 2) -> str:
    if summary is None:
        return "N/A"
    fmt = f".{decimals}f"
    return f"${summary.mean:{fmt}} \\pm {summary.std:{fmt}}$"


def _fmt_compact_duration(summary: MetricSummary | None, total_seeds: int) -> str:
    if summary is None:
        return "N/A"

    seconds = round(summary.mean)
    if seconds < 60:
        text = f"{seconds}s"
    elif seconds < 3600:
        minutes, rem_s = divmod(seconds, 60)
        text = f"{minutes}m {rem_s}s" if rem_s else f"{minutes}m"
    elif seconds < 86400:
        hours, rem_s = divmod(seconds, 3600)
        minutes = round(rem_s / 60)
        if minutes == 60:
            hours += 1
            minutes = 0
        text = f"{hours}h {minutes}m" if minutes else f"{hours}h"
    else:
        days, rem_s = divmod(seconds, 86400)
        hours = round(rem_s / 3600)
        if hours == 24:
            days += 1
            hours = 0
        text = f"{days}d {hours}h" if hours else f"{days}d"

    if summary.count < total_seeds:
        text += f" ({summary.count}/{total_seeds})"
    return text


def format_markdown_row(exp_id: str, label: str, runs: list[RunMetrics]) -> str:
    """Format a single Markdown table row for an experimental configuration."""
    total_seeds = len(runs)
    zero_loss_seeds = sum(1 for r in runs if r.lost_nodes == 0)

    s_backup = summarize([r.final_backup_pct for r in runs])
    s_copies = summarize([r.final_copies_pct for r in runs])
    s_lost_nodes = summarize([float(r.lost_nodes) for r in runs])
    s_prim_startup = summarize([r.primary_startup_sec for r in runs if r.primary_startup_sec is not None])
    s_full_startup = summarize([r.full_startup_sec for r in runs if r.full_startup_sec is not None])
    s_net_bkp = summarize([r.net_backup_pct for r in runs])
    s_net_rst = summarize([r.net_restore_pct for r in runs])
    s_net_wst = summarize([r.net_wasted_pct for r in runs])

    prim_str = _fmt_compact_duration(s_prim_startup, total_seeds)
    full_str = _fmt_compact_duration(s_full_startup, total_seeds)
    if prim_str == "N/A" and full_str == "N/A":
        startup_cell = "N/A"
    else:
        startup_cell = f"{prim_str} / {full_str}"

    if s_net_bkp and s_net_rst and s_net_wst:
        bw_cell = f"{s_net_bkp.mean:.2f} / {s_net_rst.mean:.2f} / {s_net_wst.mean:.2f}"
    else:
        bw_cell = "N/A"

    return (
        f"| **{exp_id}** | {label} | {_fmt_mean_std(s_backup)} | {_fmt_mean_std(s_copies)} | "
        f"{_fmt_mean_std(s_lost_nodes)} | {zero_loss_seeds}/{total_seeds} | "
        f"{startup_cell} | {bw_cell} |"
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
        description="Aggregate multi-seed scalar statistics from P2P backup CSV logs into a Markdown table.",
    )
    parser.add_argument(
        "--caption",
        type=str,
        default=None,
        help="optional italic caption printed below the Markdown table",
    )
    parser.add_argument(
        "--group",
        action="append",
        nargs="+",
        metavar=("EXP_ID", "ARGS"),
        required=True,
        help="experiment ID, configuration label, and one or more CSV paths (repeatable)",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()

    header = (
        "| Exp. | Configuration | Final Primary Coverage (%) | Final Target Replicas (%) | "
        "Lost Nodes ($\\mu \\pm \\sigma$) | Zero-Loss Seeds | Startup (`Primary` / `Full`) | "
        "Avg. Bandwidth (`Bkp` / `Rst` / `Wst` %) |"
    )
    separator = "| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |"

    print(header)
    print(separator)

    seed_count = 0
    for group_tokens in args.group:
        if len(group_tokens) < 3:
            raise ValueError(
                f"--group requires EXP_ID, LABEL, and at least one CSV file (got: {group_tokens})"
            )
        exp_id = group_tokens[0]
        label = group_tokens[1]
        csv_paths = [Path(p) for p in group_tokens[2:]]
        runs = [parse_csv_metrics(path) for path in csv_paths]
        seed_count = len(runs)
        print(format_markdown_row(exp_id, label, runs))

    caption = args.caption or (
        f"*Table 1: Aggregated simulation metrics ($\\mu \\pm \\sigma$) across {seed_count} independent random seeds.*"
    )
    print()
    print(caption)


if __name__ == "__main__":
    main()
