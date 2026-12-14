#!/usr/bin/env bash
set -euo pipefail

# Always run from the repository root so `python3 -m queue_sim.*` resolves cleanly
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${REPO_ROOT}"

# Reproducible multi-seed suite (can be overridden via CLI args, e.g.: ./run_experiments.sh 67 420)
if [ "$#" -gt 0 ]; then
    SEEDS=("$@")
else
    SEEDS=(67 104 314 404 420)
fi

MAX_JOBS="${MAX_JOBS:-$(nproc 2>/dev/null || getconf _NPROCESSORS_ONLN || echo 4)}"

N=20
MU=1.0
MAX_T=100000

OUT_DIR="queue_sim/results"
RAW_DIR="${OUT_DIR}/raw"
PLOT_DIR="${OUT_DIR}/plots"
FIGURES_DIR="queue_sim/figures"

rm -rf "${RAW_DIR}"
mkdir -p "${RAW_DIR}" "${PLOT_DIR}"

COMMANDS=()

enqueue_sim() {
    local csv_file="$1"
    local seed="$2"
    shift 2

    # Each (config, seed) writes to its own file, making parallel xargs completely race-free
    COMMANDS+=(
        "python3 -m queue_sim.queue_sim $* --seed '${seed}' | awk -F': ' '/Average time spent in the system:/ {print \"${seed},\" \$2}' > '${csv_file}'"
    )
}

echo "============================================================"
echo "Queueing all experiments across seeds: ${SEEDS[*]}"
echo "============================================================"

# ------------------------------------------------------------
# Experiment 1: Load Balancing Policies (exp, fifo, n=20)
# ------------------------------------------------------------
for POLICY in "sm_d1:sm:1" "rr:rr:1" "sm_d2:sm:2" "sm_d5:sm:5" "scq:scq:1"; do
    IFS=":" read -r TAG LB D <<< "${POLICY}"
    for LAMBD in 0.5 0.7 0.8 0.9 0.95; do
        for SEED in "${SEEDS[@]}"; do
            enqueue_sim "${RAW_DIR}/exp1_${TAG}_l${LAMBD}_s${SEED}.csv" "${SEED}" \
                --n "${N}" --mu "${MU}" --max-t "${MAX_T}" \
                --lambd "${LAMBD}" --lb "${LB}" --d "${D}" \
                --sched fifo --workload exp
        done
    done
done

# ------------------------------------------------------------
# Experiment 2: Queue Length Tail Distribution (lambda=0.9, n=100)
# ------------------------------------------------------------
for CFG in "sm:1" "rr:1" "sm:2" "sm:5"; do
    IFS=":" read -r LB D <<< "${CFG}"
    for SEED in "${SEEDS[@]}"; do
        QLEN_OUT="${RAW_DIR}/exp2_${LB}_d${D}_s${SEED}.csv"
        COMMANDS+=(
            "python3 -m queue_sim.queue_sim --n 100 --mu '${MU}' --lambd 0.9 --max-t 100000 --warmup 10000 --monitor-interval 2 --lb '${LB}' --d '${D}' --sched fifo --workload exp --seed '${SEED}' --csv-qlen '${QLEN_OUT}' > /dev/null"
        )
    done
done

# ------------------------------------------------------------
# Experiment 3: Scheduling Policies (fifo, sjf, srpt) on sm vs scq
# ------------------------------------------------------------
for LB_CFG in "sm:2" "scq:1"; do
    IFS=":" read -r LB D <<< "${LB_CFG}"
    for LAMBD in 0.7 0.85 0.9 0.95; do
        for SCHED in fifo sjf srpt; do
            for SEED in "${SEEDS[@]}"; do
                enqueue_sim "${RAW_DIR}/exp3_${LB}_l${LAMBD}_${SCHED}_s${SEED}.csv" "${SEED}" \
                    --n "${N}" --mu "${MU}" --max-t "${MAX_T}" \
                    --lambd "${LAMBD}" --lb "${LB}" --d "${D}" \
                    --sched "${SCHED}" --workload exp
            done
        done
    done
done

# ------------------------------------------------------------
# Experiment 4: Weibull Workloads (Service Variance & Arrival Burstiness)
# ------------------------------------------------------------
# 4a: Varying job size shape (k_size) with Poisson arrivals (k_arr = 1.0)
for SHAPE in 2.0 1.0 0.7 0.5; do
    for SCHED in fifo sjf srpt; do
        for SEED in "${SEEDS[@]}"; do
            enqueue_sim "${RAW_DIR}/exp4a_ksize${SHAPE}_${SCHED}_s${SEED}.csv" "${SEED}" \
                --n "${N}" --mu "${MU}" --max-t "${MAX_T}" \
                --lambd 0.85 --lb sm --d 2 \
                --sched "${SCHED}" --workload weibull \
                --arrival-shape 1.0 --size-shape "${SHAPE}"
        done
    done
done

# 4b: Varying arrival shape (k_arr) with Exponential job sizes (k_size = 1.0)
for SHAPE in 2.0 1.0 0.5; do
    for POLICY in "sm_d1:sm:1" "rr:rr:1" "sm_d2:sm:2" "scq:scq:1"; do
        IFS=":" read -r TAG LB D <<< "${POLICY}"
        for SEED in "${SEEDS[@]}"; do
            enqueue_sim "${RAW_DIR}/exp4b_karr${SHAPE}_${TAG}_s${SEED}.csv" "${SEED}" \
                --n "${N}" --mu "${MU}" --max-t "${MAX_T}" \
                --lambd 0.85 --lb "${LB}" --d "${D}" \
                --sched fifo --workload weibull \
                --arrival-shape "${SHAPE}" --size-shape 1.0
        done
    done
done

# ------------------------------------------------------------
# Experiment 5: Real LANL Mustang Trace vs Exponential Baseline (lambda=0.85)
# ------------------------------------------------------------
for WL in exp mustang; do
    for POLICY in "sm_d1:sm:1" "rr:rr:1" "sm_d2:sm:2" "scq:scq:1"; do
        IFS=":" read -r TAG LB D <<< "${POLICY}"
        for SCHED in fifo sjf srpt; do
            for SEED in "${SEEDS[@]}"; do
                enqueue_sim "${RAW_DIR}/exp5_${WL}_${TAG}_${SCHED}_s${SEED}.csv" "${SEED}" \
                    --n "${N}" --mu "${MU}" --max-t "${MAX_T}" \
                    --lambd 0.85 --lb "${LB}" --d "${D}" \
                    --sched "${SCHED}" --workload "${WL}"
            done
        done
    done
done

echo "Running ${#COMMANDS[@]} simulations using ${MAX_JOBS} parallel workers..."
printf '%s\0' "${COMMANDS[@]}" | xargs -0 -P "${MAX_JOBS}" -n 1 bash -e -c
echo "All raw simulation logs generated in ${RAW_DIR}/"

echo ""
echo "============================================================"
echo "Generating plots and Markdown summary tables"
echo "============================================================"
python3 -m queue_sim.plot_queues \
    --raw-dir "${RAW_DIR}" \
    --plot-dir "${PLOT_DIR}" \
    --seeds "${SEEDS[@]}" \
    --scale log

rm -rf "${FIGURES_DIR}"
mkdir -p "${FIGURES_DIR}"
cp "${PLOT_DIR}"/*.png "${FIGURES_DIR}/"

echo ""
echo "All experiments and plots completed!"
echo "  - Raw logs:     ${RAW_DIR}/"
echo "  - All plots:    ${PLOT_DIR}/"
echo "  - Report plots: ${FIGURES_DIR}/"
