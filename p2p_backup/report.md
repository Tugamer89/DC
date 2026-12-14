# Extending a Peer-to-Peer Backup Simulator: Multi-Replica Redundancy, Max-Min Fair Parallelism, and Smart Peer Selection

## Motivation and Research Questions

The baseline simulator exhibits significant limitations compared to real-world decentralized storage systems: it restricts each fragment to a single remote copy, serializes network transfers to at most one upload and one download per node, and selects storage peers uniformly at random.

To bridge this gap, our extension introduces multi-copy redundancy, parallel transfers governed by dynamic *max-min fair* bandwidth allocation, a heuristic peer selection policy (`smart`), and a continuous metrics monitoring subsystem. Specifically, this work investigates three research questions:

* **1. Parallelism and Bandwidth Saturation (Experiments 1a, 2, 3)**

  * *Research Question:* How effectively do dynamic parallel transfers regulated by *max-min fair* allocation reduce initial data protection latency (*startup time*) and improve aggregate bandwidth utilization compared to single-stream transfers, particularly in topologies with asymmetric link capacities?
  * *Why It Is Relevant:* Real-world residential and edge nodes typically exhibit strongly asymmetric uplink/downlink ratios and heterogeneous capacities. Under single-stream scheduling, a fast uploader is artificially throttled by a slower receiver's download limit, leaving substantial network capacity idle and prolonging the initial vulnerability window before backups are safely distributed.
* **2. Multi-Replica Redundancy vs. Erasure Coding (Experiments 1b, 4, 5)**

  * *Research Question:* Under sustained *churn* and irreversible node failures, how much durability does multi-replica redundancy ($\text{copies} > 1$) gain over single-copy P2P and Client-Server baselines, and&mdash;given the exact same total storage overhead ($\frac{n}{k} \times \text{copies}$)&mdash;is it more resilient to maintain multiple replicas per fragment ($\text{copies} > 1$) or to increase the Erasure Coding expansion factor (larger $n$ with $\text{copies} = 1$)?
  * *Why It Is Relevant:* Unlike datacenter storage, decentralized backup systems rely on transient participants that disconnect daily and fail permanently. Determining how to allocate a fixed storage and bandwidth budget between fragment dispersion ($n/k$) and block-level replication (`copies`)&mdash;while keeping background repair overhead sustainable&mdash;is a central design trade-off in fault-tolerant storage systems.
* **3. Heuristic Peer Selection in Heterogeneous Networks (Experiment 6)**

  * *Research Question:* In heterogeneous networks comprising both highly reliable nodes and volatile peers, to what extent does a selection policy combining availability, durability, and estimated restore throughput (`smart`) reduce permanent data loss and wasted bandwidth compared to uniform random selection (`random`)?
  * *Why It Is Relevant:* Volunteer and hybrid P2P networks rarely consist of homogeneous hosts; uptime, mean lifetime, and link bandwidth vary by orders of magnitude. Naive random placement treats stable nodes and highly transient peers identically, leading to frequent mid-transfer disconnections (wasted bandwidth) and correlated replica losses before recovery can complete.

## Architecture and Implementation Details

### Multi-Copy Support and Replica Dispersion

The `Node` data model was extended with the `copies` parameter ($\ge 1$) and by replacing single-peer tracking with `backed_up_blocks: list[set[Node]]`. To maximize fault tolerance:

* **Cross-block balancing (`find_block_to_back_up`):** A node always prioritizes the block with the fewest completed or in-flight replicas (`len(peers) + ongoing_backup[block_id] < self.copies`). Consequently, the system ensures every block has at least one remote copy before creating a new replica.
* **Cross-peer dispersion (`schedule_next_upload` / `schedule_next_download`):** Eligible destination peers (online, possessing sufficient free space net of active downloads, and not already storing that specific `block_id`) are sorted primarily by the **ascending number of blocks belonging to the same owner already stored on that peer** (including in-flight transfers). This prevents concentrating multiple fragments of the same node onto a single peer, isolating the blast radius of individual node failures.
* **Permanent data loss (`check_perm_data_loss`):** A node suffers irreversible data loss whenever the count of recoverable fragments, either held locally (`local_blocks[i]`) or stored on at least one remote peer (`len(backed_up_blocks[i]) > 0`), drops strictly below $k$. This typically occurs when a node fails and an insufficient number of its data blocks have been saved elsewhere within the network.

### Parallel Transfers and Max-Min Fair Allocation on Connected Components

Each node tracks sets of concurrent transfers (`current_uploads`, `current_downloads`), bounded by `--max-uploads` and `--max-downloads` (where `0` enables **dynamic saturation**, allowing new transfers as long as unallocated bandwidth exceeds $10^{-6}\text{ B/s}$).

Whenever a transfer starts (`start_transfer`) or finishes/cancels (`remove_transfer`), `reallocate_bandwidth()` updates transfer rates via a **water-filling max-min fair** algorithm:

1. **Connected component isolation (`_collect_contended_component`):** Rather than recomputing rates globally across the entire network, a DFS traversal over the bipartite active-transfer graph extracts only the connected component reachable from the affected uploader and downloader, substantially reducing computational overhead in large networks.
2. **Water-filling:** At each step, the algorithm identifies the tightest link bottleneck $\min\left(\frac{B_{\text{up},u}}{|\mathcal{U}_u|}, \frac{B_{\text{down},d}}{|\mathcal{D}_d|}\right)$, freezes all flows constrained by that bottleneck, and subtracts their allocated bandwidth from the corresponding endpoints until all flows in the component are assigned.
3. **Checkpointing and versioning (`Transfer.version`):** For any active transfer whose rate changes beyond floating-point tolerance, bytes transferred up to $t_{\text{now}}$ are checkpointed (`bytes_transferred = current_bytes(self.t)`), `version` is incremented, and a new `TransferComplete` event is scheduled with delay $\text{remaining\_bytes} / \text{new\_speed}$. Stale completion events carrying outdated versions are discarded in $O(1)$.
4. **Wasted bandwidth accounting:** When an `Offline` or `Fail` event occurs, all active transfers involving that node are aborted (`canceled=True`) and their partially transmitted bytes are accumulated into `wasted_bytes`.

### Smart Peer Selection Policy

When `--peer-policy smart` is enabled, candidate peers $p$ are scored via `Node.peer_score(p)`, formulated as the product of three physically meaningful factors:

$$
\text{score}(p) = \underbrace{\frac{U_p}{U_p + D_p}}_{\text{Availability } A(p)} \cdot \underbrace{\exp\left(-\frac{T_{\text{rec},\text{self}}}{L_p}\right)}_{\text{Durability } D(\text{self}, p)} \cdot \underbrace{\min\left(\frac{B_{\text{up},p}}{|\mathcal{U}_p| + 1}, B_{\text{down},\text{self}}\right)}_{\text{Estimated Restore Speed } R(\text{self}, p)}
$$

where $U_p$ and $D_p$ denote `average_uptime` and `average_downtime`, $T_{\text{rec},\text{self}}$ is the owner's mean recovery time, $L_p$ is the remote peer's `average_lifetime`, and $R(\text{self}, p)$ estimates achievable download throughput accounting for existing upload contention on $p$.

During **backup** (both push in `schedule_next_upload` and pull in `schedule_next_download`), candidate peers are sorted by the ratio

$$
\frac{b_{\text{held}}(\text{owner}, p) + b_{\text{inflight}}(\text{owner}, p) + 1}{\text{score}(p)},
$$

balancing cross-peer dispersion against peer reliability so that replicas are concentrated on stable, long-lived nodes without placing duplicate copies of the same block on a single host.

During **restore**, when the recovering node pulls missing fragments (`schedule_next_download`), it selects the online holder with the highest `peer_score` (`max(shuffled(available_peers), key=self.peer_score)`), minimizing both recovery duration and the probability of mid-transfer disconnection (whereas push-initiated restores in `schedule_next_upload` dispatch blocks opportunistically as holders become available).

### Periodic Metrics Monitoring

The `MonitorBackup` event periodically samples the percentage breakdown of aggregate network upload capacity ($\sum u_i \cdot \Delta t$) into four mutually exclusive components (`net_backup_pct`, `net_restore_pct`, `net_wasted_pct`, `net_idle_pct`), accurately accounting for in-flight bytes via `TrafficSnapshot`. It also tracks primary backup coverage (`backup_pct`, at least 1 copy), full target replica completion (`backup_copies_pct`), cumulative losses (`lost_nodes`, `lost_bytes`), and network startup time (`startup_time`).

## Experimental Setup and Multi-Seed Consistency

All workload configurations are defined in dedicated `.cfg` files. Time-series runs and publication figures are automated via `run_experiments.sh` (storing raw logs in `results/csv/`, charts in `results/plots/`, and final figures in `figures/`), while multi-seed batch runs are executed in parallel via `run_benchmarks.sh` and aggregated by `benchmark_seeds.py`.

To ensure that our findings reflect structural system behavior rather than artifacts of a single random sequence, we combine two complementary views:

* **Representative time-series analysis:** After inspecting an initial 5-seed exploratory suite ($\text{seed} \in \{67, 104, 314, 404, 420\}$), we present detailed temporal trajectories for **two representative seeds** (`seed=67` and `seed=420`), in order to illustrate the experimental plots across multiple seeds.
* **30-seed statistical aggregation:** We evaluate every workload across **30 independent random seeds** ($\text{seed} \in [100, 129]$) and report mean, standard deviation, and zero-loss rates in Table 1 at the end of this section.

Throughout the experiments below, we use the shorthand `max=x` to denote setting both `--max-uploads x` and `--max-downloads x` (the maximum number of concurrent uploads and downloads per node), with `max=0` indicating unbounded **dynamic saturation** governed by *max-min fair* allocation.

## Experimental Results and Analysis

### Experiment 1a: Initial Startup Transient in P2P vs. Client-Server Architectures

To isolate the initial ingestion phase, we compare `p2p.cfg` ($20$ symmetric peers, $1\text{ GiB}$ data each, $n=10, k=8, \text{copies}=2$, $2\text{ MiB/s}$ upload, $10\text{ MiB/s}$ download) against `client_server.cfg` ($20$ clients with $1\text{ GiB}$ data each, $n=10, k=8, \text{copies}=1$, $1\text{ MiB/s}$ upload, $4\text{ MiB/s}$ download, backed up onto $6$ dedicated servers with $10\text{ MiB/s}$ upload/download and $30\text{ d}$ average uptime) over the first $2\text{ hours}$ (`1-minute` sampling interval, `max=0`).

<figure align="center" style="break-inside: avoid; page-break-inside: avoid;">
  <img src="figures/exp1a_arch_startup_s67.png" alt="Initial startup transient in P2P vs. Client-Server (seed 67)" width="90%">
  <figcaption><em>Figure 1a &mdash; Initial 2-hour startup transient comparing P2P (<code>copies=2</code>) and Client-Server (<code>copies=1</code>) architectures (<code>seed=67</code>).</em></figcaption>
</figure>

<figure align="center" style="break-inside: avoid; page-break-inside: avoid;">
  <img src="figures/exp1a_arch_startup_s420.png" alt="Initial startup transient in P2P vs. Client-Server (seed 420)" width="90%">
  <figcaption><em>Figure 1b &mdash; Initial 2-hour startup transient comparing P2P (<code>copies=2</code>) and Client-Server (<code>copies=1</code>) architectures (<code>seed=420</code>).</em></figcaption>
</figure>

**Analysis:** Both architectures hold the same aggregate dataset ($20\text{ GiB}$) and complete full replication within $22\text{--}24\text{ minutes}$, but their bandwidth utilization profiles differ sharply:

* **Full capacity saturation vs. server egress underutilization:** In the P2P network, all $20$ peers simultaneously transmit at their $2\text{ MiB/s}$ uplink limit, saturating **$100\%$ of aggregate upload capacity** (`Backup (%)` $\approx 99.99\%$) until replication finishes around minute $21\text{--}22$. Conversely, in the Client-Server topology ($20 \times 1\text{ MiB/s}$ client upload plus $6 \times 10\text{ MiB/s}$ server upload $= 80\text{ MiB/s}$ total), the $20$ clients saturate their own uplinks during minutes $0\text{--}22$, capping aggregate utilization at **$25\%$** while **$75\%$ of network capacity** (the servers' egress bandwidth) remains idle during ingestion.
* **Faster primary protection in P2P:** Because P2P peers upload twice as fast ($2\text{ MiB/s}$ vs. $1\text{ MiB/s}$) and prioritize placing the first replica of every block before creating second copies, P2P reaches $100\%$ primary coverage (`at least 1 copy`) in **$11\text{--}12\text{ minutes}$**, roughly twice as fast as Client-Server ($22\text{--}24\text{ minutes}$). Brief `Wasted (%)` spikes ($1\%\text{--}2\%$, e.g., at minute $13$ in `seed=67` and minute $21$ in `seed=420`) correspond to peers or clients disconnecting mid-block before completing their final transfer.

### Experiment 1b: Long-Term Durability and Churn Overhead (P2P vs. Client-Server)

Running the same two architectures over $2\text{ years}$ ($730\text{ days}$, `2-day` sampling interval) with a $30\text{-day}$ mean node lifetime ($180\text{ days}$ for dedicated servers) and $3\text{-day}$ client recovery time reveals the long-term trade-off between replication factor and infrastructure stability.

<figure align="center" style="break-inside: avoid; page-break-inside: avoid;">
  <img src="figures/exp1b_arch_churn_s67.png" alt="Long-term churn comparison between P2P and Client-Server (seed 67)" width="90%">
  <figcaption><em>Figure 2a &mdash; Long-term durability and maintenance traffic over 2 years in P2P vs. Client-Server (<code>seed=67</code>).</em></figcaption>
</figure>

<figure align="center" style="break-inside: avoid; page-break-inside: avoid;">
  <img src="figures/exp1b_arch_churn_s420.png" alt="Long-term churn comparison between P2P and Client-Server (seed 420)" width="90%">
  <figcaption><em>Figure 2b &mdash; Long-term durability and maintenance traffic over 2 years in P2P vs. Client-Server (<code>seed=420</code>).</em></figcaption>
</figure>

**Analysis:** Across both seeds, **P2P with `copies=2` preserves more than twice as much data as Client-Server with `copies=1`** ($7$ vs. $15$ lost nodes in `seed=67`, retaining $65\%$ vs. $25\%$ of data; $6$ vs. $14$ lost nodes in `seed=420`, retaining $70\%$ vs. $30\%$):

* **Vulnerability window during client repair:** In Client-Server, each client's $10$ fragments are spread across $6$ servers ($1\text{--}2$ fragments per server) with `copies=1`. When a client crashes (`Fail`) and enters its $3\text{-day}$ recovery window with zero local blocks, concurrent failures of just **$2$ out of $6$ servers** drop recoverable blocks below $k = 8$, causing irreversible data loss. In P2P, having `copies=2` across $20$ peers requires both holders of at least $3$ blocks to fail before recovery finishes.
* **Steady-state maintenance cost:** P2P pays for this higher durability with continuous background repair traffic (`Backup (%)` and `Restore (%)` oscillating between $0.02\%$ and $0.2\%$ of total capacity) triggered by frequent $8\text{-hour}$ peer disconnections and re-replications, whereas Client-Server exhibits minimal background traffic once losses stabilize because servers remain online $99.7\%$ of the time.

### Experiment 2: Single-Stream vs. Dynamic Parallel Transfers at Startup

To isolate the impact of *max-min fair* parallelism when link capacities are asymmetric, `startup_asym.cfg` pairs $2$ `source_node` peers ($5\text{ GiB}$ data each, $n=10, k=8, \text{copies}=2 \implies 12.5\text{ GiB}$ of outbound replicas per source, $10\text{ MiB/s}$ upload/download) with $10$ pure-storage `sink_peer` nodes ($2\text{ MiB/s}$ upload/download, $24\text{ h}$ uptime) over $130\text{ minutes}$, comparing `max=1` against `max=0`.

<figure align="center" style="break-inside: avoid; page-break-inside: avoid;">
  <img src="figures/exp2_startup_comparison_s67.png" alt="Single-stream vs. dynamic parallel transfers during startup (seed 67)" width="90%">
  <figcaption><em>Figure 3a &mdash; Single-stream (<code>max=1</code>) vs. dynamic parallel saturation (<code>max=0</code>) during startup (<code>seed=67</code>).</em></figcaption>
</figure>

<figure align="center" style="break-inside: avoid; page-break-inside: avoid;">
  <img src="figures/exp2_startup_comparison_s420.png" alt="Single-stream vs. dynamic parallel transfers during startup (seed 420)" width="90%">
  <figcaption><em>Figure 3b &mdash; Single-stream (<code>max=1</code>) vs. dynamic parallel saturation (<code>max=0</code>) during startup (<code>seed=420</code>).</em></figcaption>
</figure>

**Analysis:** Out of the $40\text{ MiB/s}$ aggregate network upload capacity ($2 \times 10\text{ MiB/s}$ sources $+ 10 \times 2\text{ MiB/s}$ sinks), only the $20\text{ MiB/s}$ belonging to the two data-owning sources ($50\%$) can be utilized during initial backup:

* **Receiver-side bottleneck under `max=1`:** Each `source_node` reserves $6.25\text{ GiB}$ ($10 \times 640\text{ MiB}$) for its own data out of its $10\text{ GiB}$ storage budget, leaving $3.75\text{ GiB}$ ($6$ blocks) of `free_space`. During the first $\sim 6.4\text{ minutes}$, the two `source_node` peers exchange up to $6$ blocks directly with each other at their symmetric $10\text{ MiB/s}$ rate ($50\%$ aggregate utilization). Once their local buffers fill up, restricting each `source_node` to a single outgoing flow caps its throughput for the remaining $14$ blocks ($8.75\text{ GiB}$) at a single `sink_peer`'s $2\text{ MiB/s}$ download speed ($4\text{ MiB/s}$ total across both sources, or **$10\%$ of network capacity**, leaving **$90\%$ idle**). Consequently, full replication takes **$99\text{--}103\text{ minutes}$** ($50\text{ minutes}$ for $100\%$ primary coverage), slightly faster than the $\sim 107\text{ minutes}$ required if all $20$ blocks were transferred at $2\text{ MiB/s}$.
* **4× speedup under `max=0`:** Dynamic saturation allows each `source_node` to multiplex concurrent streams across all online `sink_peer` nodes, fully saturating its $10\text{ MiB/s}$ uplink ($20\text{ MiB/s}$ aggregate $=$ **$50\%$ of network capacity**). Consequently, `Dynamic Parallel` achieves $100\%$ primary backup in **$12\text{ minutes}$** and $100\%$ target replicas in **$25\text{ minutes}$** in both seeds&mdash;a **$4\times$ reduction in startup time**.

### Experiment 3: Concurrency Levels in Asymmetric Networks

The `asymmetric.cfg` scenario models $2$ `heavy_node` peers ($10\text{ GiB}$ data, $10\text{ MiB/s}$ up/down, joining at $t = 2\text{ hours}$, $7\text{-day}$ mean lifetime) alongside $18$ `light_peer` nodes ($1\text{ GiB}$ data, $2\text{ MiB/s}$ up/down, joining at $t = 0$, $30\text{-day}$ mean lifetime) over $14\text{ days}$ (`30-minute` sampling interval), comparing `max=1`, `max=2`, and `max=0`.

<figure align="center" style="break-inside: avoid; page-break-inside: avoid;">
  <img src="figures/exp3_asymmetric_parallelism_s67.png" alt="Concurrency levels in asymmetric networks (seed 67)" width="90%">
  <figcaption><em>Figure 4a &mdash; Impact of concurrency limits (<code>max=1, 2, 0</code>) in an asymmetric heavy/light peer network (<code>seed=67</code>).</em></figcaption>
</figure>

<figure align="center" style="break-inside: avoid; page-break-inside: avoid;">
  <img src="figures/exp3_asymmetric_parallelism_s420.png" alt="Concurrency levels in asymmetric networks (seed 420)" width="90%">
  <figcaption><em>Figure 4b &mdash; Impact of concurrency limits (<code>max=1, 2, 0</code>) in an asymmetric heavy/light peer network (<code>seed=420</code>).</em></figcaption>
</figure>

**Analysis:** During the first $2\text{ hours}$, the $18$ `light_peer` nodes account for $47.4\%$ of total dataset bytes ($18\text{ GiB} / 38\text{ GiB}$) and complete their backups before the `heavy_node` peers arrive. Once the two $10\text{ GiB}$ nodes join at $t = 2\text{ hours}$ and subsequently undergo periodic $7\text{-day}$ failures, the plots highlight the distinction between bulk ingestion and incremental repair:

* **Faster bulk ingestion at arrival:** Immediately after $t = 2\text{ hours}$ (days $0\text{--}0.5$ in both `seed=67` and `seed=420`), `Dynamic Saturation (max=0)` and `2 Streams (max=2)` reach $100\%$ primary and target replicas noticeably faster than `1 Stream (max=1)`, because `max=1` bottlenecks a `heavy_node` at a single `light_peer`'s $2\text{ MiB/s}$ rate instead of aggregating up to $10\text{ MiB/s}$ across parallel receivers.
* **Availability-bound steady-state healing:** During later single-node failure recoveries (such as days $3.5\text{--}5.5$ in `seed=67` and days $7.4\text{--}9.8$ in `seed=420`), recovery completion is no longer strictly ordered by `max` (`max=1` or `max=2` occasionally reaches $100\%$ earlier than `max=0`). Because scheduling extra concurrent streams draws additional random peer selections, the PRNG trajectories diverge over time; once only a few $1280\text{ MiB}$ blocks require repair, healing latency is dominated by whether the specific holder or receiver is currently in a $16\text{-hour}$ `Offline` period, and splitting bandwidth across many concurrent transfers slightly increases individual block transfer duration and exposure to mid-transfer disconnections.
* **Tail resilience across seeds:** In `seed=67` and `seed=420`, all three concurrency limits complete the $14\text{-day}$ run with **$0$ permanently lost nodes**. While `Dynamic Saturation (max=0)` achieved $0$ losses across all $5/5$ exploratory seeds (whereas `max=2` lost $1\text{--}3$ `light_peer` nodes in $2/5$ seeds during correlated repair bursts), expanding the evaluation to **30 seeds** (Table 1) shows that rare single-node tail losses occur at a comparable $3\%\text{--}10\%$ seed rate across all concurrency modes ($27/30$ to $29/30$ zero-loss seeds), whereas `max=0`'s consistent advantage lies in cutting mean primary $100\%$ protection time nearly $3\times$ (`5h 26m` vs. `13h 26m` and `15h 34m`).

### Experiment 4: Replication Factor Trade-off Under High Churn

To quantify the marginal benefit of additional replicas under severe node churn (`average_lifetime = 15 days`, `average_recover_time = 3 days`, $20$ peers with $1\text{ GiB}$ data and $6\text{ GiB}$ storage), `churn_copies*.cfg` evaluates $\text{copies} \in \{1, 2, 3\}$ over $2\text{ years}$ ($730\text{ days}$, `2-day` sampling interval).

<figure align="center" style="break-inside: avoid; page-break-inside: avoid;">
  <img src="figures/exp4_replication_tradeoff_s67.png" alt="Replication factor trade-off under high churn (seed 67)" width="90%">
  <figcaption><em>Figure 5a &mdash; Replication factor trade-off (<code>copies = 1, 2, 3</code>) under high churn over 2 years (<code>seed=67</code>).</em></figcaption>
</figure>

<figure align="center" style="break-inside: avoid; page-break-inside: avoid;">
  <img src="figures/exp4_replication_tradeoff_s420.png" alt="Replication factor trade-off under high churn (seed 420)" width="90%">
  <figcaption><em>Figure 5b &mdash; Replication factor trade-off (<code>copies = 1, 2, 3</code>) under high churn over 2 years (<code>seed=420</code>).</em></figcaption>
</figure>

**Analysis:** Increasing the replication factor produces a clear, monotonic improvement in survival time and retained data across both seeds:

* **`copies = 1` (blue):** Single-copy storage collapses rapidly under $15\text{-day}$ lifetimes&mdash;all **$20/20$ nodes** ($\approx 18.6\text{ GiB}$) suffer permanent data loss within the first $145\text{ days}$ (`seed=67`) and $72\text{ days}$ (`seed=420`).
* **`copies = 2` (orange):** Doubling redundancy substantially slows data erosion, yet correlated failures during $3\text{-day}$ repair windows still exhaust the network over $2\text{ years}$ ($19/20$ nodes lost by day $215$ in `seed=67`; $20/20$ nodes lost by day $485$ in `seed=420`).
* **`copies = 3` (green):** Three replicas stabilize long-term retention, keeping **$6/20$ nodes ($30\%$ of the dataset)** intact at day $730$ in both seeds ($14$ nodes / $\approx 13.0\text{ GiB}$ lost). However, `Target Replicas Completed` exhibits persistent high-frequency fluctuations around $30\%\text{--}50\%$, illustrating the rising background bandwidth required to continuously maintain three copies per fragment under heavy churn.

### Experiment 5: Pure Erasure Coding vs. Replication + EC at Equal Overhead

We compare two redundancy schemes sharing the **exact same $2.5\times$ storage and initial transfer overhead** ($20$ remote blocks of $128\text{ MiB} = 2.5\text{ GiB}$ per peer across $25$ peers) under extreme stress churn (`average_lifetime = 5 days`, `average_recover_time = 3 days`) over $180\text{ days}$ (`1-day` sampling interval):

* **Pure Erasure Coding (`ec_n20_c1.cfg`):** $n = 20, k = 8, \text{copies} = 1$.
* **Replication + EC (`rep_n10_c2.cfg`):** $n = 10, k = 8, \text{copies} = 2$.

<figure align="center" style="break-inside: avoid; page-break-inside: avoid;">
  <img src="figures/exp5_ec_vs_replication_s67.png" alt="Pure Erasure Coding vs. Replication + EC at 2.5x overhead (seed 67)" width="90%">
  <figcaption><em>Figure 6a &mdash; Pure Erasure Coding (<code>n=20, k=8, copies=1</code>) vs. Replication + EC (<code>n=10, k=8, copies=2</code>) at equal 2.5× overhead (<code>seed=67</code>).</em></figcaption>
</figure>

<figure align="center" style="break-inside: avoid; page-break-inside: avoid;">
  <img src="figures/exp5_ec_vs_replication_s420.png" alt="Pure Erasure Coding vs. Replication + EC at 2.5x overhead (seed 420)" width="90%">
  <figcaption><em>Figure 6b &mdash; Pure Erasure Coding (<code>n=20, k=8, copies=1</code>) vs. Replication + EC (<code>n=10, k=8, copies=2</code>) at equal 2.5× overhead (<code>seed=420</code>).</em></figcaption>
</figure>

**Analysis:** Under extreme stress where the recovery-to-lifetime ratio reaches $T_{\text{rec}} / L = 3/5 = 0.6$ (meaning a peer fails again before completing recovery with probability $\frac{T_{\text{rec}}}{L + T_{\text{rec}}} = \frac{3}{5 + 3} = 37.5\%$ under exponential recovery times), both configurations operate in a supercritical churn regime and eventually lose all $25$ nodes ($\approx 23.3\text{ GiB}$) within $40\text{--}95\text{ days}$, exposing two competing effects:

* **Combinatorial fault tolerance vs. read availability:** Theoretically, `ec_n20_c1` tolerates up to $n - k = 12$ simultaneous holder failures out of $20$, whereas `rep_n10_c2` loses data if both holders of just $3$ twin pairs ($6$ peers) fail together. In `seed=67`, this combinatorial advantage allows `ec_n20_c1` to outlast `rep_n10_c2` ($70\text{ days}$ vs. $50\text{ days}$). Conversely, having `copies=2` in `rep_n10_c2` increases the probability by $1.67\times$ (nearly doubling it, from $8/24 = 33.3\%$ to $1 - (16/24)^2 = 55.6\%$) that at least one holder of a needed fragment is immediately online during the $8\text{ h}/24\text{ h}$ diurnal cycle to serve a restore before the next crash.
* **Tail variance across seeds:** Because these two effects nearly offset each other under extreme churn, total extinction time exhibits noticeable tail variance across seeds: in `seed=420` both curves collapse almost simultaneously ($40\text{ days}$ vs. $43\text{ days}$), while in `seed=404` `ec_n20_c1` loses fewer nodes during the main wave (days $10\text{--}30$) before a single lone survivor in `rep_n10_c2` ($1/25$ nodes) persists until day $92$ vs. day $60$. This tail sensitivity motivates evaluating mean and dispersion metrics across all 30 seeds in Table 1.

### Experiment 6: Random vs. Smart Peer Selection in Heterogeneous Networks

Finally, `heterogeneous.cfg` evaluates `--peer-policy random` versus `--peer-policy smart` over $1\text{ year}$ ($365\text{ days}$, `2-day` sampling interval) in a skewed $28$-node network composed of $4$ `stable_peer` nodes ($2\text{ GiB}$ data, $20\text{ h}$ uptime, $180\text{ d}$ lifetime, $10\text{ MiB/s}$ up), $8$ `standard_peer` nodes ($1\text{ GiB}$ data, $8\text{ h}$ uptime, $45\text{ d}$ lifetime, $2\text{ MiB/s}$ up), and $16$ `volatile_peer` nodes ($1\text{ GiB}$ data, $2\text{ h}$ uptime, $22\text{ h}$ downtime, $5\text{ d}$ lifetime, $500\text{ KiB/s}$ up).

<figure align="center" style="break-inside: avoid; page-break-inside: avoid;">
  <img src="figures/exp6_peer_selection_s67.png" alt="Random vs. Smart peer selection in heterogeneous networks (seed 67)" width="90%">
  <figcaption><em>Figure 7a &mdash; Random vs. Smart peer selection in a heterogeneous network over 1 year (<code>seed=67</code>).</em></figcaption>
</figure>

<figure align="center" style="break-inside: avoid; page-break-inside: avoid;">
  <img src="figures/exp6_peer_selection_s420.png" alt="Random vs. Smart peer selection in heterogeneous networks (seed 420)" width="90%">
  <figcaption><em>Figure 7b &mdash; Random vs. Smart peer selection in a heterogeneous network over 1 year (<code>seed=420</code>).</em></figcaption>
</figure>

**Analysis:** The `smart` policy dramatically improves data survival across both seeds by steering replicas away from the $16$ unstable `volatile_peer` nodes:

* **Drastic reduction in permanent data loss:** In `seed=67`, `random` loses **$6$ nodes** ($\approx 6.5\text{ GiB}$, depressing primary backup coverage to $\approx 82\%$), whereas `smart` limits losses to **$2$ nodes** ($\approx 1.9\text{ GiB}$, sustaining primary and target replica coverage steady at **$\approx 94\%$**). In `seed=420`, `random` loses **$4$ nodes** ($\approx 4.7\text{ GiB}$, primary coverage $\approx 87\%$), whereas `smart` achieves **$0$ permanently lost nodes (`0 bytes` lost)** over the entire year&mdash;keeping primary backup coverage pinned at **$99.99\%$** on the `logit` scale and rapidly healing target replicas back to $99\%\text{--}99.99\%$ after every failure.
* **Mechanism of improvement:** By weighting candidate selection with $A(p) \cdot D(\text{self}, p) \cdot R(\text{self}, p)$, `smart` concentrates remote fragments on `stable_peer` ($A = 0.833$, $L = 180\text{ d}$) and `standard_peer` ($A = 0.333$, $L = 45\text{ d}$) hosts instead of `volatile_peer` nodes ($A = 0.083$, $L = 5\text{ d}$), while preferentially restoring from $10\text{ MiB/s}$ sources rather than $500\text{ KiB/s}$ bottlenecks.

### Statistical Validation Across 30 Seeds

While time-series plots capture event-driven transients (such as step-wise losses and repair bursts that point-wise averaging would smooth out), summarizing scalar outcomes across **30 independent random seeds** confirms that the qualitative rankings observed in `seed=67` and `seed=420` hold systematically across random realizations. Table 1 reports the mean and standard deviation ($\mu \pm \sigma$) of final dataset coverage, permanently lost nodes, startup latency, and network bandwidth utilization (time-averaged across the full simulation horizon, including post-startup idle periods) for all workloads.

| Exp.         | Configuration                      | Final Primary Coverage (%) | Final Target Replicas (%) | Lost Nodes ($\mu \pm \sigma$) | Zero-Loss Seeds | Startup (`Primary` / `Full`) | Avg. Bandwidth (`Bkp` / `Rst` / `Wst` %) |
| :----------- | :--------------------------------- | :------------------------: | :-----------------------: | :-----------------------------: | :-------------: | :-------------------------------: | :--------------------------------------------: |
| **1a** | P2P (`copies=2`, 2 h)            |     $99.23 \pm 1.55$     |    $98.18 \pm 2.29$    |        $0.00 \pm 0.00$        |      30/30      | 13m 11s (21/30) / 24m 47s (14/30) |              18.38 / 0.00 / 0.02              |
| **1a** | Client-Server (`copies=1`, 2 h)  |     $98.45 \pm 2.13$     |    $98.45 \pm 2.13$    |        $0.03 \pm 0.18$        |      29/30      |     22m (16/30) / 22m (16/30)     |               4.39 / 0.00 / 0.00               |
| **1b** | P2P (`copies=2`, 2 yr)           |    $70.20 \pm 12.65$    |    $68.40 \pm 12.56$    |        $5.90 \pm 2.52$        |      0/30      |     2d 10h / 12d 21h (28/30)     |               0.05 / 0.02 / 0.00               |
| **1b** | Client-Server (`copies=1`, 2 yr) |    $35.75 \pm 15.70$    |    $35.75 \pm 15.70$    |       $12.77 \pm 3.16$       |      0/30      |   5d 2h (22/30) / 5d 2h (22/30)   |               0.01 / 0.01 / 0.00               |
| **2**  | Single Stream (`max=1`)          |    $100.00 \pm 0.00$    |    $99.75 \pm 1.37$    |        $0.00 \pm 0.00$        |      30/30      |     51m 26s / 1h 40m (29/30)     |               8.21 / 0.00 / 0.00               |
| **2**  | Dynamic Parallel (`max=0`)       |    $100.00 \pm 0.00$    |    $100.00 \pm 0.00$    |        $0.00 \pm 0.00$        |      30/30      |         13m 58s / 25m 34s         |               8.24 / 0.00 / 0.01               |
| **3**  | Asymmetric (`max=1`)             |     $98.91 \pm 4.82$     |    $96.69 \pm 5.35$    |        $0.10 \pm 0.31$        |      27/30      | 15h 34m (29/30) / 1d 23h (29/30) |               0.21 / 0.06 / 0.00               |
| **3**  | Asymmetric (`max=2`)             |     $99.69 \pm 1.07$     |    $97.36 \pm 2.70$    |        $0.03 \pm 0.18$        |      29/30      |      13h 26m / 1d 3h (29/30)      |               0.21 / 0.06 / 0.00               |
| **3**  | Asymmetric (`max=0`)             |     $98.70 \pm 4.86$     |    $96.97 \pm 5.75$    |        $0.10 \pm 0.31$        |      27/30      |      5h 26m / 1d 9h (29/30)      |               0.21 / 0.06 / 0.00               |
| **4**  | Churn (`copies=1`)               |     $0.00 \pm 0.00$     |     $0.00 \pm 0.00$     |       $20.00 \pm 0.00$       |      0/30      |   2d 21h (7/30) / 2d 21h (7/30)   |               0.01 / 0.00 / 0.00               |
| **4**  | Churn (`copies=2`)               |     $1.60 \pm 3.13$     |     $1.43 \pm 2.75$     |       $19.67 \pm 0.66$       |      0/30      |  2d 16h (24/30) / 4d 18h (8/30)  |               0.04 / 0.01 / 0.00               |
| **4**  | Churn (`copies=3`)               |     $20.17 \pm 9.24$     |    $18.93 \pm 8.76$    |       $15.93 \pm 1.89$       |      0/30      |  2d 14h (28/30) / 14d 5h (9/30)  |               0.10 / 0.02 / 0.00               |
| **5**  | Pure EC (`n=20, k=8, c=1`)       |     $0.00 \pm 0.00$     |     $0.00 \pm 0.00$     |       $25.00 \pm 0.00$       |      0/30      |                N/A                |               0.03 / 0.01 / 0.00               |
| **5**  | Rep + EC (`n=10, k=8, c=2`)      |     $0.00 \pm 0.00$     |     $0.00 \pm 0.00$     |       $25.00 \pm 0.00$       |      0/30      |        1d 3h (7/30) / N/A        |               0.04 / 0.01 / 0.00               |
| **6**  | Policy: `random`                 |     $88.18 \pm 5.61$     |    $87.24 \pm 5.72$    |        $3.77 \pm 1.79$        |      0/30      |        9d 8h (3/30) / N/A        |               0.03 / 0.04 / 0.00               |
| **6**  | Policy: `smart`                  |     $95.10 \pm 4.32$     |    $94.30 \pm 5.76$    |        $1.57 \pm 1.38$        |      8/30      |   3d 2h (11/30) / 9d 2h (11/30)   |               0.01 / 0.04 / 0.00               |

*Table 1: Aggregated simulation metrics ($\mu \pm \sigma$) across 30 independent random seeds ($\text{seed} \in [100, 129]$).*

**Summary of Multi-Seed Findings:** Across all 30 seeds, the quantitative aggregates confirm the core architectural trade-offs identified in the time-series analysis: dynamic *max-min fair* saturation (`max=0`) cuts full startup latency by roughly $4\times$ in asymmetric startup topologies (Experiment 2) and reduces primary $100\%$ protection time nearly $3\times$ under asymmetric churn (Experiment 3); multi-replica P2P more than doubles long-term data retention over single-copy Client-Server at the cost of higher steady-state repair traffic (Experiment 1b); increasing `copies` from $1$ to $3$ yields monotonic gains in survival under heavy churn (Experiment 4); and `smart` peer selection more than halves mean lost nodes, achieves $8/30$ zero-loss runs (versus $0/30$ for `random`), and cuts background backup maintenance overhead by $3\times$ in heterogeneous networks (Experiment 6).

## LLM Usage

In accordance with the guidelines, we declare that we exclusively used **Gemini 4 Hydrogen** (standard web interface) according to the following process:

1. **Report drafting and formatting:** Given the substantial architectural and algorithmic complexity of the simulator extensions (specifically water-filling max-min fair bandwidth allocation over bipartite connected components), we deliberately chose to dedicate the vast majority of our time and attention to designing, implementing, debugging, and validating the source code and experiments. To optimize our workflow, we used the LLM to draft and organize the text of this report. Every section of the report was subsequently reviewed, cross-checked against our simulation data, and refined by us.
2. **Multi-seed statistical aggregation scripts:** The post-processing script (`benchmark_seeds.py`) and batch execution runner (`run_benchmarks.sh`) used to execute the 30-seed benchmark suite and generate the Markdown summary table (Table 1) were written entirely by the LLM, and subsequently verified and run by us.
3. **Data visualization:** Guidance on configuring plots and formatting with `matplotlib`.
4. **Post-writing code review:** Qualitative review of our already-written code from a software engineering perspective (code clarity and efficiency).

## Post-Peer-Review Revisions

*(This section is reserved for documenting updates and improvements resulting from the peer-review process).*
