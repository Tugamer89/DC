#!/usr/bin/env python

import argparse
import configparser
import csv
import logging
import math
import random
from dataclasses import dataclass
from random import expovariate, shuffle

# the humanfriendly library (https://humanfriendly.readthedocs.io/en/latest/) lets us pass parameters in human-readable
# format (e.g., "500 KiB" or "5 days"). You can safely remove this if you don't want to install it on your system, but
# then you'll need to handle sizes in bytes and time spans in seconds--or write your own alternative.
# It should be trivial to install (e.g., apt install python3-humanfriendly or conda/pip install humanfriendly).
from humanfriendly import format_size, format_timespan, parse_size, parse_timespan

from queue_sim.discrete_event_sim import Event, Simulation

CSV_COLUMNS = [
    "time",
    "net_backup_pct",
    "net_restore_pct",
    "net_wasted_pct",
    "net_idle_pct",
    "backup_pct",
    "backup_copies_pct",
    "lost_nodes",
    "lost_bytes"
]


def exp_rv(mean):
    """Return an exponential random variable with the given mean."""
    return expovariate(1 / mean)


def shuffled(iterable):
    """Return a shuffled copy of the given iterable."""

    items = list(iterable)
    shuffle(items)
    return items


class Backup(Simulation):
    """Backup simulation.
    """

    # type annotations for `Node` are strings here to allow a forward declaration:
    # https://stackoverflow.com/questions/36193540/self-reference-or-forward-reference-of-type-annotations-in-python
    def __init__(self, nodes: list['Node'], peer_policy: str):
        super().__init__()  # call the __init__ method of parent class
        self.nodes: list[Node] = nodes
        self.peer_policy: str = peer_policy

        self.data_nodes: list[Node] = [n for n in nodes if n.n > 0 and n.data_size > 0]
        
        self.total_data_bytes: int = sum(n.n * n.block_size for n in self.data_nodes)
        self.total_backup_bytes: int = sum(n.n * n.block_size * n.copies for n in self.data_nodes)
        self.total_upload_speed: float = sum(n.upload_speed for n in nodes)

        self.permanently_lost_nodes: int = 0
        self.permanently_lost_bytes: int = 0
        self.backup_bytes: float = 0.0
        self.restore_bytes: float = 0.0
        self.wasted_bytes: float = 0.0
        
        self.monitored_backup_bytes: float = 0.0
        self.monitored_restore_bytes: float = 0.0
        self.monitored_wasted_bytes: float = 0.0
        
        self.startup_time: float | None = None
        self.active_transfers: set[Transfer] = set()

        # we add to the event queue the first event of each node going online and of failing
        for node in nodes:
            self.schedule(node.arrival_time, Online(node))
            self.schedule(node.arrival_time + exp_rv(node.average_lifetime), Fail(node))

    def start_transfer(self, uploader: 'Node', downloader: 'Node', block_id: int, is_restore: bool):
        block_size = downloader.block_size if is_restore else uploader.block_size

        transfer = Transfer(uploader, downloader, block_id, block_size, is_restore, self.t)
        self.active_transfers.add(transfer)
        uploader.current_uploads.add(transfer)
        downloader.current_downloads.add(transfer)

        self.reallocate_bandwidth(uploader, downloader)

    def remove_transfer(self, transfer: 'Transfer', canceled: bool):
        if not transfer.is_active:
            return
        
        sent = transfer.current_bytes(self.t) if canceled else float(transfer.block_size)
        unaccounted = max(0.0, sent - transfer.snapshot_bytes)
        transfer.snapshot_bytes = sent
        
        if canceled:
            self.wasted_bytes += sent
            self.monitored_wasted_bytes += unaccounted
        elif transfer.is_restore:
            self.monitored_restore_bytes += unaccounted
        else:
            self.monitored_backup_bytes += unaccounted

        transfer.is_active = False
        self.active_transfers.discard(transfer)
        transfer.uploader.current_uploads.discard(transfer)
        transfer.downloader.current_downloads.discard(transfer)

        self.reallocate_bandwidth(transfer.uploader, transfer.downloader)

    def reallocate_bandwidth(self, uploader: 'Node', downloader: 'Node') -> None:
        """Compute max-min fair rates only for the connected component affected by the transfer."""
        component_transfers, visited_up, visited_down = self._collect_contended_component(
            uploader, downloader
        )
        if not component_transfers:
            return

        rem_up = {n: n.upload_speed for n in visited_up if n.current_uploads}
        rem_down = {n: n.download_speed for n in visited_down if n.current_downloads}
        up_counts = {n: len(n.current_uploads) for n in rem_up}
        down_counts = {n: len(n.current_downloads) for n in rem_down}

        unfrozen = set(component_transfers)
        new_speeds: dict[Transfer, float] = {}

        # Water-filling max-min fair allocation restricted to the affected component
        while unfrozen:
            bottleneck = min(
                min(rem_up[t.uploader] / up_counts[t.uploader], rem_down[t.downloader] / down_counts[t.downloader])
                for t in unfrozen
            )
            newly_frozen = [
                t for t in unfrozen
                if math.isclose(
                    min(rem_up[t.uploader] / up_counts[t.uploader], rem_down[t.downloader] / down_counts[t.downloader]),
                    bottleneck,
                    rel_tol=1e-12,
                    abs_tol=1e-12,
                )
            ]
            for t in newly_frozen:
                new_speeds[t] = bottleneck
                rem_up[t.uploader] -= bottleneck
                rem_down[t.downloader] -= bottleneck
                up_counts[t.uploader] -= 1
                down_counts[t.downloader] -= 1
                unfrozen.remove(t)

        # Update node bandwidth usage and reschedule only flows whose rate actually changed
        for t, new_speed in new_speeds.items():
            t.uploader.used_upload_speed += new_speed
            t.downloader.used_download_speed += new_speed

            if math.isclose(new_speed, t.speed, rel_tol=1e-9, abs_tol=1e-12):
                continue

            t.bytes_transferred = t.current_bytes(self.t)
            t.last_update_time = self.t
            t.speed = new_speed
            t.version += 1

            delay = t.remaining_bytes(self.t) / new_speed if new_speed > 0 else float('inf')
            event_cls = BlockRestoreComplete if t.is_restore else BlockBackupComplete
            self.schedule(delay, event_cls(t, t.version))

    def _collect_contended_component(
        self,
        uploader: 'Node',
        downloader: 'Node',
    ) -> tuple[set['Transfer'], set['Node'], set['Node']]:
        """Collect transfers and endpoints reachable in the bipartite contention graph."""
        visited_up: set[Node] = {uploader}
        visited_down: set[Node] = {downloader}
        queue: list[tuple[Node, bool]] = [(uploader, True), (downloader, False)]
        component_transfers: set[Transfer] = set()

        while queue:
            node, is_up = queue.pop()
            if is_up:
                edges = [(t, t.downloader) for t in node.current_uploads]
                visited = visited_down
            else:
                edges = [(t, t.uploader) for t in node.current_downloads]
                visited = visited_up

            for transfer, peer in edges:
                if transfer in component_transfers:
                    continue
                component_transfers.add(transfer)
                if peer not in visited:
                    visited.add(peer)
                    queue.append((peer, not is_up))

        for node in visited_up:
            node.used_upload_speed = 0.0
        for node in visited_down:
            node.used_download_speed = 0.0

        return component_transfers, visited_up, visited_down

    def check_perm_data_loss(self, node: 'Node'):
        if node.n == 0 or node.data_lost:
            return

        recoverable_blocks = sum(
            1 for i in range(node.n)
            if node.local_blocks[i]
            or len(node.backed_up_blocks[i]) > 0
        )

        if recoverable_blocks < node.k:
            node.data_lost = True
            self.permanently_lost_nodes += 1
            self.permanently_lost_bytes += node.data_size
            self.log_info(f"PERMANENT DATA LOSS on node {node}: {recoverable_blocks} / {node.k} blocks recoverable")

    def log_info(self, msg):
        """Override method to get human-friendly logging for time."""

        logging.info(f'{format_timespan(self.t)}: {msg}')


@dataclass(eq=False)  # auto initialization from parameters below (won't consider two nodes with same state as equal)
class Node:
    """Class representing the configuration of a given node."""

    # using dataclass is (for our purposes) equivalent to having something like
    # def __init__(self, description, n, k, ...):
    #     self.n = n
    #     self.k = k
    #     ...
    #     self.__post_init__()  # if the method exists

    name: str  # the node's name

    n: int  # number of blocks in which the data is encoded
    k: int  # number of blocks sufficient to recover the whole node's data

    copies: int

    data_size: int  # amount of data to back up (in bytes)
    storage_size: int  # storage space devoted to storing remote data (in bytes)

    upload_speed: float  # node's upload speed, in bytes per second
    download_speed: float  # download speed

    average_uptime: float  # average time spent online
    average_downtime: float  # average time spent offline

    average_lifetime: float  # average time before a crash and data loss
    average_recover_time: float  # average time after a data loss

    arrival_time: float  # time at which the node will come online

    max_uploads: int  # maximum concurrent uploads
    max_downloads: int  # maximum concurrent downloads

    def __post_init__(self):
        """Compute other data dependent on config values and set up initial state."""

        assert self.copies >= 1, "Copies must be at least one"

        # whether this node is online. All nodes start offline.
        self.online: bool = False

        # whether this node is currently under repairs. All nodes are ok at start.
        self.failed: bool = False

        # size of each block
        self.block_size: int = self.data_size // self.k if self.k > 0 else 0

        # amount of free space for others' data -- note we always leave enough space for our n blocks
        self.free_space: int = self.storage_size - self.block_size * self.n

        assert self.free_space >= 0, "Node without enough space to hold its own data"

        # local_blocks[block_id] is true if we locally have the local block
        # [x] * n is a list with n references to the object x
        self.local_blocks: list[bool] = [True] * self.n

        # backed_up_blocks[block_id] is the peer we're storing that block on, or None if it's not backed up yet;
        # we start with no blocks backed up
        self.backed_up_blocks: list[set[Node]] = [set() for _ in range(self.n)]

        # (owner -> block_id) mapping for remote blocks stored
        self.remote_blocks_held: dict[Node, set[int]] = {}

        # current uploads and downloads, stored as a reference to the relative TransferComplete event
        self.current_uploads: set[Transfer] = set()
        self.current_downloads: set[Transfer] = set()

        self.used_upload_speed: float = 0.0
        self.used_download_speed: float = 0.0

        self.data_lost: bool = False
        self.first_backup_time: float | None = None
        self.session_id: int = 0

    def remaining_upload_speed(self) -> float:
        return max(0.0, self.upload_speed - self.used_upload_speed)

    def remaining_download_speed(self) -> float:
        return max(0.0, self.download_speed - self.used_download_speed)

    def can_upload(self) -> bool:
        if not self.online:
            return False
        if self.max_uploads > 0:
            return len(self.current_uploads) < self.max_uploads
        return self.remaining_upload_speed() > 1e-6

    def can_download(self) -> bool:
        if not self.online:
            return False
        if self.max_downloads > 0:
            return len(self.current_downloads) < self.max_downloads
        return self.remaining_download_speed() > 1e-6

    def ongoing_backup_peers(self, block_id: int) -> set['Node']:
        return {
            t.downloader for t in self.current_uploads
            if not t.is_restore
            and t.block_id == block_id
        }

    def ongoing_restore_blocks(self) -> set[int]:
        return {
            t.block_id for t in self.current_downloads
            if t.is_restore
        }

    def find_block_to_back_up(self):
        """Returns the block id of a block that needs backing up, or None if there are none."""

        # find a block that we have locally but not remotely
        ongoing_backup = [
            len(self.ongoing_backup_peers(block_id))
            for block_id in range(self.n)
        ]

        candidates = [
            (len(peers) + ongoing_backup[block_id], block_id)
            for block_id, (held_locally, peers) in enumerate(zip(self.local_blocks, self.backed_up_blocks))
            if held_locally
            and len(peers) + ongoing_backup[block_id] < self.copies
        ]

        return min(candidates)[1] if candidates else None

    def peer_score(self, peer: 'Node') -> float:
        availability = peer.average_uptime / (peer.average_uptime + peer.average_downtime)
        durability = math.exp(-self.average_recover_time / peer.average_lifetime)
        restore_speed = min(peer.upload_speed / (len(peer.current_uploads) + 1), self.download_speed)

        return availability * durability * restore_speed

    def schedule_next_upload(self, sim: Backup):
        """Schedule the next upload, if any."""

        assert self.online

        while self.can_upload():
            scheduled = False

            # first find if we have a backup that a remote node needs
            for peer, block_ids in shuffled(self.remote_blocks_held.items()):
                if peer.can_download():
                    ongoing = peer.ongoing_restore_blocks()
                    missing_blocks = [
                        b_id for b_id in block_ids
                        if not peer.local_blocks[b_id]
                        and b_id not in ongoing
                    ]
                    if missing_blocks:
                        sim.start_transfer(self, peer, random.choice(missing_blocks), True)
                        scheduled = True
                        break  # we have found our upload, we stop
            
            if scheduled:
                continue
            
            # try to back up a block on a locally held remote node
            block_id = self.find_block_to_back_up()
            if block_id is None:
                break
            # sim.log_info(f"{self} is looking for somebody to back up block {block_id}")

            excluded_peers = self.backed_up_blocks[block_id] | self.ongoing_backup_peers(block_id)

            eligible_peers = [
                peer for peer in shuffled(sim.nodes)
                if peer is not self
                and peer.can_download()
                and peer not in excluded_peers
                and peer.free_space >= self.block_size + sum(
                    t.block_size for t in peer.current_downloads
                )
            ]
            # prefer the peer that holds fewer blocks of self
            eligible_peers.sort(
                key=lambda p: (
                    (
                        len(p.remote_blocks_held.get(self, ()))
                        + sum(1 for t in self.current_uploads if not t.is_restore and t.downloader is p)
                        + 1
                    )
                    / (max(self.peer_score(p), 1e-12) if sim.peer_policy == "smart" else 1.0)
                )
            )

            if not eligible_peers:
                break
            sim.start_transfer(self, eligible_peers[0], block_id, False)

    def schedule_next_download(self, sim: Backup):
        """Schedule the next download, if any."""

        assert self.online

        # sim.log_info(f"schedule_next_download on {self}")

        while self.can_download():
            scheduled = False

            ongoing = self.ongoing_restore_blocks()
            # first find if we have a missing block to restore
            for block_id, (held_locally, peers) in shuffled(enumerate(zip(self.local_blocks, self.backed_up_blocks))):
                if not held_locally and peers and block_id not in ongoing:
                    available_peers = [
                        p for p in peers
                        if p.can_upload()
                    ]
                    if available_peers:
                        chosen_peer = (
                            max(shuffled(available_peers), key= self.peer_score)
                            if sim.peer_policy == "smart"
                            else random.choice(available_peers)
                        )
                        sim.start_transfer(chosen_peer, self, block_id, True)
                        scheduled = True
                        break  # we are done in this case

            if scheduled:
                continue

            # try to back up a block for a remote node
            eligible_uploaders = [
                peer for peer in shuffled(sim.nodes)
                if peer is not self
                and peer.can_upload()
                and self.free_space >= peer.block_size + sum(
                    t.block_size for t in self.current_downloads
                )
            ]

            eligible_uploaders.sort(
                key=lambda p: (
                    (
                        len(self.remote_blocks_held.get(p, ()))
                        + sum(1 for t in self.current_downloads if not t.is_restore and t.uploader is p)
                        + 1
                    )
                    / (max(p.peer_score(self), 1e-12) if sim.peer_policy == "smart" else 1.0)
                )
            )

            for peer in eligible_uploaders:
                pending_peers = [
                    peer.ongoing_backup_peers(b_id) for b_id in range(peer.n)
                ]
                candidate_blocks = [
                    (len(holders) + len(pending_peers[b_id]), b_id)
                    for b_id, (held_locally, holders) in enumerate(zip(peer.local_blocks, peer.backed_up_blocks))
                    if held_locally
                    and len(holders) + len(pending_peers[b_id]) < peer.copies
                    and self not in holders | pending_peers[b_id]
                ]

                if candidate_blocks:
                    sim.start_transfer(peer, self, min(candidate_blocks)[1], False)
                    scheduled = True
                    break
            
            if not scheduled:
                break

    def __hash__(self):
        """Function that allows us to have `Node`s as dictionary keys or set items.

        With this implementation, each node is only equal to itself.
        """
        return id(self)

    def __str__(self):
        """Function that will be called when converting this to a string (e.g., when logging or printing)."""

        return self.name


@dataclass
class NodeEvent(Event):
    """An event regarding a node. Carries the identifier, i.e., the node's index in `Backup.nodes_config`"""

    node: Node

    def process(self, sim: Simulation):
        """Must be implemented by subclasses."""
        raise NotImplementedError


@dataclass
class Online(NodeEvent):
    """A node goes online."""
    
    session_id: int = 0

    def process(self, sim: Simulation):
        assert isinstance(sim, Backup)
        node = self.node
        if node.online or node.failed or self.session_id != node.session_id:
            return
        node.online = True
        # schedule next upload and download
        node.schedule_next_upload(sim)
        node.schedule_next_download(sim)
        # schedule the next offline event
        sim.schedule(exp_rv(node.average_uptime), Offline(node, node.session_id))


class Recover(Online):
    """A node goes online after recovering from a failure."""

    def process(self, sim: Simulation):
        assert isinstance(sim, Backup)
        node = self.node
        sim.log_info(f"{node} recovers")
        node.failed = False
        self.session_id = node.session_id
        super().process(sim)
        sim.schedule(exp_rv(node.average_lifetime), Fail(node))


class Disconnection(NodeEvent):
    """Base class for both Offline and Fail, events that make a node disconnect."""

    def process(self, sim: Simulation):
        """Must be implemented by subclasses."""
        raise NotImplementedError

    def disconnect(self, sim: Backup):
        node = self.node
        node.online = False
        # cancel current upload and download
        # retrieve the nodes we're uploading and downloading to and set their current downloads and uploads to None
        
        for transfer in list(node.current_uploads):
            sim.remove_transfer(transfer, True)
        
        for transfer in list(node.current_downloads):
            sim.remove_transfer(transfer, True)


@dataclass
class Offline(Disconnection):
    """A node goes offline."""
    
    session_id: int = 0

    def process(self, sim: Simulation):
        assert isinstance(sim, Backup)
        node = self.node
        if node.failed or not node.online or self.session_id != node.session_id:
            return
        assert node.online
        self.disconnect(sim)
        # schedule the next online event
        sim.schedule(exp_rv(self.node.average_downtime), Online(node, node.session_id))


class Fail(Disconnection):
    """A node fails and loses all local data."""
    
    def process(self, sim: Simulation):
        assert isinstance(sim, Backup)
        sim.log_info(f"{self.node} fails")
        self.disconnect(sim)
        node = self.node
        node.session_id += 1
        node.failed = True
        node.local_blocks = [False] * node.n  # lose all local data
        sim.check_perm_data_loss(node)
        # lose all remote data
        for owner, block_ids in node.remote_blocks_held.items():
            for block_id in block_ids:
                owner.backed_up_blocks[block_id].discard(node)
            
            sim.check_perm_data_loss(owner)
            
            if owner.can_upload():
                owner.schedule_next_upload(sim)  # this node may want to back up the missing block
        
        node.remote_blocks_held.clear()
        node.free_space = node.storage_size - node.block_size * node.n
        # schedule the next online and recover events
        recover_time = exp_rv(node.average_recover_time)
        sim.schedule(recover_time, Recover(node))


@dataclass(eq=False)
class Transfer:
    
    uploader: Node
    downloader: Node
    block_id: int
    block_size: int
    is_restore: bool
    last_update_time: float
    bytes_transferred: float = 0.0
    speed: float = 0.0
    version: int = 0
    is_active: bool = True
    snapshot_bytes: float = 0.0

    def __post_init__(self):
        assert self.uploader is not self.downloader

    def current_bytes(self, now: float) -> float:
        if not self.is_active:
            return self.bytes_transferred
        return min(
            self.block_size,
            self.bytes_transferred + self.speed * (now - self.last_update_time)
        )

    def remaining_bytes(self, now: float) -> float:
        return max(
            0.0,
            self.block_size - self.current_bytes(now)
        )



@dataclass(eq=False)
class TransferComplete(Event):
    """An upload is completed."""

    transfer: Transfer
    version: int

    def process(self, sim: Simulation):
        assert isinstance(sim, Backup)

        if not self.transfer.is_active or self.transfer.version != self.version:
            return  # this transfer was reallocated or canceled
        
        uploader, downloader = self.transfer.uploader, self.transfer.downloader
        sim.log_info(f"{self.__class__.__name__} from {uploader} to {downloader}")

        assert uploader.online and downloader.online

        self.update_block_state(sim)
        sim.remove_transfer(self.transfer, False)
        uploader.schedule_next_upload(sim)
        downloader.schedule_next_download(sim)

        for node in [uploader, downloader]:
            distinct_backed_up = sum(1 for peers in node.backed_up_blocks if peers)
            total_replicas = sum(len(peers) for peers in node.backed_up_blocks)
            remote_held = sum(len(b_ids) for b_ids in node.remote_blocks_held.values())

            sim.log_info(
                f"{node}: {sum(node.local_blocks)}/{node.n} local blocks, "
                f"{distinct_backed_up}/{node.n} distinct backed up ({total_replicas}/{node.n * node.copies} copies), "
                f"{remote_held} remote blocks held"
            )

    def update_block_state(self, sim: Backup):
        """Needs to be specified by the subclasses, `BlockBackupComplete` and `BlockDownloadComplete`."""
        raise NotImplementedError


class BlockBackupComplete(TransferComplete):

    def update_block_state(self, sim: Backup):
        t = self.transfer
        owner, peer = t.uploader, t.downloader
        peer.free_space -= owner.block_size
        assert peer.free_space >= 0
        owner.backed_up_blocks[t.block_id].add(peer)
        peer.remote_blocks_held.setdefault(owner, set()).add(t.block_id)
        sim.backup_bytes += t.block_size

        if owner.first_backup_time is None and all(len(p) >= owner.copies for p in owner.backed_up_blocks):
            owner.first_backup_time = sim.t
            if sim.startup_time is None and all(n.first_backup_time is not None for n in sim.data_nodes):
                sim.startup_time = sim.t
                sim.log_info(f"Network startup time: {format_timespan(sim.t)}")


class BlockRestoreComplete(TransferComplete):
    def update_block_state(self, sim: Backup):
        t = self.transfer
        owner = t.downloader
        owner.local_blocks[t.block_id] = True
        sim.restore_bytes += t.block_size
        if sum(owner.local_blocks) == owner.k:  # we have exactly k local blocks, we have all of them then
            owner.local_blocks = [True] * owner.n


@dataclass(frozen=True)
class TrafficSnapshot:
    t: float
    backup_bytes: float
    restore_bytes: float
    wasted_bytes: float


class MonitorBackup(Event):
    def __init__(self, interval: float, csv_writer):
        if interval == 0:
            raise ValueError("MonitorBackup interval must be grater than 0")
        self.interval: float = interval
        self.csv_writer = csv_writer
        self.last_snapshot: TrafficSnapshot | None = None

    def _take_snapshot(self, sim: Backup) -> TrafficSnapshot:
        for transfer in sim.active_transfers:
            current = transfer.current_bytes(sim.t)
            delta = max(0.0, current - transfer.snapshot_bytes)
            transfer.snapshot_bytes = current
            if transfer.is_restore:
                sim.monitored_restore_bytes += delta
            else:
                sim.monitored_backup_bytes += delta

        return TrafficSnapshot(
            sim.t,
            sim.monitored_backup_bytes,
            sim.monitored_restore_bytes,
            sim.monitored_wasted_bytes,
        )

    def _write_metrics(self, sim: Backup, prev: TrafficSnapshot, cur: TrafficSnapshot):
        dt = cur.t - prev.t
        
        if sim.total_upload_speed > 0:
            cap = sim.total_upload_speed * dt
            net_backup_pct = 100.0 * (cur.backup_bytes - prev.backup_bytes) / cap
            net_restore_pct = 100.0 * (cur.restore_bytes - prev.restore_bytes) / cap
            net_wasted_pct = 100.0 * (cur.wasted_bytes - prev.wasted_bytes) / cap
        else:
            net_backup_pct = net_restore_pct = net_wasted_pct = 0.0
        
        net_idle_pct = max(0.0, 100.0 - net_backup_pct - net_restore_pct - net_wasted_pct)

        if sim.total_data_bytes > 0:
            distinct_blocks_backup_bytes = sum(
                n.block_size * sum(1 for peers in n.backed_up_blocks if peers)
                for n in sim.data_nodes
                if not n.data_lost
            )

            current_backup_bytes = sum(
                n.block_size * sum(len(peers) for peers in n.backed_up_blocks)
                for n in sim.data_nodes
                if not n.data_lost
            )

            backup_pct = 100.0 * distinct_blocks_backup_bytes / sim.total_data_bytes
            backup_copies_pct = 100.0 * current_backup_bytes / sim.total_backup_bytes
        else:
            backup_copies_pct = backup_pct = 100.0
        
        self.csv_writer.writerow([
            f"{cur.t:.2f}",
            f"{net_backup_pct:.4f}",
            f"{net_restore_pct:.4f}",
            f"{net_wasted_pct:.4f}",
            f"{net_idle_pct:.4f}",
            f"{backup_pct:.4f}",
            f"{backup_copies_pct:.4f}",
            sim.permanently_lost_nodes,
            sim.permanently_lost_bytes
        ])

    def process(self, sim: Simulation):
        assert isinstance(sim, Backup)
        current = self._take_snapshot(sim)

        if self.last_snapshot is not None:
            self._write_metrics(sim, self.last_snapshot, current)

        self.last_snapshot = current
        sim.schedule(self.interval, self)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("config", help="configuration file")
    parser.add_argument("--max-t", default="100 years")
    parser.add_argument("--seed", help="random seed")
    parser.add_argument("--verbose", action='store_true')
    parser.add_argument('--csv', help="CSV file in which to store periodic metrics")
    parser.add_argument("--monitor-interval", default="1 week", help="interval between metric samples")
    parser.add_argument("--warmup", default="0 seconds", help="warm-up time before starting to sample metrics")
    parser.add_argument("--max-uploads", default=1, type=int, help="maximum concurrent uploads per node")
    parser.add_argument("--max-downloads", default=1, type=int, help="maximum concurrent downloads per node")
    parser.add_argument("--peer-policy", choices=["random", "smart"], default="random", help="peer selection strategy")
    args = parser.parse_args()

    if args.seed:
        random.seed(args.seed)  # set a seed to make experiments repeatable
    if args.verbose:
        logging.basicConfig(format='{levelname}:{message}', level=logging.INFO, style='{')  # output info on stdout

    # functions to parse every parameter of peer configuration
    parsing_functions = [
        ('n', int), ('k', int), ('copies', int),
        ('data_size', parse_size), ('storage_size', parse_size),
        ('upload_speed', parse_size), ('download_speed', parse_size),
        ('average_uptime', parse_timespan), ('average_downtime', parse_timespan),
        ('average_lifetime', parse_timespan), ('average_recover_time', parse_timespan),
        ('arrival_time', parse_timespan)
    ]

    config = configparser.ConfigParser(defaults={'copies': '1'})
    config.read(args.config)
    nodes = []  # we build the list of nodes to pass to the Backup class
    for node_class in config.sections():
        class_config = config[node_class]
        # list comprehension: https://docs.python.org/3/tutorial/datastructures.html#list-comprehensions
        cfg = [parse(class_config[name]) for name, parse in parsing_functions]
        # the `callable(p1, p2, *args)` idiom is equivalent to `callable(p1, p2, args[0], args[1], ...)
        nodes.extend(Node(f"{node_class}-{i}", *cfg, args.max_uploads, args.max_downloads) for i in range(class_config.getint('number', fallback=0)))

    max_t = parse_timespan(args.max_t)
    monitor_interval = parse_timespan(args.monitor_interval)
    warmup = parse_timespan(args.warmup)

    sim = Backup(nodes, args.peer_policy)
    csv_file = None
    if args.csv:
        csv_file = open(args.csv, 'w', newline='')
        writer = csv.writer(csv_file)
        writer.writerow(CSV_COLUMNS)
        sim.schedule(warmup, MonitorBackup(monitor_interval, writer))

    try:
        sim.run(max_t)
    finally:
        if csv_file is not None:
            csv_file.close()
    
    sim.log_info("Simulation over")

    # Final summary report
    total_cap = sim.total_upload_speed * sim.t
    avg_net_backup = 100.0 * sim.backup_bytes / total_cap if total_cap > 0 else 0.0
    avg_net_restore = 100.0 * sim.restore_bytes / total_cap if total_cap > 0 else 0.0
    avg_net_wasted = 100.0 * sim.wasted_bytes / total_cap if total_cap > 0 else 0.0
    avg_net_idle = max(0.0, 100.0 - avg_net_backup - avg_net_restore - avg_net_wasted)

    completed_nodes = [n for n in sim.data_nodes if n.first_backup_time is not None]
    startup_times = [
        n.first_backup_time - n.arrival_time
        for n in sim.data_nodes
        if n.first_backup_time is not None
    ]
    avg_node_startup = sum(startup_times) / len(startup_times) if startup_times else None
    
    print(f"Simulated time: {format_timespan(sim.t)}")
    print(
        f"Network startup time (first full backup): "
        f"{format_timespan(sim.startup_time) if sim.startup_time is not None else 'Not reached'}"
    )
    print(
        f"Average per-node initial backup time ({len(completed_nodes)}/{len(sim.data_nodes)} nodes): "
        f"{format_timespan(avg_node_startup) if avg_node_startup is not None else 'N/A'}"
    )
    print(
        f"Permanently lost nodes: {sim.permanently_lost_nodes}/{len(sim.data_nodes)} "
        f"({format_size(sim.permanently_lost_bytes, binary=True)})"
    )
    print(
        f"Network bandwidth efficiency -> "
        f"Backup: {avg_net_backup:.4f}%, Restore: {avg_net_restore:.4f}%, "
        f"Wasted: {avg_net_wasted:.4f}%, Idle: {avg_net_idle:.4f}%"
    )


if __name__ == '__main__':
    main()
