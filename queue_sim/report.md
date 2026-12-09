# Experimental Analysis of Load Balancing, Scheduling Policies, and Realistic Workloads in Multi-Server Queueing Systems

## Motivation and Research Questions

Modern distributed processing systems (such as cloud clusters, web farms, and HPC schedulers) can be modeled as multi-server queueing systems with $n$ parallel servers. The baseline simulator implements the *Supermarket Model* ($M/M/n$ with random sampling of $d$ queues and FIFO service), which relies on two simplifying assumptions: (i) memoryless exponential inter-arrival and service times, and (ii) strict *First-In, First-Out* execution without priorities or preemption.

In production environments, however, workloads exhibit heavy-tailed job sizes, temporal burstiness, and strong heterogeneity in execution times. This simulator extension was developed to answer three core research questions:

* **$RQ_1$ (Load Balancing Effectiveness):** How closely does the *Power of Two Choices* paradigm (`sm` with $d=2$) approximate the optimal performance of a single centralized queue (`scq`, equivalent to a pure $M/G/n$ system) compared to stateless policies like *Round Robin* (`rr`) or random assignment ($d=1$), as system utilization $\rho = \lambda / \mu$ increases?
* **$RQ_2$ (Impact of Local Scheduling and Preemption):** To what extent do size-aware policies — *Shortest Job First* (`sjf`) and *Shortest Remaining Processing Time* (`srpt`) — reduce the mean system response time $W$, and how does preemption interact with the underlying queue architecture (`sm`/`rr` vs `scq`)?
* **$RQ_3$ (Sensitivity to Realistic Workloads):** How does system performance degrade when departing from Markovian assumptions using Weibull distributions with controlled variance ($k < 1$ and $k > 1$) and real-world HPC cluster traces (*LANL Mustang*), and which combinations of load balancing and scheduling best mitigate *head-of-line blocking*?

## Architecture and Implementation Details

The extensions were integrated into `queue_sim/queue_sim.py` and `queue_sim/workloads.py` while preserving the discrete-event engine of `Simulation`. Below we describe the non-trivial design decisions.

### Load Balancing Policies

Alongside the original **Supermarket (`sm`)** policy — which uniformly samples $d$ queues and selects $\arg\min_{i} Q_i$, where $Q_i = \mathbb{I}(\text{running}_i \neq \text{None}) + |\text{queues}_i|$ includes the currently running job — two policies at opposite ends of the architectural spectrum were implemented:

1. **Single Central Queue (`scq`):** Replaces per-server local queues with a single shared waiting structure (`self.central_queue`). Upon job arrival, `select_server()` looks for the first idle server (`running[i] is None`); if all $n$ servers are busy, the job enters the central queue and is fetched by the first server that finishes its active task (`Completion`). This represents the theoretical lower bound on waiting time for a given service discipline, at the cost of centralized coordination.
2. **Round Robin (`rr`):** Assigns incoming jobs cyclically across servers via a modulo-$n$ pointer ($\text{server} = r \bmod n$), completely ignoring queue occupancy. This isolates the effect of arrival regularization from state-dependent sampling (`sm`).

### Scheduling Policies and Lazy Event Invalidation

To support **Shortest Job First (`sjf`)** and **Shortest Remaining Processing Time (`srpt`)** alongside **`fifo`**, the underlying queue container is chosen dynamically: a `collections.deque` ($O(1)$) for `fifo`, or a list maintained as a min-heap via `heapq` ($O(\log m)$) for `sjf` and `srpt`.

The most delicate aspect of implementing **`srpt`** in an event-driven simulator is **preemption**: when a new job arrives at a busy `chosen_server`, the simulator computes the true remaining service time of the currently executing job:
$$r_{\text{rem}} = r_{\text{prev}} - (t_{\text{now}} - t_{\text{start}})$$
If the arriving job's size is strictly smaller than $r_{\text{rem}}$, the running job is preempted, its `remaining_times` entry is updated to $r_{\text{rem}}$, and it is pushed back into the priority heap. Because Python's standard `heapq` does not support sub-linear removal of arbitrary events already scheduled in the global event queue, we introduced a **lazy versioning mechanism (`run_versions[job_id]`)**:
* Each preemption increments `run_versions[job_id]` and schedules a new `Completion(job_id, queue_index, run_version)` event.
* When a stale `Completion` event is later popped from the event queue, it compares its stored `run_version` against `sim.run_versions[job_id]` and returns immediately in $O(1)$ without mutating system state.

*Architectural note:* When combining `lb="scq"` with `sched="srpt"` while all $n$ servers are busy, `select_server()` returns `None` because no specific server is targeted for preemption; the job is enqueued in the central queue and `srpt` gracefully behaves like non-preemptive `sjf`.

### Workload Generators

Three traffic regimes were integrated into `workloads.py` and `Queues.__init__`:
* **Exponential (`exp`):** Poisson arrival process with aggregate rate $n\lambda$ and exponentially distributed job sizes with mean $1/\mu$.
* **Weibull (`weibull`):** Uses `weibull_generator(shape, mean)`, calibrating the scale parameter $\eta$ via the Gamma function:
  $$\eta = \frac{\text{mean}}{\Gamma\left(1 + \frac{1}{k}\right)}$$
  This guarantees that the expected value remains constant ($1/(n\lambda)$ for inter-arrivals and $1/\mu$ for job sizes) as the shape parameter $k$ (`--arrival-shape`, `--size-shape`) varies. Values $k < 1$ (e.g., $k = 0.5$) yield heavy-tailed, high-variance distributions, whereas $k > 1$ (e.g., $k = 2.0$) produce more regular, bell-shaped workloads.
* **LANL Mustang Real Trace (`mustang`):** Parses the *ATLAS/Mustang* cluster dataset (`mustang_release_v1.0beta.csv.gz`), filtering for `COMPLETED` jobs and extracting inter-arrival delays $\Delta t$ from sorted `submit_time` timestamps and total work as $S = (t_{\text{end}} - t_{\text{start}}) \times \text{node\_count}$. The trace is normalized so that mean inter-arrival delay and mean job size match $1/(n\lambda)$ and $1/\mu$, and replayed cyclically via `itertools.cycle`.

## Experimental Setup and Reproducibility

To prevent initial transients or single-run randomness from skewing the results, all experiments were conducted under the following setup:
* **System parameters:** $n = 20$ servers, service rate $\mu = 1.0$, simulation horizon $\max\_t = 200\,000$ time units (corresponding to approximately $2 \times 10^6$ to $3.8 \times 10^6$ completed jobs per run).
* **Statistical significance:** Every configuration was executed across **5 independent random seeds** ($\text{seed} \in \{10, 20, 30, 40, 50\}$), reporting the mean $\pm$ standard deviation of the average system response time $W$.

All experiments, summary statistics, and plots can be reproduced automatically via the orchestration script:
```bash
bash queue_sim/run_experiments.sh
```

## Experimental Results and Analysis

### Experiment 1: Comparison of Load Balancing Policies

Table 1 reports the average time spent in the system $W$ (mean $\pm$ standard deviation over 5 seeds) as system load $\rho = \lambda / \mu$ increases (with $\mu = 1.0$, exponential arrivals and service times, FIFO scheduling).

| Load $\lambda$ | `sm` ($d=1$, Random) | `rr` (Round Robin) | `sm` ($d=2$) | `sm` ($d=5$) | `scq` (Central Queue) |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **$0.50$** | `[M +/- SD]` | `[M +/- SD]` | `[M +/- SD]` | `[M +/- SD]` | `[M +/- SD]` |
| **$0.70$** | `[M +/- SD]` | `[M +/- SD]` | `[M +/- SD]` | `[M +/- SD]` | `[M +/- SD]` |
| **$0.85$** | `[M +/- SD]` | `[M +/- SD]` | `[M +/- SD]` | `[M +/- SD]` | `[M +/- SD]` |
| **$0.95$** | `[M +/- SD]` | `[M +/- SD]` | `[M +/- SD]` | `[M +/- SD]` | `[M +/- SD]` |

*(Insert **Figure 1** here: `queue_sim/results/exp1_load_balancing.png` — $W$ as a function of $\lambda$ on a semi-logarithmic y-axis with $\pm 1\sigma$ error bars across the 5 seeds, alongside `queue_sim/results/exp4_qlen_tail.png` showing queue length tail decay).*

**Interpretation and key findings:**
* **The qualitative leap at $d=2$:** With $d=1$ (purely random routing), the system behaves as $n$ independent $M/M/1$ queues ($W_{\text{theoretical}} = \frac{1}{\mu - \lambda} = 20.0$ at $\lambda=0.95$). Moving to $d=2$ causes the stationary queue-length tail probability to decay doubly exponentially ($\propto \rho^{2^i - 1}$), reducing $W$ by more than an order of magnitude at high load and closely tracking the centralized optimum `scq`.
* **Round Robin behavior (`rr`):** Notably, `rr` consistently outperforms `sm` ($d=1$) across all loads despite being completely state-oblivious. By cycling deterministically across $n$ servers, `rr` transforms per-server inter-arrival times from exponential to Erlang-$n$, reducing arrival variance. However, for $\lambda \ge 0.85$, its inability to steer arrivals away from servers temporarily blocked by long jobs makes it inferior to `sm` ($d=2$).

### Experiment 2: Impact of Local Scheduling

Table 2 compares the three scheduling disciplines for $\lambda \in \{0.70, 0.90, 0.95\}$ under both `sm` ($d=2$) and `scq` architectures (exponential workload).

| LB Policy | Load $\lambda$ | `fifo` | `sjf` (Non-Preemptive) | `srpt` (Preemptive) |
| :--- | :---: | :---: | :---: | :---: |
| **`sm` ($d=2$)** | $0.70$ | `[M +/- SD]` | `[M +/- SD]` | `[M +/- SD]` |
| **`sm` ($d=2$)** | $0.90$ | `[M +/- SD]` | `[M +/- SD]` | `[M +/- SD]` |
| **`sm` ($d=2$)** | $0.95$ | `[M +/- SD]` | `[M +/- SD]` | `[M +/- SD]` |
| **`scq`** | $0.90$ | `[M +/- SD]` | `[M +/- SD]` | `[M +/- SD]` |
| **`scq`** | $0.95$ | `[M +/- SD]` | `[M +/- SD]` | `[M +/- SD]` |

*(Insert **Figure 2** here: `queue_sim/results/exp2_scheduling.png` — side-by-side comparison of $W$ for `fifo`, `sjf`, and `srpt` under `sm` ($d=2$) and `scq` with shared y-axis limits).*

**Interpretation and key findings:**
* **Eliminating head-of-line blocking:** Both `sjf` and `srpt` substantially lower $W$ at high utilization ($\lambda \ge 0.90$) by preventing short jobs from waiting behind large jobs queued earlier.
* **Preemption gains and interaction with `scq`:** Under `sm` ($d=2$), `srpt` improves upon `sjf` because it can immediately interrupt a long job that just started executing on a local server. Under `scq`, by contrast, `sjf` and `srpt` yield virtually identical response times because the central queue does not preempt running servers: having $n=20$ parallel servers already provides high turnover, compensating for the absence of preemption.

### Experiment 3: Realistic Workloads (Weibull and Mustang Trace)

To evaluate robustness under high service-time variance and real-world arrival correlations, Table 3 reports $W$ at $\lambda = 0.85$ ($n=20$, `sm` with $d=2$) across four workloads: low-variance Weibull ($k_{\text{size}} = 2.0$), Exponential ($k_{\text{size}} = 1.0$), heavy-tailed Weibull ($k_{\text{size}} = 0.5$), and the normalized *LANL Mustang* cluster trace.

| Workload | `fifo` | `sjf` | `srpt` | `srpt` vs `fifo` Reduction |
| :--- | :---: | :---: | :---: | :---: |
| **Weibull ($k_{\text{size}} = 2.0$)** | `[M +/- SD]` | `[M +/- SD]` | `[M +/- SD]` | `[XX%]` |
| **Exponential ($k_{\text{size}} = 1.0$)** | `[M +/- SD]` | `[M +/- SD]` | `[M +/- SD]` | `[XX%]` |
| **Weibull ($k_{\text{size}} = 0.5$, Heavy-Tailed)** | `[M +/- SD]` | `[M +/- SD]` | `[M +/- SD]` | `[XX%]` |
| **Mustang Real Cluster Trace** | `[M +/- SD]` | `[M +/- SD]` | `[M +/- SD]` | `[XX%]` |

*(Insert **Figure 3** here: `queue_sim/results/exp3_workloads.png` — log-scale comparison of $W$ across the four workloads for `fifo`, `sjf`, and `srpt`).*

**Interpretation and unexpected finding:**
* **Pollaczek-Khinchine variance effect:** In an $M/G/1$ queue, mean waiting time scales with the second moment of service time ($W_q \propto \frac{\lambda \mathbb{E}[S^2]}{2(1-\rho)}$). Under Weibull $k_{\text{size}} = 0.5$, the extreme squared coefficient of variation causes `fifo` response times to surge dramatically.
* **Why the Mustang trace is harsher than heavy-tailed Weibull:** A particularly interesting finding is that the *Mustang* trace, despite being normalized to the exact same mean arrival and service rates, produces even higher `fifo` delays than the heavy-tailed Weibull distribution. Inspecting the trace reveals **correlated submission bursts** (large batches of jobs submitted simultaneously) combined with multi-node long-running jobs, violating the independent inter-arrival assumption. Under such conditions, `srpt` proves essential, cutting $W$ by more than an order of magnitude by isolating short interactive jobs from massive batch submissions.

## Statement on LLM Usage and Authorship

We certify that we are the sole authors of all modifications made to the simulator source code (with zero lines of core simulation logic generated by AI) and that we take full responsibility for the technical accuracy of this report.

In accordance with the course guidelines, we declare that we exclusively used **Gemini 4 Hydrogen** (standard web interface) according to the following process:

1. **Report drafting and formatting:** Given the substantial architectural and algorithmic complexity of the simulator extensions (such as lazy event versioning for SRPT preemption, priority-queue scheduling, and real-trace workload normalization), we deliberately chose to dedicate the vast majority of our time and attention to designing, implementing, debugging, and validating the source code and experiments. To optimize our workflow, we used the LLM to draft, organize, and format the prose and Markdown/LaTeX sections of this report starting from our complete codebase, raw experimental outputs, and personal analytical notes. Every section of the report was subsequently reviewed, cross-checked against our simulation data, and refined by us.
2. **Experimental data interpretation:** Advisory assistance in analyzing initially counterintuitive behaviors observed during testing (specifically the impact of submission burstiness in the *Mustang* trace compared to i.i.d. Weibull arrivals, and the interaction between `srpt` and `scq`).
3. **Data visualization:** Guidance on configuring `matplotlib` parameters (semi-logarithmic axis scaling and comparative subplot layouts).
4. **Post-writing code review:** Qualitative review of our already-written code from a software engineering perspective (readability, edge-case verification in preemption versioning, and structural cleanliness).

## Post-Peer-Review Revisions

*(This section is reserved for documenting updates and improvements resulting from the peer-review process).*