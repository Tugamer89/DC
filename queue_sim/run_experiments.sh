#!/usr/bin/env bash
set -euo pipefail

# Always run from the repository root so `python3 -m queue_sim.*` resolves cleanly
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${REPO_ROOT}"

OUT_DIR="queue_sim/results"
mkdir -p "${OUT_DIR}"

SEEDS=(10 20 30 40 50)
N=20
MU=1.0
MAX_T=200000

run_and_record() {
    local csv_file="$1"
    local seed="$2"
    shift 2

    local output
    output=$(python3 -m queue_sim.queue_sim "$@" --seed "${seed}")
    local w_val
    w_val=$(echo "${output}" | awk -F': ' '/Average time spent in the system:/ {print $2}')
    echo "${seed},${w_val}" >> "${csv_file}"
}

echo "============================================================"
echo "Experiment 1: Load Balancing Policies (exp, fifo, n=${N})"
echo "============================================================"
EXP1_SUMMARY="${OUT_DIR}/exp1_summary.csv"
echo "policy,lambd,mean_w,std_w" > "${EXP1_SUMMARY}"

for POLICY in "sm_d1:sm:1" "rr:rr:1" "sm_d2:sm:2" "sm_d5:sm:5" "scq:scq:1"; do
    IFS=":" read -r TAG LB D <<< "${POLICY}"
    for LAMBD in 0.5 0.7 0.85 0.95; do
        RAW_CSV="${OUT_DIR}/exp1_${TAG}_l${LAMBD}.csv"
        echo "seed,w" > "${RAW_CSV}"
        echo "--- Running lb=${LB} (d=${D}), lambda=${LAMBD} across ${#SEEDS[@]} seeds ---"
        for SEED in "${SEEDS[@]}"; do
            run_and_record "${RAW_CSV}" "${SEED}" \
                --n "${N}" --mu "${MU}" --max-t "${MAX_T}" \
                --lambd "${LAMBD}" --lb "${LB}" --d "${D}" \
                --sched fifo --workload exp
        done
    done
done

python3 - "${OUT_DIR}" "${EXP1_SUMMARY}" << 'EOF'
import csv, os, statistics, sys
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

out_dir, summary_path = sys.argv[1], sys.argv[2]
policies = [
    ("sm_d1", "Supermarket (d=1, Random)"),
    ("rr", "Round Robin"),
    ("sm_d2", "Supermarket (d=2)"),
    ("sm_d5", "Supermarket (d=5)"),
    ("scq", "Single Central Queue"),
]
lambdas = [0.5, 0.7, 0.85, 0.95]

fig, ax = plt.subplots(figsize=(9, 5.5), constrained_layout=True)

with open(summary_path, "a", newline="") as sf:
    writer = csv.writer(sf)
    print("\n[Experiment 1 Summary: Average System Time W (Mean +/- SD)]")
    for tag, label in policies:
        means, stds = [], []
        for l in lambdas:
            raw_file = os.path.join(out_dir, f"exp1_{tag}_l{l}.csv")
            with open(raw_file) as rf:
                vals = [float(r["w"]) for r in csv.DictReader(rf)]
            m = statistics.mean(vals)
            s = statistics.stdev(vals) if len(vals) > 1 else 0.0
            means.append(m)
            stds.append(s)
            writer.writerow([tag, l, f"{m:.6f}", f"{s:.6f}"])
            print(f"  {label:<26} | lambda={l:<4} -> W = {m:.4f} +/- {s:.4f}")
        ax.errorbar(lambdas, means, yerr=stds, marker="o", capsize=4, linewidth=1.8, label=label)

ax.set_yscale("log")
ax.set_title("Load Balancing Policies Comparison (Exponential Workload, FIFO, n=20)")
ax.set_xlabel("Arrival rate per server (lambda)")
ax.set_ylabel("Mean time in system W (log scale)")
ax.grid(True, which="both", linestyle="--", alpha=0.5)
ax.legend(loc="upper left")
plot_path = os.path.join(out_dir, "exp1_load_balancing.png")
fig.savefig(plot_path, dpi=150)
print(f"Plot saved to {plot_path}")
EOF


echo ""
echo "============================================================"
echo "Experiment 2: Scheduling Policies (fifo, sjf, srpt)"
echo "============================================================"
EXP2_SUMMARY="${OUT_DIR}/exp2_summary.csv"
echo "lb,lambd,sched,mean_w,std_w" > "${EXP2_SUMMARY}"

for LB_CFG in "sm:2" "scq:1"; do
    IFS=":" read -r LB D <<< "${LB_CFG}"
    for LAMBD in 0.7 0.9 0.95; do
        for SCHED in fifo sjf srpt; do
            RAW_CSV="${OUT_DIR}/exp2_${LB}_l${LAMBD}_${SCHED}.csv"
            echo "seed,w" > "${RAW_CSV}"
            echo "--- Running lb=${LB} (d=${D}), lambda=${LAMBD}, sched=${SCHED} ---"
            for SEED in "${SEEDS[@]}"; do
                run_and_record "${RAW_CSV}" "${SEED}" \
                    --n "${N}" --mu "${MU}" --max-t "${MAX_T}" \
                    --lambd "${LAMBD}" --lb "${LB}" --d "${D}" \
                    --sched "${SCHED}" --workload exp
            done
        done
    done
done

python3 - "${OUT_DIR}" "${EXP2_SUMMARY}" << 'EOF'
import csv, os, statistics, sys
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

out_dir, summary_path = sys.argv[1], sys.argv[2]
lbs = [("sm", "Supermarket (d=2)"), ("scq", "Single Central Queue")]
lambdas = [0.7, 0.9, 0.95]
scheds = [("fifo", "FIFO"), ("sjf", "SJF"), ("srpt", "SRPT")]

fig, axes = plt.subplots(1, 2, figsize=(12, 5), sharey=True, constrained_layout=True)

with open(summary_path, "a", newline="") as sf:
    writer = csv.writer(sf)
    print("\n[Experiment 2 Summary: Scheduling Policies W (Mean +/- SD)]")
    for ax, (lb, lb_title) in zip(axes, lbs):
        for sched, sched_label in scheds:
            means, stds = [], []
            for l in lambdas:
                raw_file = os.path.join(out_dir, f"exp2_{lb}_l{l}_{sched}.csv")
                with open(raw_file) as rf:
                    vals = [float(r["w"]) for r in csv.DictReader(rf)]
                m = statistics.mean(vals)
                s = statistics.stdev(vals) if len(vals) > 1 else 0.0
                means.append(m)
                stds.append(s)
                writer.writerow([lb, l, sched, f"{m:.6f}", f"{s:.6f}"])
                print(f"  {lb_title:<22} | lambda={l:<4} | {sched_label:<4} -> W = {m:.4f} +/- {s:.4f}")
            ax.errorbar(lambdas, means, yerr=stds, marker="o", capsize=4, linewidth=1.8, label=sched_label)
        ax.set_title(lb_title)
        ax.set_xlabel("Arrival rate per server (lambda)")
        ax.grid(True, linestyle="--", alpha=0.5)
        ax.legend(loc="upper left")

axes[0].set_ylabel("Mean time in system W")
fig.suptitle("Scheduling Policies under High Load (Exponential Workload, n=20)")
plot_path = os.path.join(out_dir, "exp2_scheduling.png")
fig.savefig(plot_path, dpi=150)
print(f"Plot saved to {plot_path}")
EOF


echo ""
echo "============================================================"
echo "Experiment 3: Realistic Workloads (Weibull & Mustang, lambda=0.85)"
echo "============================================================"
EXP3_SUMMARY="${OUT_DIR}/exp3_summary.csv"
echo "workload,sched,mean_w,std_w" > "${EXP3_SUMMARY}"
LAMBD_W=0.85

for WL_CFG in "weibull_k2:weibull:2.0" "exp:exp:1.0" "weibull_k05:weibull:0.5" "mustang:mustang:1.0"; do
    IFS=":" read -r WTAG WL SHAPE <<< "${WL_CFG}"
    for SCHED in fifo sjf srpt; do
        RAW_CSV="${OUT_DIR}/exp3_${WTAG}_${SCHED}.csv"
        echo "seed,w" > "${RAW_CSV}"
        echo "--- Running workload=${WTAG}, sched=${SCHED} (lambda=${LAMBD_W}, sm d=2) ---"
        for SEED in "${SEEDS[@]}"; do
            if [[ "${WL}" == "weibull" ]]; then
                run_and_record "${RAW_CSV}" "${SEED}" \
                    --n "${N}" --mu "${MU}" --max-t "${MAX_T}" \
                    --lambd "${LAMBD_W}" --lb sm --d 2 \
                    --sched "${SCHED}" --workload weibull --size-shape "${SHAPE}"
            else
                run_and_record "${RAW_CSV}" "${SEED}" \
                    --n "${N}" --mu "${MU}" --max-t "${MAX_T}" \
                    --lambd "${LAMBD_W}" --lb sm --d 2 \
                    --sched "${SCHED}" --workload "${WL}"
            fi
        done
    done
done

python3 - "${OUT_DIR}" "${EXP3_SUMMARY}" << 'EOF'
import csv, os, statistics, sys
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

out_dir, summary_path = sys.argv[1], sys.argv[2]
workloads = [
    ("weibull_k2", "Weibull\n(k=2.0)"),
    ("exp", "Exponential\n(k=1.0)"),
    ("weibull_k05", "Weibull Heavy\n(k=0.5)"),
    ("mustang", "LANL Mustang\nTrace"),
]
scheds = [("fifo", "FIFO"), ("sjf", "SJF"), ("srpt", "SRPT")]

results = {s: [] for s, _ in scheds}
errors = {s: [] for s, _ in scheds}

with open(summary_path, "a", newline="") as sf:
    writer = csv.writer(sf)
    print("\n[Experiment 3 Summary: Realistic Workloads at lambda=0.85, sm d=2 (Mean +/- SD)]")
    for wtag, wlabel in workloads:
        w_means = {}
        for sched, slabel in scheds:
            raw_file = os.path.join(out_dir, f"exp3_{wtag}_{sched}.csv")
            with open(raw_file) as rf:
                vals = [float(r["w"]) for r in csv.DictReader(rf)]
            m = statistics.mean(vals)
            s = statistics.stdev(vals) if len(vals) > 1 else 0.0
            results[sched].append(m)
            errors[sched].append(s)
            w_means[sched] = m
            writer.writerow([wtag, sched, f"{m:.6f}", f"{s:.6f}"])
            print(f"  {wtag:<12} | {slabel:<4} -> W = {m:.4f} +/- {s:.4f}")
        gain = 100.0 * (1.0 - w_means["srpt"] / w_means["fifo"])
        print(f"    => SRPT reduction vs FIFO for {wtag}: {gain:.2f}%")

x = np.arange(len(workloads))
width = 0.25
fig, ax = plt.subplots(figsize=(10, 5.5), constrained_layout=True)

for idx, (sched, slabel) in enumerate(scheds):
    ax.bar(x + (idx - 1) * width, results[sched], width, yerr=errors[sched], capsize=4, label=slabel)

ax.set_yscale("log")
ax.set_xticks(x)
ax.set_xticklabels([lbl for _, lbl in workloads])
ax.set_ylabel("Mean time in system W (log scale)")
ax.set_title("Impact of Realistic Workloads and Scheduling (lambda=0.85, sm d=2, n=20)")
ax.grid(True, which="both", axis="y", linestyle="--", alpha=0.5)
ax.legend()
plot_path = os.path.join(out_dir, "exp3_workloads.png")
fig.savefig(plot_path, dpi=150)
print(f"Plot saved to {plot_path}")
EOF


echo ""
echo "============================================================"
echo "Experiment 4: Queue Length Tail Distribution (lambda=0.9, n=100)"
echo "============================================================"
QLEN_CSV="${OUT_DIR}/exp4_qlen.csv"
rm -f "${QLEN_CSV}"

for CFG in "sm:1" "rr:1" "sm:2" "sm:5"; do
    IFS=":" read -r LB D <<< "${CFG}"
    TMP_QLEN="${OUT_DIR}/tmp_qlen_${LB}_d${D}.csv"
    rm -f "${TMP_QLEN}"
    echo "--- Sampling queue lengths for lb=${LB}, d=${D} ---"
    python3 -m queue_sim.queue_sim \
        --n 100 --mu 1.0 --lambd 0.9 --max-t 100000 --warmup 10000 \
        --monitor-interval 2 --lb "${LB}" --d "${D}" --seed 10 \
        --csv-qlen "${TMP_QLEN}" > /dev/null
    awk -v tag="${LB}_d${D}" -F',' '{print tag "," $3 "," $4}' "${TMP_QLEN}" >> "${QLEN_CSV}"
    rm -f "${TMP_QLEN}"
done

python3 - "${QLEN_CSV}" "${OUT_DIR}/exp4_qlen_tail.png" << 'EOF'
import collections, csv, sys
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

qlen_csv, plot_path = sys.argv[1], sys.argv[2]
data = collections.defaultdict(list)
with open(qlen_csv) as f:
    for tag, size, frac in csv.reader(f):
        data[tag].append((int(size), float(frac)))

labels = {
    "sm_d1": "Supermarket (d=1, Random)",
    "rr_d1": "Round Robin",
    "sm_d2": "Supermarket (d=2)",
    "sm_d5": "Supermarket (d=5)",
}

fig, ax = plt.subplots(figsize=(8.5, 5), constrained_layout=True)
for tag, label in labels.items():
    pts = sorted(data[tag])
    xs, ys = zip(*pts)
    ax.plot(xs, ys, marker="o", markersize=4, linewidth=1.8, label=label)

ax.set_title("Fraction of Queues with Length >= i (lambda=0.9, n=100)")
ax.set_xlabel("Queue length i")
ax.set_ylabel("Fraction of queues with length >= i")
ax.set_xlim(1, 14)
ax.set_ylim(0, 1.05)
ax.grid(True, linestyle="--", alpha=0.5)
ax.legend()
fig.savefig(plot_path, dpi=150)
print(f"Plot saved to {plot_path}")
EOF

echo ""
echo "All queue simulation experiments completed! Outputs saved in ${OUT_DIR}/"