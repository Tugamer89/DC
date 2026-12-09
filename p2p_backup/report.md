# Extending a Peer-to-Peer Backup Simulator: Multi-Replica Redundancy, Max-Min Fair Parallelism, and Smart Peer Selection

## Motivation and Research Questions

The baseline simulator exhibits significant limitations compared to real world decentralized storage systems: it restricts each fragment to a single remote copy, serializes network transfers to at most one upload and one download per node, and selects storage peers uniformly at random.

This extension introduces multi-copy redundancy, parallel transfers governed by dynamic max-min fair bandwidth allocation, a heuristic peer selection policy, and a continuous metrics monitoring subsystem to answer three research questions:

* **Parallelism and Bandwidth Saturation:** How effectively do dynamic parallel transfers regulated by *max-min fair* allocation reduce the initial network protection time (*startup time*) and improve bandwidth utilization compared to single-stream transfers, particularly in topologies with asymmetric link capacities?
* **Replication Factor vs. Erasure Coding:** Given the exact same total storage overhead ($\frac{n}{k} \times \text{copies}$), which strategy provides stronger resilience against permanent data loss under high *churn* and irreversible node failures: maintaining multiple full replicas of each fragment ($\text{copies} > 1$) or increasing the Erasure Coding expansion factor ($n$ larger with $\text{copies} = 1$)?
* **Smart Peer Selection:** In heterogeneous networks comprising both highly reliable nodes and volatile peers, to what extent does a selection policy combining availability, durability, and estimated restore throughput (`smart`) reduce permanent data loss and wasted bandwidth compared to random selection (`random`)?

## Architecture and Implementation Details

### Multi-Copy Support and Replica Dispersion

The `Node` data model was extended with the `copies` parameter ($\ge 1$) and by replacing single-peer tracking with `backed_up_blocks: list[set[Node]]`. To maximize fault tolerance:

* **Cross-block balancing (`find_block_to_back_up`):** A node always prioritizes the block with the fewest completed or in-flight replicas (`len(peers) + ongoing_backup[block_id] < self.copies`). Consequently, the system ensures every block has at least one remote copy before creating second or third replicas.
* **Cross-peer dispersion (`schedule_next_upload` / `schedule_next_download`):** Eligible destination peers (online, possessing sufficient free space net of active downloads, and not already storing that specific `block_id`) are sorted primarily by the **ascending number of blocks belonging to the same owner already stored on that peer** (including in-flight transfers). This prevents concentrating multiple fragments of the same node onto a single peer, isolating the blast radius of individual node failures.
* **Permanent data loss (`check_perm_data_loss`):** A node suffers irreversible data loss whenever the count of recoverable fragments, either held locally (`local_blocks[i]`) or stored on at least one remote peer (`len(backed_up_blocks[i]) > 0`), drops strictly below $k$. This typically occurs when a node fails and an insufficient number of its data blocks have been saved elsewhere within the network.

### Parallel Transfers and Max-Min Fair Allocation on Connected Components

Each node tracks sets of concurrent transfers (`current_uploads`, `current_downloads`), bounded by `--max-uploads` and `--max-downloads` (where `0` enables **dynamic saturation**, allowing new transfers as long as unallocated bandwidth exceeds $10^{-6}\text{ B/s}$).

Whenever a transfer starts (`start_transfer`) or finishes/cancels (`remove_transfer`), `reallocate_bandwidth()` updates transfer rates via a **water-filling max-min fair** algorithm:

1. **Connected component isolation (`_collect_contended_component`):** Rather than recomputing rates globally across the entire network, a BFS traversal over the bipartite active-transfer graph extracts only the connected component reachable from the affected uploader and downloader, substantially reducing computational overhead in large networks.
2. **Water-filling:** At each step, the algorithm identifies the tightest link bottleneck $\min\left(\frac{B_{\text{up},u}}{|\mathcal{U}_u|}, \frac{B_{\text{down},d}}{|\mathcal{D}_d|}\right)$, freezes all flows constrained by that bottleneck, and subtracts their allocated bandwidth from the corresponding endpoints until all flows in the component are assigned.
3. **Checkpointing and versioning (`Transfer.version`):** For any active transfer whose rate changes beyond floating-point tolerance, bytes transferred up to $t_{\text{now}}$ are checkpointed (`bytes_transferred = current_bytes(self.t)`), `version` is incremented, and a new `TransferComplete` event is scheduled with delay $\text{remaining\_bytes} / \text{new\_speed}$. Stale completion events carrying outdated versions are discarded in $O(1)$.
4. **Wasted bandwidth accounting:** When an `Offline` or `Fail` event occurs, all active transfers involving that node are aborted (`canceled=True`) and their partially transmitted bytes are accumulated into `wasted_bytes`.

### Smart Peer Selection Policy

When `--peer-policy smart` is enabled, candidate peers $p$ are scored via `Node.peer_score(p)`, formulated as the product of three physically meaningful factors:
$$\text{score}(p) = \underbrace{\frac{U_p}{U_p + D_p}}_{\text{Availability } A(p)} \cdot \underbrace{\exp\left(-\frac{T_{\text{rec},\text{self}}}{L_p}\right)}_{\text{Durability } D(\text{self}, p)} \cdot \underbrace{\min\left(\frac{B_{\text{up},p}}{|\mathcal{U}_p| + 1}, B_{\text{down},\text{self}}\right)}_{\text{Estimated Restore Speed } R(\text{self}, p)}$$
where $U_p$ and $D_p$ denote `average_uptime` and `average_downtime`, $T_{\text{rec},\text{self}}$ is the owner's mean recovery time, $L_p$ is the remote peer's `average_lifetime`, and $R(\text{self}, p)$ estimates achievable download throughput accounting for existing upload contention on $p$.

During **backup**, `peer_score` acts as a tie-breaker among peers holding the same minimal number of the owner's blocks, steering replicas toward stable, long-lived nodes.

During **restore**, the recovering node selects the online holder with the highest `peer_score` (`max(available_peers, key=self.peer_score)`), minimizing both recovery duration and the probability of mid-transfer disconnection.

### Periodic Metrics Monitoring

The `MonitorBackup` event periodically samples the percentage breakdown of aggregate network upload capacity ($\sum u_i \cdot \Delta t$) into four mutually exclusive components (`net_backup_pct`, `net_restore_pct`, `net_wasted_pct`, `net_idle_pct`), accurately accounting for in-flight bytes via `TrafficSnapshot`. It also tracks primary backup coverage (`backup_pct`, at least 1 copy), full target replica completion (`backup_copies_pct`), cumulative losses (`lost_nodes`, `lost_bytes`), and network startup time.

## Experimental Setup and Multi-Seed Consistency

All workload configurations are defined in dedicated `.cfg` files and automated via `p2p_backup/run_experiments.sh`. To verify that our observations are representative and not artifacts of a specific random sequence, every experiment was executed across **5 independent random seeds** ($\text{seed} \in \{67, 104, 314, 404, 420\}$).

Across all five seeds, the simulations exhibited highly consistent dynamics and identical qualitative trends for every scenario. To avoid presenting redundant tables of summary statistics and keep the analysis clear and readable, we present the time-series plots and quantitative discussion below for **two representative seeds** (`seed=67` and `seed=404`).

## Experimental Results and Analysis

### Experiments 1 & 2: Startup Transient and P2P vs. Client-Server Architecture

Comparing `p2p.cfg` ($20$ peers, $n=10, k=8, \text{copies}=2$) against `client_server.cfg` ($1$ client backed up onto $10$ high-availability servers) over $10$ years, inspecting the initial $2$-hour startup phase under single-stream (`max-uploads=1` and `max-downloads=1`) versus dynamic parallel transfers (`max-uploads=0` and `max-downloads=0`), reveals a dramatic difference in convergence speed across both representative seeds (`seed=67` and `seed=404`).

<figure align="center" style="break-inside: avoid; page-break-inside: avoid;">
  <img src="results/exp2_startup_comparison_s67.png" alt="Startup transient and P2P vs. Client-Server comparison (seed 67)" width="90%">
  <figcaption><em>Figure 1a - Startup transient and P2P vs. Client-Server architecture comparison (<code>seed=67</code>).</em></figcaption>
</figure>

<figure align="center" style="break-inside: avoid; page-break-inside: avoid;">
  <img src="results/exp2_startup_comparison_s404.png" alt="Startup transient and P2P vs. Client-Server comparison (seed 404)" width="90%">
  <figcaption><em>Figure 1b - Startup transient and P2P vs. Client-Server architecture comparison (<code>seed=404</code>).</em></figcaption>
</figure>

**Analysis:** In the P2P topology with `max-uploads=1` and `max-downloads=1`, a downloading node is bottlenecked by the upload speed of a single sender ($2\text{ MiB/s}$ upload vs. $10\text{ MiB/s}$ download), leaving $80\%$ of its download capacity idle during the critical initial backup phase. Enabling dynamic saturation (`max-uploads=0` and `max-downloads=0`) allows *max-min fair* allocation to multiplex up to $5$ concurrent incoming streams of $2\text{ MiB/s}$ per node, fully saturating download links and cutting the network startup time by roughly a factor of five in both seeds.

### Experiment 3: Concurrency Levels in Asymmetric Networks

The `asymmetric.cfg` scenario models $2$ `heavy_node` peers ($10\text{ GiB}$ data, $10\text{ MiB/s}$ up/down, joining at $t = 2\text{ hours}$) alongside $18$ `light_peer` nodes ($1\text{ GiB}$ data, $2\text{ MiB/s}$ up, $10\text{ MiB/s}$ down) over $60$ days, evaluated with concurrency limits `max=1`, `max=2`, and `max=0`.

<figure align="center" style="break-inside: avoid; page-break-inside: avoid;">
  <img src="results/exp3_asymmetric_parallelism_s67.png" alt="Concurrency levels in asymmetric networks (seed 67)" width="90%">
  <figcaption><em>Figure 2a — Concurrency levels (<code>max=1, 2, 0</code>) in asymmetric networks (<code>seed=67</code>).</em></figcaption>
</figure>

<figure align="center" style="break-inside: avoid; page-break-inside: avoid;">
  <img src="results/exp3_asymmetric_parallelism_s404.png" alt="Concurrency levels in asymmetric networks (seed 404)" width="90%">
  <figcaption><em>Figure 2b — Concurrency levels (<code>max=1, 2, 0</code>) in asymmetric networks (<code>seed=404</code>).</em></figcaption>
</figure>

**Analysis and observed trade-off:** When a `heavy_node` joins at $t = 2\text{ hours}$, `max=1` restricts it to uploading to and downloading from a single `light_peer` at a time, creating a severe throughput bottleneck. With `max=0`, the `heavy_node` distributes outgoing fragments across all online `light_peer` nodes simultaneously, rapidly reaching $100\%$ target replicas. Both representative seeds also highlight an insightful trade-off: `net_wasted_pct` increases slightly from `max=1` to `max=0` because having more concurrent transfers in flight means a node going `Offline` aborts multiple partial block transfers at once. Nevertheless, the substantial reduction in exposure time prior to full backup protection far outweighs this minor wasted-bandwidth overhead.

### Experiments 4 & 5: Replication Factor vs. Erasure Coding

Under high churn (`average_lifetime = 20 days`, `average_recover_time = 2 days`, $25$ peers), we first vary the replication factor (`copies = 1, 2, 3` in `churn_copies*.cfg` over $5$ years) and then compare two configurations sharing the **exact same $2.5\times$ storage overhead** ($20$ remote fragments of $128\text{ MiB}$ per node over $1$ year):

* **Pure Erasure Coding (`ec_n20_c1.cfg`):** $n = 20, k = 8, \text{copies} = 1$.
* **Replication + EC (`rep_n10_c2.cfg`):** $n = 10, k = 8, \text{copies} = 2$.

<figure align="center" style="break-inside: avoid; page-break-inside: avoid;">
  <img src="results/exp4_replication_tradeoff_s67.png" alt="Replication factor trade-off under high churn (seed 67)" width="90%">
  <figcaption><em>Figure 3a — Replication factor trade-off (<code>copies = 1, 2, 3</code>) under high churn (<code>seed=67</code>).</em></figcaption>
</figure>

<figure align="center" style="break-inside: avoid; page-break-inside: avoid;">
  <img src="results/exp4_replication_tradeoff_s404.png" alt="Replication factor trade-off under high churn (seed 404)" width="90%">
  <figcaption><em>Figure 3b — Replication factor trade-off (<code>copies = 1, 2, 3</code>) under high churn (<code>seed=404</code>).</em></figcaption>
</figure>

<figure align="center" style="break-inside: avoid; page-break-inside: avoid;">
  <img src="results/exp5_ec_vs_replication_s67.png" alt="Pure Erasure Coding vs. Replication + EC at 2.5x storage overhead (seed 67)" width="90%">
  <figcaption><em>Figure 4a — Pure Erasure Coding (<code>n=20, k=8, copies=1</code>) vs. Replication + EC (<code>n=10, k=8, copies=2</code>) at equal 2.5× storage overhead (<code>seed=67</code>).</em></figcaption>
</figure>

<figure align="center" style="break-inside: avoid; page-break-inside: avoid;">
  <img src="results/exp5_ec_vs_replication_s404.png" alt="Pure Erasure Coding vs. Replication + EC at 2.5x storage overhead (seed 404)" width="90%">
  <figcaption><em>Figure 4b — Pure Erasure Coding (<code>n=20, k=8, copies=1</code>) vs. Replication + EC (<code>n=10, k=8, copies=2</code>) at equal 2.5× storage overhead (<code>seed=404</code>).</em></figcaption>
</figure>

**Key finding and theoretical explanation:** Across both seeds, **Pure Erasure Coding (`ec_n20_c1`) achieves markedly higher durability than `rep_n10_c2` at identical storage cost ($2.5\times$)**. In `ec_n20_c1`, the $20$ distinct fragments are spread across $20$ different peers, and permanent data loss requires at least $n - k + 1 = 13$ concurrent peer failures before repair completes. Conversely, in `rep_n10_c2`, fragments are grouped into $10$ twin pairs: if the holders of just **3 specific pairs** ($6$ peers in total) fail concurrently, the number of recoverable fragments drops to $7 < k = 8$, causing permanent data loss. The trade-off observed in the bandwidth plots is that `ec_n20_c1` must contact at least $8$ distinct online peers to reconstruct lost data, making recovery slightly more dependent on instantaneous peer availability.

### Experiment 6: Random vs. Smart Peer Selection in Heterogeneous Networks

The `heterogeneous.cfg` scenario mixes $4$ `stable_peer` nodes ($20\text{ h}$ uptime, $180\text{ d}$ lifetime, $10\text{ MiB/s}$ up), $8$ `standard_peer` nodes ($8\text{ h}$ uptime, $45\text{ d}$ lifetime), and $12$ `volatile_peer` nodes ($2\text{ h}$ uptime, $15\text{ d}$ lifetime, $500\text{ KiB/s}$ up) over $2$ years.

<figure align="center" style="break-inside: avoid; page-break-inside: avoid;">
  <img src="results/exp6_peer_selection_s67.png" alt="Random vs. Smart peer selection in heterogeneous networks (seed 67)" width="90%">
  <figcaption><em>Figure 5a — Random vs. Smart peer selection in heterogeneous networks (<code>seed=67</code>).</em></figcaption>
</figure>

<figure align="center" style="break-inside: avoid; page-break-inside: avoid;">
  <img src="results/exp6_peer_selection_s404.png" alt="Random vs. Smart peer selection in heterogeneous networks (seed 404)" width="90%">
  <figcaption><em>Figure 5b — Random vs. Smart peer selection in heterogeneous networks (<code>seed=404</code>).</em></figcaption>
</figure>

**Analysis:** Under `random` selection, half of all candidate peers belong to the `volatile_peer` class: replicas are frequently placed on nodes that disconnect every $2$ hours (generating substantial `net_wasted_pct` from interrupted transfers) and crash every $15$ days (triggering cascading data losses). In both `seed=67` and `seed=404`, the `smart` policy steers backups toward `stable_peer` and `standard_peer` nodes via the availability $A(p)$ and durability $D(\text{self}, p)$ score terms, and prioritizes high-bandwidth sources ($10\text{ MiB/s}$ vs. $500\text{ KiB/s}$) during restore, substantially curbing both permanent data loss and wasted network capacity.

## LLM Usage

In accordance with the guidelines, we declare that we exclusively used **Gemini 4 Hydrogen** (standard web interface) according to the following process:

1. **Report drafting and formatting:** Given the substantial architectural and algorithmic complexity of the simulator extensions (specifically water-filling max-min fair bandwidth allocation over bipartite connected components), we deliberately chose to dedicate the vast majority of our time and attention to designing, implementing, debugging, and validating the source code and experiments. To optimize our workflow, we used the LLM to draft and organize the text of this report. Every section of the report was subsequently reviewed, cross-checked against our simulation data, and refined by us.
2. **Experimental data interpretation:** Advisory assistance in interpreting initial experimental results.
3. **Data visualization:** Guidance on configuring plots and formatting with `matplotlib`.
4. **Post-writing code review:** Qualitative review of our already-written code from a software engineering perspective (code clarity and efficiency).

## Post-Peer-Review Revisions

*(This section is reserved for documenting updates and improvements resulting from the peer-review process).*
