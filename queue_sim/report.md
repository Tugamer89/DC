# Extending Multi-Server Queueing Simulator: Load Balancing, Size-Aware Scheduling, and Realistic Workloads

## Motivation and Research Questions

The baseline simulator implements the *Supermarket Model* ($M/M/n$ with random sampling of $d$ queues and FIFO service), which relies on two simplifying assumptions: it models arrivals and service times as memoryless exponential processes, and it enforces strict *First-In, First-Out* (`fifo`) execution without job-size awareness or preemption.

To bridge the gap toward production multi-server clusters, our extension introduces alternative load balancing architectures (`scq` and `rr`), size-aware and preemptive local scheduling disciplines (`sjf` and `srpt`), and realistic workload generators (`weibull` and *LANL Mustang* traces). Specifically, this work investigates three research questions:

* **Load Balancing Effectiveness**
  * *Research Question:* How closely does the *Power of Two Choices* paradigm (`sm` with $d=2$) approximate the optimal performance of a single centralized queue (`scq`) compared to stateless policies such as *Round Robin* (`rr`) or pure random assignment ($d=1$), as system utilization $\rho = \lambda / \mu$ increases?
  * *Why It Is Relevant:* In large-scale multi-server systems, an idealized single shared queue (`scq`) serves as the theoretical lower bound on waiting time, whereas practical decentralized dispatchers must operate with minimal or zero queue-state information. We can determine how much state awareness is actually required to prevent severe queue buildup by quantifying how effectively limited state sampling (`sm` with $d = 2$ or $d = 5$) and state-oblivious cyclic routing (`rr`) suppress heavy-traffic response times and stationary queue-length tails.

* **Impact of Local Scheduling and Preemption**
  * *Research Question:* To what extent do size-aware policies, *Shortest Job First* (`sjf`) and *Shortest Remaining Processing Time* (`srpt`), reduce mean system response time $W$, and how does preemption interact with the underlying queue architecture (`sm`/`rr` vs. `scq`)?
  * *Why It Is Relevant:* Under `fifo`, a single long-running task stalls all subsequent short jobs queued behind it (*head-of-line blocking*). Understanding when non-preemptive reordering (`sjf`) suffices versus when preempting active executions (`srpt`) is necessary, and how shared-queue pooling alters that boundary, is essential for latency-sensitive service systems.

* **Sensitivity to Realistic Workloads**
  * *Research Question:* How does system performance degrade when departing from Markovian assumptions using Weibull distributions with controlled variance ($k < 1$ and $k > 1$) and real-world HPC cluster traces (*LANL Mustang*), and which combinations of load balancing and scheduling best mitigate *head-of-line blocking*?
  * *Why It Is Relevant:* Production datacenter and HPC workloads exhibit heavy-tailed job sizes, temporal arrival burstiness, and correlated batch submissions that violate Poisson/exponential assumptions. Evaluating policies under controlled shape parameters and real traces reveals failure modes, such as cyclic lockstep congestion in `rr`, that remain hidden in purely memoryless benchmarks.

## Architecture and Implementation Details

### Load Balancing Policies

Alongside the original **Supermarket (`sm`)** policy, two policies at opposite ends of the architectural spectrum were implemented:

* **Round Robin (`rr`):** Assigns incoming jobs cyclically across servers via a modulo-$n$ pointer ($\text{server} = r \bmod n$), completely ignoring queue occupancy. This isolates the effect of arrival regularization from state-dependent sampling (`sm`).
* **Single Central Queue (`scq`):** Replaces per-server local queues with a single shared waiting structure (`self.central_queue`). Upon job arrival, `select_server()` looks for the first idle server (`running[i] is None`); if all $n$ servers are busy, the job enters the central queue and is fetched by the first server that finishes its active task (`Completion`). This represents the theoretical lower bound on waiting time for a given service discipline.

### Scheduling Policies and Lazy Event Invalidation

To support **Shortest Job First (`sjf`)** and **Shortest Remaining Processing Time (`srpt`)** alongside **`fifo`**, the underlying queue container is chosen dynamically: a `collections.deque` ($O(1)$) for `fifo`, or a list maintained as a min-heap via `heapq` ($O(\log m)$) for `sjf` and `srpt`.

The most delicate aspect of implementing **`srpt`** in an event-driven simulator is **preemption**: when a new job arrives at a busy `chosen_server`, the simulator computes the true remaining service time of the currently executing job:
$$r_{\text{new}} = r_{\text{prev}} - (t_{\text{now}} - t_{\text{start}})$$
If the arriving job's size is strictly smaller than $r_{\text{new}}$, the running job is preempted, its `remaining_times` entry is updated to $r_{\text{new}}$, and it is pushed back into the priority heap. Because Python's standard `heapq` and the `Simulation` implementation do not support sub-linear removal of arbitrary events already scheduled in the global event queue, we introduced a **lazy versioning mechanism (`run_versions[job_id]`)**:

* Each preemption increments `run_versions[job_id]` and schedules a new `Completion(job_id, queue_index, run_version)` event.
* When a stale `Completion` event is later popped from the event queue, it compares its stored `run_version` against `sim.run_versions[job_id]` and returns immediately in $O(1)$ without mutating system state.

*Architectural note:* When combining `lb="scq"` with `sched="srpt"` while all $n$ servers are busy, `select_server()` returns `None` because no specific server is targeted for preemption; the job is enqueued in the central queue and `srpt` gracefully behaves like non-preemptive `sjf`.

### Workload Generators

Three traffic regimes were integrated into `Queues.__init__` from `workloads.py`:

* **Exponential (`exp`):** Poisson arrival process with aggregate rate $n\lambda$ and exponentially distributed job sizes with mean $1/\mu$.
* **Weibull (`weibull`):** Uses `weibull_generator(shape, mean)`, calibrating the scale parameter $\eta$ via the Gamma function:
  $$\eta = \frac{\text{mean}}{\Gamma\left(1 + \frac{1}{k}\right)}$$
  This guarantees that the expected value remains constant ($1/(n\lambda)$ for inter-arrivals and $1/\mu$ for job sizes) as the shape parameter $k$ (`--arrival-shape`, `--size-shape`) varies. Values $k < 1$ (e.g., $k = 0.5$) yield heavy-tailed, high-variance distributions, $k = 1$ reduces identically to the exponential distribution (`exp`), and $k > 1$ (e.g., $k = 2.0$) produce more regular, bell-shaped workloads.
* **LANL Mustang Real Trace (`mustang`):** Parses the *ATLAS/Mustang* cluster dataset, filtering for `COMPLETED` jobs and extracting inter-arrival delays $\Delta t$ from `submit_time` timestamps and total work as $S = (t_{\text{end}} - t_{\text{start}}) \times \text{node\_count}$. The trace is normalized so that mean inter-arrival delay and mean job size match $1/(n\lambda)$ and $1/\mu$, and replayed cyclically via `itertools.cycle`.

## Experimental Setup and Reproducibility

To prevent initial transients or single-run randomness from skewing the results, all experiments were conducted under the following setup:

* **System parameters:** $n = 20$ servers (increased to $n = 100$ in Experiment 2 to capture mean-field queue-length asymptotics), service rate $\mu = 1.0$, and simulation horizon $\max\_t = 100\,000$ time units (corresponding to approximately $1 \times 10^6$ to $1.9 \times 10^6$ completed jobs per run).
* **Statistical significance:** Every configuration was executed across **5 independent random seeds** ($\text{seed} \in \{67, 104, 314, 404, 420\}$), plotting the mean $\pm$ standard deviation ($\mu \pm \sigma$) of the average system response time $W$ and stationary queue-length tail probabilities.

All simulations and figures can be reproduced automatically via `run_experiments.sh`.

## Experimental Results and Analysis

### Experiment 1: Load Balancing Policies Across Arrival Rates

To evaluate load balancing effectiveness across utilization regimes, we compare five load balancing strategies &mdash; `sm` ($d=1$, pure random routing), `rr` (Round Robin), `sm` ($d=2$, *Power of Two Choices*), `sm` ($d=5$), and `scq` (Single Central Queue) &mdash; under exponential inter-arrival and service times ($\mu = 1.0$, $n = 20$, `fifo`) as per-server arrival rate $\lambda$ increases from $0.50$ to $0.95$.

<figure align="center" style="break-inside: avoid; page-break-inside: avoid;">
  <img src="figures/exp1_load_balancing.png" alt="Load balancing policies comparison across arrival rates" width="90%">
  <figcaption><em>Figure 1 &mdash; Mean system response time <code>W</code> (log scale, μ ± σ across 5 seeds) as a function of per-server arrival rate λ (<code>n=20, μ=1.0, sched=fifo</code>, Exponential workload).</em></figcaption>
</figure>

**Analysis:** The results confirm theoretical queueing bounds and highlight the architectural trade-off between stateless regularity and state-aware sampling:

* **Baseline validation (`sm` $d=1$):** Purely random routing partitions arrivals into $n$ independent $M/M/1$ queues, matching the analytical curve $W = \frac{1}{\mu - \lambda}$ across all loads ($W = 2.00$ at $\lambda = 0.50$ up to $W \approx 20.0$ at $\lambda = 0.95$).
* **Variance reduction vs. congestion blindness in Round Robin (`rr`):** Despite being completely state-oblivious, `rr` consistently outperforms `sm` ($d=1$) at every load ($W \approx 1.31$ vs. $2.00$ at $\lambda = 0.50$; $W \approx 10.7$ vs. $20.0$ at $\lambda = 0.95$). By cycling deterministically across $n = 20$ servers, `rr` spaces out consecutive arrivals to each individual server much more regularly than random routing, drastically reducing per-server inter-arrival variability and nearly halving heavy-traffic delay. However, for $\lambda \ge 0.70$, `rr` falls behind `sm` ($d=2$) ($W \approx 1.93$ vs. $1.63$ at $\lambda = 0.70$, widening to $10.7$ vs. $3.85$ at $\lambda = 0.95$) because cyclic assignment continues sending jobs to servers temporarily blocked by long service times.
* **The Power of Two Choices (`sm` $d=2$ and $d=5$):** Sampling just $d=2$ queues eliminates more than $80\%$ of the gap between random routing and the centralized lower bound (`scq`) at $\lambda = 0.95$ ($W \approx 3.85$ vs. $1.73$), while $d=5$ tracks `scq` closely across the entire utilization range ($W \approx 2.45$ vs. $1.73$ at $\lambda = 0.95$).

### Experiment 2: Stationary Queue-Length Tail Decay

To inspect the underlying mechanism driving Experiment 1, we sample the steady-state fraction of queues with length $\ge i$ ($i \in [1, 14]$) in a larger $n = 100$ system at high load ($\lambda = 0.90, \mu = 1.0$, `warmup = 10,000`, `max_t = 100,000`), comparing empirical trajectories against the supermarket models' asymptotes ($\rho^i$ for $d=1$ and $\rho^{2^i - 1}$ for $d=2$). *(Note: `scq` is omitted as it maintains a single shared queue rather than per-server buffers).*

<figure align="center" style="break-inside: avoid; page-break-inside: avoid;">
  <img src="figures/exp2_qlen_tail.png" alt="Stationary queue-length tail distribution on linear and logarithmic scales" width="90%">
  <figcaption><em>Figure 2 &mdash; Steady-state fraction of queues with length ≥ <code>i</code> on linear (left) and logarithmic (right) scales compared against analytical <code>d=1</code> and <code>d=2</code> asymptotes (<code>λ=0.90, n=100, μ=1.0, sched=fifo</code>).</em></figcaption>
</figure>

**Analysis:** By Little's Law and work conservation, all four policies share the exact same server busy fraction $P(Q \ge 1) = \rho = 0.90$, but their tail behaviors diverge sharply for $i \ge 2$:

* **Singly exponential decay (`sm` $d=1$ and `rr`):** On the semi-logarithmic plot (right), `sm` ($d=1$) follows the straight theoretical line $\rho^i = 0.9^i$, leaving $\approx 23\%$ of servers with $14$ or more jobs. `rr` exhibits a steeper linear slope on the log scale, confirming that its decay remains **singly exponential** ($\propto \sigma^i$ with $\sigma < \rho$), still leaving $\approx 5.6\%$ of queues at length $\ge 14$.
* **Doubly exponential collapse (`sm` $d=2$ and $d=5$):** Introducing two choices bends the tail downward super-exponentially along $\rho^{2^i - 1}$: at $i = 5$, fewer than $5\%$ of queues reach length $\ge 5$, and beyond $i = 7$  no queues reach length $\ge 8$. Increasing sampling to $d = 5$ suppresses queue buildup even further, dropping to $\approx 2 \times 10^{-4}$ at $i = 4$ and zero for $i \ge 5$.

### Experiment 3: Local Scheduling Disciplines and Preemption (`sm` vs. `scq`)

To evaluate the impact of local scheduling and preemption across queueing architectures, we compare `fifo`, non-preemptive `sjf`, and preemptive `srpt` across high utilization levels ($\lambda \in \{0.70, 0.85, 0.90, 0.95\}$, $n = 20$, exponential workload) under both decentralized `sm` ($d=2$) and centralized `scq`.

<figure align="center" style="break-inside: avoid; page-break-inside: avoid;">
  <img src="figures/exp3_scheduling.png" alt="Comparison of FIFO, SJF, and SRPT scheduling under Supermarket (d=2) and Single Central Queue" width="90%">
  <figcaption><em>Figure 3 &mdash; Mean system response time <code>W</code> (log scale) comparing <code>fifo</code>, <code>sjf</code>, and <code>srpt</code> under decentralized <code>sm</code> (<code>d=2</code>, left) and centralized <code>scq</code> (right) across high arrival rates (<code>n=20, μ=1.0</code>, Exponential workload).</em></figcaption>
</figure>

**Analysis:** Size-aware scheduling substantially reduces response times at high load, but its interaction with preemption depends fundamentally on the queueing architecture:

* **Preemption advantage in decentralized queues (`sm` $d=2$, left):** Non-preemptive `sjf` mitigates *head-of-line (HoL) blocking* among waiting jobs, reducing $W$ from $\approx 3.85$ (`fifo`) to $\approx 2.76$ at $\lambda = 0.95$ ($-28\%$). Enabling preemption via `srpt` yields an additional major gain across all loads &mdash; cutting $W$ down to $\approx 1.97$ at $\lambda = 0.95$ ($-49\%$ vs. `fifo` and $-29\%$ vs. `sjf`) &mdash; because a newly arriving short job immediately interrupts a long job currently occupying the chosen server rather than waiting for its residual service time.
* **Convergence of `sjf` and `srpt` under `scq` (right):** In the centralized architecture, `sjf` and `srpt` overlap almost identically across the entire load range (both achieving $W \approx 1.25$ vs. $1.73$ for `fifo` at $\lambda = 0.95$, a $-28\%$ reduction). This occurs for two reasons: first, with $n = 20$ pooled servers, a server completes a task on average every $1/(n\mu) = 0.05$ time units, making residual-service waiting negligible; second, by design in `select_server()`, when all $n$ servers are busy under `scq`, incoming jobs enter `central_queue` without preempting active servers, causing `srpt` to gracefully coincide with non-preemptive `sjf`.

### Experiment 4: Sensitivity to Weibull Service Variance and Arrival Burstiness

To isolate the impact of service-time variance and arrival burstiness while preserving identical mean rates ($\lambda = 0.85, \mu = 1.0, n = 20$), we vary the Weibull shape parameter $k$ independently for job sizes (Panel a, with Poisson arrivals $k_{\text{arr}} = 1.0$) and inter-arrival times (Panel b, with exponential job sizes $k_{\text{size}} = 1.0$).

<figure align="center" style="break-inside: avoid; page-break-inside: avoid;">
  <img src="figures/exp4_weibull.png" alt="Sensitivity to Weibull service-time variance and inter-arrival burstiness" width="90%">
  <figcaption><em>Figure 4 &mdash; Impact of Weibull job-size tail heaviness <code>k_size</code> across scheduling policies under <code>sm</code> (<code>d=2</code>) (a) and inter-arrival burstiness <code>k_arr</code> across load balancers under <code>fifo</code> (b) (<code>λ=0.85, n=20, μ=1.0</code>).</em></figcaption>
</figure>

**Analysis:** The two panels demonstrate that service-time variance and arrival burstiness affect queueing disciplines in starkly different ways:

* **Heavy-tailed job sizes and `srpt` invariance (Panel a):** As $k_{\text{size}}$ decreases from $2.0$ (low-variance, near-Gaussian) to $0.5$ (heavy-tailed, high-variance), `fifo` response time surges by more than $2.6\times$ (from $W \approx 1.70$ to $W \approx 4.45$). Non-preemptive `sjf` dampens this growth ($W \approx 1.56 \to 3.16$), whereas preemptive **`srpt` remains completely invariant** across all shape parameters ($W \approx 1.40$ at $k_{\text{size}} = 2.0$ and $W \approx 1.38$ at $k_{\text{size}} = 0.5$, a **$\sim 69\%$ reduction** over `fifo`). Under heavy-tailed workloads, most jobs are very short while a few "elephant" tasks carry the bulk of total work; `srpt` preempts elephant jobs immediately upon short-job arrivals, isolating the majority of jobs from queueing delay.
* **Modest sensitivity to arrival burstiness across $n=20$ servers (Panel b):** Unlike service-time variance, varying the inter-arrival shape from regular ($k_{\text{arr}} = 2.0$) to bursty ($k_{\text{arr}} = 0.5$) produces only a moderate absolute increase ($\Delta W \approx +0.44\text{ to }+0.75$) across all load balancers. Splitting the aggregate arrival stream across $n = 20$ servers strongly dampens per-queue arrival variability: under `sm` ($d=1$), routing each arrival independently with probability $1/20$ smooths out clustered arrivals into a much more regular per-queue stream ($W \approx 6.40 \to 7.15$), while under `rr` assigning one job every $20$ arrivals averages out short-term fluctuations across the cycle ($W \approx 3.55 \to 4.25$), allowing `rr` to still outperform `sm` ($d=1$) by more than $40\%$. State-aware policies (`sm` $d=2$: $W \approx 2.21 \to 2.76$; `scq`: $W \approx 1.07 \to 1.51$) continue to provide the lowest delays, rising slightly under $k_{\text{arr}} = 0.5$ only when instantaneous arrival clusters momentarily exceed total cluster capacity.

### Experiment 5: Real HPC Workload (`LANL Mustang` Trace) Synthesis

Finally, we evaluate the full $4 \times 3$ matrix of load balancing (`sm` $d=1$, `rr`, `sm` $d=2$, `scq`) and scheduling (`fifo`, `sjf`, `srpt`) policies on the normalized *LANL Mustang* HPC trace against the synthetic exponential baseline at $\lambda = 0.85, \mu = 1.0, n = 20$.

<figure align="center" style="break-inside: avoid; page-break-inside: avoid;">
  <img src="figures/exp5_mustang.png" alt="Joint load balancing and scheduling comparison on Exponential baseline vs. real LANL Mustang trace" width="90%">
  <figcaption><em>Figure 5 &mdash; Joint evaluation of load balancing and scheduling policies on the synthetic Exponential baseline (a) versus the normalized real LANL Mustang HPC trace (b) (<code>λ=0.85, n=20, μ=1.0</code>).</em></figcaption>
</figure>

**Analysis:** Combining real submission burstiness with extreme multi-node job size heterogeneity exposes critical behaviors less visible under synthetic workloads:

* **Two-orders-of-magnitude collapse under `fifo`:** Even though the *Mustang* trace is normalized to the exact same mean arrival and service rates ($\lambda = 0.85, \mu = 1.0$), `fifo` response times jump by roughly two orders of magnitude across **every** load balancing architecture compared to the exponential baseline: `sm` ($d=1$) rises from $\approx 6.65$ to $\approx 750$ ($113\times$), `sm` ($d=2$) from $\approx 2.31$ to $\approx 180$ ($78\times$), and even centralized `scq` from $\approx 1.12$ to $\approx 96$ ($86\times$). Load balancing alone cannot prevent large batch submissions of long-running HPC jobs from saturating all $20$ servers simultaneously.
* **Round Robin inversion on real batch traces:** Unlike on synthetic exponential workloads where `rr` beat `sm` ($d=1$), on the *Mustang* trace `rr` under `fifo` performs **worse** than random `sm` ($d=1$) ($W \approx 880$ vs. $\approx 750$). In HPC traces, users submit correlated sequences of large multi-node jobs back-to-back; deterministic cyclic routing deals these consecutive heavy jobs across servers in lockstep, whereas random sampling occasionally leaves servers unblocked.
* **Decentralized `sm` ($d=2$) + `srpt` outperforms centralized `scq`:** Introducing size-aware scheduling restores low latency on the *Mustang* trace: `sjf` reduces $W$ by from $4{\times}$ to $24{\times}$, while `srpt` cuts `sm` ($d=2$) delay by $71\times$. Remarkably, on the real trace, **decentralized `sm` ($d=2$) + `srpt` beats centralized `scq` + `srpt` by $\sim 39\%$**: when all $20$ servers are occupied by long HPC jobs, non-preemptive `scq` forces newly arrived short jobs to wait in the central queue until a running task finishes, whereas `sm` ($d=2$) + `srpt` routes short jobs to the less-loaded of two sampled servers and immediately preempts the active task.

## LLM Usage

In accordance with the guidelines, we declare that we exclusively used **Gemini 4 Hydrogen** (standard web interface) according to the following process:

1. **Report drafting and formatting:** Given the substantial architectural and algorithmic complexity of the simulator extensions, we deliberately chose to dedicate the vast majority of our time and attention to designing, implementing, debugging, and validating the source code and experiments. To optimize our workflow, we used the LLM to draft, organize, and format the prose and Markdown/LaTeX sections of this report starting from our complete codebase, raw experimental outputs, and personal analytical notes. Every section of the report was subsequently reviewed, cross-checked against our simulation data, and refined by us.
2. **Experiment execution and plotting scripts:** Based on the experimental scenarios and parameters designed by us, the optimized parallel batch execution runner (`run_experiments.sh`) and the aggregation/plotting script (`plot_queues.py`) used to run the multi-seed simulations and generate the `matplotlib` figures were written by the LLM, and subsequently verified and executed by us.
3. **Post-writing code review:** Qualitative review of our already-written code from a software engineering perspective (readability, edge-case verification in preemption versioning, and structural cleanliness).

## Post-Peer-Review Revisions

*(This section is reserved for documenting updates and improvements resulting from the peer-review process).*
