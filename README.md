# Distributed Computing — Discrete-Event Simulators

Discrete-event simulation extensions and experimental benchmarks for **P2P Backup** (`p2p_backup`) and **Multi-Server Queueing Systems** (`queue_sim`).

## Repository Structure

```text
.
├── p2p_backup/          # P2P backup simulator package
└── queue_sim/           # Queueing simulator package
```

## Prerequisites

* Python 3.10+
* `humanfriendly`, `matplotlib`, `numpy`

```bash
pip install humanfriendly matplotlib numpy
```

## Running the Simulators

Since both projects are organized as Python packages, run all commands **from the repository root** using `python3 -m` so package imports resolve properly:

```bash
# P2P Backup Simulator
python3 -m p2p_backup.storage --help
python3 -m p2p_backup.storage p2p_backup/p2p.cfg --max-uploads 0 --max-downloads 0 --peer-policy smart

# Multi-Server Queueing Simulator
python3 -m queue_sim.queue_sim --help
python3 -m queue_sim.queue_sim --lb sm --d 2 --sched srpt --workload weibull --arrival-shape 1.0 --size-shape 0.5
```

## Reproducing Experiments & Plots

Automation scripts are provided inside each package directory to execute the multi-seed runs and generate all figures:

```bash
# P2P Backup (time-series figures + 30-seed statistical summary)
./p2p_backup/run_experiments.sh
./p2p_backup/run_benchmarks.sh

# Queueing Systems (multi-seed sweeps + figures)
./queue_sim/run_experiments.sh
```
