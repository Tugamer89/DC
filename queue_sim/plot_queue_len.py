#!/usr/bin/env python3

import argparse
import collections
import csv
from matplotlib import pyplot as plt

def read_csv(filename: str) -> dict[tuple[int, float], dict[int, float]]:
    """Read the CSV file and return a dictionary with the data."""

    data = collections.defaultdict(dict)

    with open(filename, 'r') as f:
        reader = csv.reader(f)
        for row in reader:
            lambd, d, i, fraction = row
            data[(int(d), float(lambd))][int(i)] = float(fraction)
    return data

def plot(data: dict[tuple[int, float], dict[int, float]]):
    """Plot the data in the dictionary."""
    ds = sorted({d for d, _ in data})
    lambdas = sorted({l for _, l in data})
    
    styles = {
        0.5: ('-', 'tab:blue'),
        0.9: ('--', 'tab:orange'),
        0.95: ('-.', 'tab:green'),
        0.99: (':', 'tab:red'),
    }
    
    fig, axs = plt.subplots(2, 2, figsize=(12, 8), sharex=True, sharey=True)
    fig.canvas.manager.set_window_title('Simulation Queue Length')
    axs = axs.flatten()
    
    for idx, d in enumerate(ds):
        ax = axs[idx]
        ax.set_title(f"{d} choice{'s' if d > 1 else ''}")
        
        for lambd in lambdas:
            style, color = styles.get(lambd, ('-', 'black'))
            
            if (d, lambd) in data:
                i_vals = sorted(data[(d, lambd)].keys())
                frac_vals = [data[(d, lambd)][i] for i in i_vals]               
                ax.plot(i_vals, frac_vals, linestyle=style, color=color, label=f"λ = {lambd}", linewidth=1.5)
            
        ax.set_xlabel('Queue length')
        ax.set_ylabel('Fraction of queues with at least that size')
        ax.set_xlim(0, 14)
        ax.set_ylim(0, 1.05)
        ax.grid(True, linestyle='-', alpha=0.6)
        ax.legend()
    
    plt.legend()
    plt.show()

def main():
    parser = argparse.ArgumentParser(
            formatter_class=argparse.ArgumentDefaultsHelpFormatter,
            description="Plot the simulated queue length fractions.")
    parser.add_argument('filename', help="CSV file with the queue length results")
    args = parser.parse_args()
    
    data = read_csv(args.filename)
    plot(data)

if __name__ == "__main__":
    main()
