#!/usr/bin/env python3
import math
import os
import re
import subprocess
import sys
from pathlib import Path

# file scritto da gemini e corretto manualmente per verificare il corretto funzionamento di queue_sim.py
# TODO: decidere se tenerlo o toglierlo

def get_sim_command():
    """Rileva automaticamente come invocare queue_sim.py in base alla directory corrente."""
    env = os.environ.copy()
    if Path("queue_sim.py").exists():
        parent = str(Path.cwd().parent)
        env["PYTHONPATH"] = f"{parent}:{env.get('PYTHONPATH', '')}"
        return [sys.executable, "queue_sim.py"], env
    if Path("queue_sim/queue_sim.py").exists():
        return [sys.executable, "-m", "queue_sim.queue_sim"], env
    raise FileNotFoundError("Impossibile trovare queue_sim.py nella directory corrente o in queue_sim/.")


CMD_BASE, ENV = get_sim_command()


def run_sim(**kwargs):
    """Esegue una singola simulazione ed estrae il tempo medio nel sistema W."""
    cmd = list(CMD_BASE)
    for k, v in kwargs.items():
        flag = f"--{k.replace('_', '-')}"
        cmd.extend([flag, str(v)])

    res = subprocess.run(cmd, env=ENV, capture_output=True, text=True, check=True)
    match = re.search(r"Average time spent in the system:\s*([0-9.eE+-]+)", res.stdout)
    if not match:
        raise RuntimeError(f"Output inatteso da {' '.join(cmd)}:\n{res.stdout}\n{res.stderr}")
    return float(match.group(1))


def theoretical_mm1(lambd, mu=1.0):
    """Tempo medio nel sistema W per una coda M/M/1."""
    return 1.0 / (mu - lambd)


def theoretical_erlang_c(n, lambd, mu=1.0):
    """Tempo medio nel sistema W per una coda M/M/n (Single Central Queue FIFO)."""
    rho = lambd / mu
    a = n * rho  # carico offerto totale
    sum_terms = sum((a**k) / math.factorial(k) for k in range(n))
    last_term = (a**n) / (math.factorial(n) * (1.0 - rho))
    p0 = 1.0 / (sum_terms + last_term)
    prob_wait = last_term * p0
    wq = prob_wait / (n * mu * (1.0 - rho))
    return (1.0 / mu) + wq


def check(condition, label, details=""):
    status = "PASS" if condition else "FAIL"
    print(f"[{status}] {label} {details}")
    return condition


def main():
    all_passed = True
    print("=== 1. VERIFICA BASELINE TEORICHE (M/M/1 & ERLANG-C) ===")
    w_mm1 = run_sim(n=1, d=1, lambd=0.7, mu=1.0, lb="sm", sched="fifo", workload="exp", max_t=300_000, seed=1)
    exp_mm1 = theoretical_mm1(0.7, 1.0)
    all_passed &= check(
        abs(w_mm1 - exp_mm1) / exp_mm1 < 0.03,
        "M/M/1 (n=1, lb=sm, d=1)",
        f"-> Simulato: {w_mm1:.4f}, Teorico: {exp_mm1:.4f}",
    )

    w_scq = run_sim(n=10, lambd=0.8, mu=1.0, lb="scq", sched="fifo", workload="exp", max_t=200_000, seed=1)
    exp_scq = theoretical_erlang_c(10, 0.8, 1.0)
    all_passed &= check(
        abs(w_scq - exp_scq) / exp_scq < 0.03,
        "M/M/n Erlang-C (n=10, lb=scq)",
        f"-> Simulato: {w_scq:.4f}, Teorico: {exp_scq:.4f}",
    )

    print("\n=== 2. GERARCHIA LOAD BALANCING (n=10, lambd=0.85, FIFO, EXP) ===")
    common_lb = dict(n=10, lambd=0.85, mu=1.0, sched="fifo", workload="exp", max_t=150_000, seed=42)
    w_d1 = run_sim(**common_lb, lb="sm", d=1)
    w_rr = run_sim(**common_lb, lb="rr", d=1)
    w_d2 = run_sim(**common_lb, lb="sm", d=2)
    w_d5 = run_sim(**common_lb, lb="sm", d=5)
    w_central = run_sim(**common_lb, lb="scq", d=1)

    print(
        f"Valori W -> SCQ: {w_central:.4f} | SM(d=5): {w_d5:.4f} | "
        f"SM(d=2): {w_d2:.4f} | RR: {w_rr:.4f} | SM(d=1): {w_d1:.4f}"
    )
    all_passed &= check(
        w_central < w_d5 < w_d2 < w_rr < w_d1,
        "Ordine stretto W_SCQ < W_SM(5) < W_SM(2) < W_RR < W_SM(1)",
    )

    print("\n=== 3. SCHEDULING & HEAVY-TAILED WORKLOAD (n=10, lambd=0.80, SM d=2) ===")
    # Confronto su carico esponenziale
    w_exp_fifo = run_sim(n=10, d=2, lambd=0.8, lb="sm", sched="fifo", workload="exp", max_t=100_000, seed=10)
    w_exp_sjf = run_sim(n=10, d=2, lambd=0.8, lb="sm", sched="sjf", workload="exp", max_t=100_000, seed=10)
    w_exp_srpt = run_sim(n=10, d=2, lambd=0.8, lb="sm", sched="srpt", workload="exp", max_t=100_000, seed=10)
    print(f"Exp     -> FIFO: {w_exp_fifo:.4f} | SJF: {w_exp_sjf:.4f} | SRPT: {w_exp_srpt:.4f}")
    all_passed &= check(w_exp_srpt < w_exp_sjf < w_exp_fifo, "Ordine scheduling su Exp: SRPT < SJF < FIFO")

    # Confronto su carico Weibull heavy-tailed (shape=0.5)
    w_wb_fifo = run_sim(
        n=10, d=2, lambd=0.8, lb="sm", sched="fifo", workload="weibull", arrival_shape=1.0, size_shape=0.5, max_t=150_000, seed=10
    )
    w_wb_sjf = run_sim(
        n=10, d=2, lambd=0.8, lb="sm", sched="sjf", workload="weibull", arrival_shape=1.0, size_shape=0.5, max_t=150_000, seed=10
    )
    w_wb_srpt = run_sim(
        n=10, d=2, lambd=0.8, lb="sm", sched="srpt", workload="weibull", arrival_shape=1.0, size_shape=0.5, max_t=150_000, seed=10
    )
    print(f"Weibull -> FIFO: {w_wb_fifo:.4f} | SJF: {w_wb_sjf:.4f} | SRPT: {w_wb_srpt:.4f}")
    all_passed &= check(w_wb_srpt < w_wb_sjf < w_wb_fifo, "Ordine scheduling su Weibull: SRPT < SJF < FIFO")
    all_passed &= check(
        (w_wb_sjf - w_wb_srpt) > (w_exp_sjf - w_exp_srpt),
        "Amplificazione vantaggio prelazione SRPT su heavy-tail",
        f"(Gain Weibull: {w_wb_sjf - w_wb_srpt:.4f} vs Exp: {w_exp_sjf - w_exp_srpt:.4f})",
    )

    print("\n=== 4. DETERMINISMO, STRESS TEST PREEMPTION E MUSTANG TRACE ===")
    stress_args = dict(
        n=1, d=1, lambd=0.95, lb="sm", sched="srpt", workload="weibull", arrival_shape=1.0, size_shape=0.4, max_t=100_000, seed=99
    )
    run_a = run_sim(**stress_args)
    run_b = run_sim(**stress_args)
    all_passed &= check(
        run_a == run_b,
        "Determinismo assoluto con SRPT ad alto carico (lambd=0.95, shape=0.4)",
        f"-> Run 1: {run_a:.8f}, Run 2: {run_b:.8f}",
    )

    w_mustang_fifo = run_sim(n=10, d=2, lambd=0.7, lb="sm", sched="fifo", workload="mustang", max_t=100_000, seed=7)
    w_mustang_srpt = run_sim(n=10, d=2, lambd=0.7, lb="sm", sched="srpt", workload="mustang", max_t=100_000, seed=7)
    print(f"Mustang -> FIFO: {w_mustang_fifo:.4f} | SRPT: {w_mustang_srpt:.4f}")
    all_passed &= check(
        0 < w_mustang_srpt < w_mustang_fifo,
        "Traccia reale Mustang valida e coerente (SRPT < FIFO)",
    )

    print("\n" + ("TUTTI I TEST SUPERATI CON SUCCESSO!" if all_passed else "ALCUNI TEST SONO FALLITI: controlla i dettagli sopra."))


if __name__ == "__main__":
    main()
