#!/usr/bin/env bash
set -euo pipefail

# Always run from the repository root so `python3 -m p2p_backup.*` resolves cleanly
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${REPO_ROOT}"

ALL_SEEDS=(67 104 314 404 420)

# Seeds whose plots will be copied into p2p_backup/figures/ for the Markdown report.
# Can be overridden via CLI arguments, e.g.: ./run_experiments.sh 67 420
if [ "$#" -gt 0 ]; then
    SELECTED_SEEDS=("$@")
else
    SELECTED_SEEDS=(67 420)
fi

OUT_DIR="p2p_backup/results"
CSV_DIR="${OUT_DIR}/csv"
PLOT_DIR="${OUT_DIR}/plots"
FIGURES_DIR="p2p_backup/figures"

mkdir -p "${CSV_DIR}" "${PLOT_DIR}"

for SEED in "${ALL_SEEDS[@]}"; do
    echo ""
    echo "============================================================"
    echo "Experiments with seed ${SEED}"
    echo "============================================================"

    echo ""
    echo "============================================================"
    echo "Experiment 1a: P2P vs Client-Server Startup (2 hours)"
    echo "============================================================"
    python3 -m p2p_backup.storage p2p_backup/p2p.cfg \
        --max-t "2 hours" \
        --monitor-interval "1 minute" \
        --seed "${SEED}" \
        --max-uploads 0 \
        --max-downloads 0 \
        --csv "${CSV_DIR}/exp1a_p2p_startup_s${SEED}.csv"

    python3 -m p2p_backup.storage p2p_backup/client_server.cfg \
        --max-t "2 hours" \
        --monitor-interval "1 minute" \
        --seed "${SEED}" \
        --max-uploads 0 \
        --max-downloads 0 \
        --csv "${CSV_DIR}/exp1a_cs_startup_s${SEED}.csv"

    python3 -m p2p_backup.plot_backup \
        "${CSV_DIR}/exp1a_p2p_startup_s${SEED}.csv" \
        "${CSV_DIR}/exp1a_cs_startup_s${SEED}.csv" \
        --labels "P2P (copies=2)" "Client-Server (copies=1)" \
        --time-unit minutes \
        --net-scale logit \
        --backup-scale linear \
        --save "${PLOT_DIR}/exp1a_arch_startup_s${SEED}.png"

    echo ""
    echo "============================================================"
    echo "Experiment 1b: P2P vs Client-Server Long-Term Churn (2 years)"
    echo "============================================================"
    python3 -m p2p_backup.storage p2p_backup/p2p.cfg \
        --max-t "2 years" \
        --monitor-interval "2 days" \
        --seed "${SEED}" \
        --max-uploads 0 \
        --max-downloads 0 \
        --csv "${CSV_DIR}/exp1b_p2p_2y_s${SEED}.csv"

    python3 -m p2p_backup.storage p2p_backup/client_server.cfg \
        --max-t "2 years" \
        --monitor-interval "2 days" \
        --seed "${SEED}" \
        --max-uploads 0 \
        --max-downloads 0 \
        --csv "${CSV_DIR}/exp1b_cs_2y_s${SEED}.csv"

    python3 -m p2p_backup.plot_backup \
        "${CSV_DIR}/exp1b_p2p_2y_s${SEED}.csv" \
        "${CSV_DIR}/exp1b_cs_2y_s${SEED}.csv" \
        --labels "P2P (copies=2)" "Client-Server (copies=1)" \
        --time-unit days \
        --net-scale logit \
        --backup-scale linear \
        --save "${PLOT_DIR}/exp1b_arch_churn_s${SEED}.png"


    echo ""
    echo "============================================================"
    echo "Experiment 2: Initial Startup Transient (Single vs Dynamic)"
    echo "============================================================"
    python3 -m p2p_backup.storage p2p_backup/startup_asym.cfg \
        --max-t "130 minutes" \
        --monitor-interval "1 minute" \
        --seed "${SEED}" \
        --max-uploads 1 \
        --max-downloads 1 \
        --csv "${CSV_DIR}/exp2_single_s${SEED}.csv"

    python3 -m p2p_backup.storage p2p_backup/startup_asym.cfg \
        --max-t "130 minutes" \
        --monitor-interval "1 minute" \
        --seed "${SEED}" \
        --max-uploads 0 \
        --max-downloads 0 \
        --csv "${CSV_DIR}/exp2_dynamic_s${SEED}.csv"

    python3 -m p2p_backup.plot_backup \
        "${CSV_DIR}/exp2_single_s${SEED}.csv" \
        "${CSV_DIR}/exp2_dynamic_s${SEED}.csv" \
        --labels "Single Stream (max=1)" "Dynamic Parallel (max=0)" \
        --time-unit minutes \
        --net-scale linear \
        --backup-scale linear \
        --save "${PLOT_DIR}/exp2_startup_comparison_s${SEED}.png"


    echo ""
    echo "============================================================"
    echo "Experiment 3: Asymmetric Network & Concurrency Levels"
    echo "============================================================"
    ASYM_CFG="p2p_backup/asymmetric.cfg"

    for MAX_CONC in 1 2 0; do
        echo "--- Running asymmetric workload with max_uploads=${MAX_CONC}, max_downloads=${MAX_CONC} ---"
        python3 -m p2p_backup.storage "${ASYM_CFG}" \
            --max-t "14 days" \
            --monitor-interval "30 minutes" \
            --seed "${SEED}" \
            --max-uploads "${MAX_CONC}" \
            --max-downloads "${MAX_CONC}" \
            --csv "${CSV_DIR}/exp3_asym_max${MAX_CONC}_s${SEED}.csv"
    done

    python3 -m p2p_backup.plot_backup \
        "${CSV_DIR}/exp3_asym_max1_s${SEED}.csv" \
        "${CSV_DIR}/exp3_asym_max2_s${SEED}.csv" \
        "${CSV_DIR}/exp3_asym_max0_s${SEED}.csv" \
        --labels "1 Stream (max=1)" "2 Streams (max=2)" "Dynamic Saturation (max=0)" \
        --time-unit days \
        --no-net \
        --backup-scale linear \
        --save "${PLOT_DIR}/exp3_asymmetric_parallelism_s${SEED}.png"


    echo ""
    echo "============================================================"
    echo "Experiment 4: Replication Factor Trade-off (copies = 1, 2, 3)"
    echo "============================================================"
    for COPIES in 1 2 3; do
        CHURN_CFG="p2p_backup/churn_copies${COPIES}.cfg"

        echo "--- Running high-churn workload with copies=${COPIES} ---"
        python3 -m p2p_backup.storage "${CHURN_CFG}" \
            --max-t "2 years" \
            --monitor-interval "2 days" \
            --seed "${SEED}" \
            --max-uploads 0 \
            --max-downloads 0 \
            --csv "${CSV_DIR}/exp4_copies${COPIES}_s${SEED}.csv"
    done

    python3 -m p2p_backup.plot_backup \
        "${CSV_DIR}/exp4_copies1_s${SEED}.csv" \
        "${CSV_DIR}/exp4_copies2_s${SEED}.csv" \
        "${CSV_DIR}/exp4_copies3_s${SEED}.csv" \
        --labels "copies = 1" "copies = 2" "copies = 3" \
        --time-unit days \
        --no-net \
        --backup-scale linear \
        --save "${PLOT_DIR}/exp4_replication_tradeoff_s${SEED}.png"


    echo ""
    echo "============================================================"
    echo "Experiment 5: Erasure Coding vs Replication"
    echo "============================================================"
    python3 -m p2p_backup.storage "p2p_backup/ec_n20_c1.cfg" \
        --max-t "180 days" \
        --monitor-interval "1 day" \
        --seed "${SEED}" \
        --max-uploads 0 \
        --max-downloads 0 \
        --csv "${CSV_DIR}/exp5_ec_n20_c1_s${SEED}.csv"

    python3 -m p2p_backup.storage "p2p_backup/rep_n10_c2.cfg" \
        --max-t "180 days" \
        --monitor-interval "1 day" \
        --seed "${SEED}" \
        --max-uploads 0 \
        --max-downloads 0 \
        --csv "${CSV_DIR}/exp5_rep_n10_c2_s${SEED}.csv"

    python3 -m p2p_backup.plot_backup \
        "${CSV_DIR}/exp5_ec_n20_c1_s${SEED}.csv" \
        "${CSV_DIR}/exp5_rep_n10_c2_s${SEED}.csv" \
        --labels "Erasure Coding (n=20, k=8, copies=1)" "Replication + EC (n=10, k=8, copies=2)" \
        --time-unit days \
        --net-scale logit \
        --backup-scale logit \
        --save "${PLOT_DIR}/exp5_ec_vs_replication_s${SEED}.png"


    echo ""
    echo "============================================================"
    echo "Experiment 6: Peer Selection Policy (Random vs Smart)"
    echo "============================================================"
    HETERO_CFG="p2p_backup/heterogeneous.cfg"

    for POLICY in random smart; do
        echo "--- Running heterogeneous workload with peer_policy=${POLICY} ---"
        python3 -m p2p_backup.storage "${HETERO_CFG}" \
            --max-t "1 year" \
            --monitor-interval "2 days" \
            --seed "${SEED}" \
            --max-uploads 0 \
            --max-downloads 0 \
            --peer-policy "${POLICY}" \
            --csv "${CSV_DIR}/exp6_policy_${POLICY}_s${SEED}.csv"
    done

    python3 -m p2p_backup.plot_backup \
        "${CSV_DIR}/exp6_policy_random_s${SEED}.csv" \
        "${CSV_DIR}/exp6_policy_smart_s${SEED}.csv" \
        --labels "Random Selection" "Smart Score" \
        --time-unit days \
        --net-scale logit \
        --backup-scale logit \
        --save "${PLOT_DIR}/exp6_peer_selection_s${SEED}.png"

done

echo ""
echo "============================================================"
echo "Copying plots for selected seeds (${SELECTED_SEEDS[*]}) to ${FIGURES_DIR}/"
echo "============================================================"
rm -rf "${FIGURES_DIR}"
mkdir -p "${FIGURES_DIR}"

for SEED in "${SELECTED_SEEDS[@]}"; do
    if compgen -G "${PLOT_DIR}/*_s${SEED}.png" > /dev/null; then
        cp "${PLOT_DIR}"/*_s"${SEED}".png "${FIGURES_DIR}/"
    else
        echo "Warning: no plots found for seed ${SEED} in ${PLOT_DIR}/" >&2
    fi
done

echo ""
echo "All experiments and plots completed!"
echo "  - CSVs:         ${CSV_DIR}/"
echo "  - All plots:    ${PLOT_DIR}/"
echo "  - Report plots: ${FIGURES_DIR}/"
