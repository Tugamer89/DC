#!/usr/bin/env bash
set -euo pipefail

# Always run from the repository root so `python3 -m p2p_backup.*` resolves cleanly
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${REPO_ROOT}"

OUT_DIR="p2p_backup/results"
mkdir -p "${OUT_DIR}"

SEED=67

echo "============================================================"
echo "Experiment 1: P2P vs Client-Server Architecture (10 years)"
echo "============================================================"
python3 -m p2p_backup.storage p2p_backup/p2p.cfg \
    --max-t "10 years" \
    --monitor-interval "7 days" \
    --seed "${SEED}" \
    --max-uploads 0 \
    --max-downloads 0 \
    --csv "${OUT_DIR}/exp1_p2p_10y.csv"

python3 -m p2p_backup.storage p2p_backup/client_server.cfg \
    --max-t "10 years" \
    --monitor-interval "7 days" \
    --seed "${SEED}" \
    --max-uploads 0 \
    --max-downloads 0 \
    --csv "${OUT_DIR}/exp1_cs_10y.csv"

python3 -m p2p_backup.plot_backup \
    "${OUT_DIR}/exp1_p2p_10y.csv" \
    "${OUT_DIR}/exp1_cs_10y.csv" \
    --labels "P2P (copies=2)" "Client-Server (copies=1)" \
    --time-unit years \
    --save "${OUT_DIR}/exp1_arch_comparison.png"


echo ""
echo "============================================================"
echo "Experiment 2: Initial Startup Transient (Single vs Dynamic)"
echo "============================================================"
python3 -m p2p_backup.storage p2p_backup/p2p.cfg \
    --max-t "2 hours" \
    --monitor-interval "1 minute" \
    --seed "${SEED}" \
    --max-uploads 1 \
    --max-downloads 1 \
    --csv "${OUT_DIR}/exp2_single_2h.csv"

python3 -m p2p_backup.storage p2p_backup/p2p.cfg \
    --max-t "2 hours" \
    --monitor-interval "1 minute" \
    --seed "${SEED}" \
    --max-uploads 0 \
    --max-downloads 0 \
    --csv "${OUT_DIR}/exp2_dynamic_2h.csv"

python3 -m p2p_backup.plot_backup \
    "${OUT_DIR}/exp2_single_2h.csv" \
    "${OUT_DIR}/exp2_dynamic_2h.csv" \
    --labels "Single Stream (max=1)" "Dynamic Parallel (max=0)" \
    --time-unit minutes \
    --save "${OUT_DIR}/exp2_startup_comparison.png"

python3 -m p2p_backup.plot_backup \
    "${OUT_DIR}/exp2_dynamic_2h.csv" \
    --labels "Dynamic Parallel (max=0)" \
    --time-unit minutes \
    --stacked \
    --save "${OUT_DIR}/exp2_dynamic_stacked.png"


echo ""
echo "============================================================"
echo "Experiment 3: Asymmetric Network & Concurrency Levels"
echo "============================================================"
ASYM_CFG="p2p_backup/asymmetric.cfg"

for MAX_CONC in 1 2 0; do
    echo "--- Running asymmetric workload with max_uploads=${MAX_CONC}, max_downloads=${MAX_CONC} ---"
    python3 -m p2p_backup.storage "${ASYM_CFG}" \
        --max-t "60 days" \
        --monitor-interval "6 hours" \
        --seed "${SEED}" \
        --max-uploads "${MAX_CONC}" \
        --max-downloads "${MAX_CONC}" \
        --csv "${OUT_DIR}/exp3_asym_max${MAX_CONC}.csv"
done

python3 -m p2p_backup.plot_backup \
    "${OUT_DIR}/exp3_asym_max1.csv" \
    "${OUT_DIR}/exp3_asym_max2.csv" \
    "${OUT_DIR}/exp3_asym_max0.csv" \
    --labels "1 Stream (max=1)" "2 Streams (max=2)" "Dynamic Saturation (max=0)" \
    --time-unit days \
    --save "${OUT_DIR}/exp3_asymmetric_parallelism.png"


echo ""
echo "============================================================"
echo "Experiment 4: Replication Factor Trade-off (copies = 1, 2, 3)"
echo "============================================================"
for COPIES in 1 2 3; do
    CHURN_CFG="p2p_backup/churn_copies${COPIES}.cfg"

    echo "--- Running high-churn workload with copies=${COPIES} ---"
    python3 -m p2p_backup.storage "${CHURN_CFG}" \
        --max-t "5 years" \
        --monitor-interval "7 days" \
        --seed "${SEED}" \
        --max-uploads 0 \
        --max-downloads 0 \
        --csv "${OUT_DIR}/exp4_copies${COPIES}.csv"
done

python3 -m p2p_backup.plot_backup \
    "${OUT_DIR}/exp4_copies1.csv" \
    "${OUT_DIR}/exp4_copies2.csv" \
    "${OUT_DIR}/exp4_copies3.csv" \
    --labels "copies = 1" "copies = 2" "copies = 3" \
    --time-unit years \
    --save "${OUT_DIR}/exp4_replication_tradeoff.png"


echo ""
echo "============================================================"
echo "Experiment 5: Erasure Coding vs Replication"
echo "============================================================"

python3 -m p2p_backup.storage "p2p_backup/ec_n20_c1.cfg" \
    --max-t "1 year" \
    --monitor-interval "2 days" \
    --seed "${SEED}" \
    --max-uploads 0 \
    --max-downloads 0 \
    --csv "${OUT_DIR}/exp5_ec_n20_c1.csv"

python3 -m p2p_backup.storage "p2p_backup/rep_n10_c2.cfg" \
    --max-t "1 year" \
    --monitor-interval "2 days" \
    --seed "${SEED}" \
    --max-uploads 0 \
    --max-downloads 0 \
    --csv "${OUT_DIR}/exp5_rep_n10_c2.csv"

python3 -m p2p_backup.plot_backup \
    "${OUT_DIR}/exp5_ec_n20_c1.csv" \
    "${OUT_DIR}/exp5_rep_n10_c2.csv" \
    --labels "Erasure Coding (n=20, k=8, copies=1)" "Replication + EC (n=10, k=8, copies=2)" \
    --time-unit days \
    --save "${OUT_DIR}/exp5_ec_vs_replication.png"

echo ""
echo "============================================================"
echo "Experiment 6: Peer Selection Policy (Random vs Smart)"
echo "============================================================"
HETERO_CFG="p2p_backup/heterogeneous.cfg"

for POLICY in random smart; do
    echo "--- Running heterogeneous workload with peer_policy=${POLICY} ---"
    python3 -m p2p_backup.storage "${HETERO_CFG}" \
        --max-t "2 years" \
        --monitor-interval "3 days" \
        --seed "${SEED}" \
        --max-uploads 0 \
        --max-downloads 0 \
        --peer-policy "${POLICY}" \
        --csv "${OUT_DIR}/exp6_policy_${POLICY}.csv"
done

python3 -m p2p_backup.plot_backup \
    "${OUT_DIR}/exp6_policy_random.csv" \
    "${OUT_DIR}/exp6_policy_smart.csv" \
    --labels "Random Selection" "Smart Score (Availability x Durability x Speed)" \
    --time-unit days \
    --save "${OUT_DIR}/exp6_peer_selection.png"

echo ""
echo "All experiments and plots completed! Outputs saved in ${OUT_DIR}/"