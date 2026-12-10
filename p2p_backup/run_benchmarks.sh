#!/usr/bin/env bash
set -euo pipefail

# Always run from the repository root so `python3 -m p2p_backup.*` resolves cleanly
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${REPO_ROOT}"

BASE_SEED="${BASE_SEED:-100}"
NUM_SEEDS="${NUM_SEEDS:-30}"
MAX_JOBS="${MAX_JOBS:-$(nproc 2>/dev/null || getconf _NPROCESSORS_ONLN || echo 4)}"
CSV_DIR="p2p_backup/results/bench_csv"

mkdir -p "${CSV_DIR}"

SEEDS=()
for ((i = 0; i < NUM_SEEDS; i++)); do
    SEEDS+=("$((BASE_SEED + i))")
done

COMMANDS=()

enqueue_sim() {
    local cfg="$1"
    local max_t="$2"
    local interval="$3"
    local max_up="$4"
    local max_down="$5"
    local policy="$6"
    local prefix="$7"

    for seed in "${SEEDS[@]}"; do
        local out_csv="${CSV_DIR}/${prefix}_s${seed}.csv"
        COMMANDS+=(
            "python3 -m p2p_backup.storage '${cfg}' --max-t '${max_t}' --monitor-interval '${interval}' --seed '${seed}' --max-uploads '${max_up}' --max-downloads '${max_down}' --peer-policy '${policy}' --csv '${out_csv}'"
        )
    done
}

# Experiment 1a: P2P vs Client-Server Startup (2 hours)
enqueue_sim "p2p_backup/p2p.cfg" "2 hours" "1 minute" 0 0 "random" "exp1a_p2p"
enqueue_sim "p2p_backup/client_server.cfg" "2 hours" "1 minute" 0 0 "random" "exp1a_cs"

# Experiment 1b: P2P vs Client-Server Long-Term Churn (2 years)
enqueue_sim "p2p_backup/p2p.cfg" "2 years" "2 days" 0 0 "random" "exp1b_p2p"
enqueue_sim "p2p_backup/client_server.cfg" "2 years" "2 days" 0 0 "random" "exp1b_cs"

# Experiment 2: Startup Transient (Single vs Dynamic)
enqueue_sim "p2p_backup/startup_asym.cfg" "130 minutes" "1 minute" 1 1 "random" "exp2_single"
enqueue_sim "p2p_backup/startup_asym.cfg" "130 minutes" "1 minute" 0 0 "random" "exp2_dynamic"

# Experiment 3: Asymmetric Network & Concurrency Levels
enqueue_sim "p2p_backup/asymmetric.cfg" "14 days" "30 minutes" 1 1 "random" "exp3_max1"
enqueue_sim "p2p_backup/asymmetric.cfg" "14 days" "30 minutes" 2 2 "random" "exp3_max2"
enqueue_sim "p2p_backup/asymmetric.cfg" "14 days" "30 minutes" 0 0 "random" "exp3_max0"

# Experiment 4: Replication Factor Trade-off
enqueue_sim "p2p_backup/churn_copies1.cfg" "2 years" "2 days" 0 0 "random" "exp4_copies1"
enqueue_sim "p2p_backup/churn_copies2.cfg" "2 years" "2 days" 0 0 "random" "exp4_copies2"
enqueue_sim "p2p_backup/churn_copies3.cfg" "2 years" "2 days" 0 0 "random" "exp4_copies3"

# Experiment 5: Erasure Coding vs Replication
enqueue_sim "p2p_backup/ec_n20_c1.cfg" "180 days" "1 day" 0 0 "random" "exp5_ec"
enqueue_sim "p2p_backup/rep_n10_c2.cfg" "180 days" "1 day" 0 0 "random" "exp5_rep"

# Experiment 6: Peer Selection Policy
enqueue_sim "p2p_backup/heterogeneous.cfg" "1 year" "2 days" 0 0 "random" "exp6_random"
enqueue_sim "p2p_backup/heterogeneous.cfg" "1 year" "2 days" 0 0 "smart" "exp6_smart"

echo "Running ${#COMMANDS[@]} simulations across ${NUM_SEEDS} seeds (${SEEDS[0]}..${SEEDS[-1]}) using ${MAX_JOBS} parallel workers..."
printf '%s\0' "${COMMANDS[@]}" | xargs -0 -P "${MAX_JOBS}" -n 1 bash -e -c
echo "All CSV logs generated in ${CSV_DIR}/"
echo ""

csv_list() {
    local prefix="$1"
    for seed in "${SEEDS[@]}"; do
        printf '%s\n' "${CSV_DIR}/${prefix}_s${seed}.csv"
    done
}

mapfile -t EXP1A_P2P < <(csv_list "exp1a_p2p")
mapfile -t EXP1A_CS < <(csv_list "exp1a_cs")
mapfile -t EXP1B_P2P < <(csv_list "exp1b_p2p")
mapfile -t EXP1B_CS < <(csv_list "exp1b_cs")
mapfile -t EXP2_SINGLE < <(csv_list "exp2_single")
mapfile -t EXP2_DYN < <(csv_list "exp2_dynamic")
mapfile -t EXP3_M1 < <(csv_list "exp3_max1")
mapfile -t EXP3_M2 < <(csv_list "exp3_max2")
mapfile -t EXP3_M0 < <(csv_list "exp3_max0")
mapfile -t EXP4_C1 < <(csv_list "exp4_copies1")
mapfile -t EXP4_C2 < <(csv_list "exp4_copies2")
mapfile -t EXP4_C3 < <(csv_list "exp4_copies3")
mapfile -t EXP5_EC < <(csv_list "exp5_ec")
mapfile -t EXP5_REP < <(csv_list "exp5_rep")
mapfile -t EXP6_RND < <(csv_list "exp6_random")
mapfile -t EXP6_SMT < <(csv_list "exp6_smart")

python3 -m p2p_backup.benchmark_seeds \
    --caption "*Table 1: Aggregated simulation metrics (\$\\mu \\pm \\sigma\$) across ${NUM_SEEDS} independent random seeds (\$\\text{seed} \\in [${SEEDS[0]}, ${SEEDS[-1]}]\$).* " \
    --group "1a" "P2P (\`copies=2\`, 2 h)" "${EXP1A_P2P[@]}" \
    --group "1a" "Client-Server (\`copies=1\`, 2 h)" "${EXP1A_CS[@]}" \
    --group "1b" "P2P (\`copies=2\`, 2 yr)" "${EXP1B_P2P[@]}" \
    --group "1b" "Client-Server (\`copies=1\`, 2 yr)" "${EXP1B_CS[@]}" \
    --group "2" "Single Stream (\`max=1\`)" "${EXP2_SINGLE[@]}" \
    --group "2" "Dynamic Parallel (\`max=0\`)" "${EXP2_DYN[@]}" \
    --group "3" "Asymmetric (\`max=1\`)" "${EXP3_M1[@]}" \
    --group "3" "Asymmetric (\`max=2\`)" "${EXP3_M2[@]}" \
    --group "3" "Asymmetric (\`max=0\`)" "${EXP3_M0[@]}" \
    --group "4" "Churn (\`copies=1\`)" "${EXP4_C1[@]}" \
    --group "4" "Churn (\`copies=2\`)" "${EXP4_C2[@]}" \
    --group "4" "Churn (\`copies=3\`)" "${EXP4_C3[@]}" \
    --group "5" "Pure EC (\`n=20, k=8, c=1\`)" "${EXP5_EC[@]}" \
    --group "5" "Rep + EC (\`n=10, k=8, c=2\`)" "${EXP5_REP[@]}" \
    --group "6" "Policy: \`random\`" "${EXP6_RND[@]}" \
    --group "6" "Policy: \`smart\`" "${EXP6_SMT[@]}"
