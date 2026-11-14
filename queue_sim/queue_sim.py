#!/usr/bin/env python3

import argparse
import collections
import csv
import heapq
import itertools
import logging
import sys
from random import expovariate, sample, seed

from queue_sim.discrete_event_sim import Event, Simulation
from queue_sim.workloads import normalize_trace, parse_mustang, weibull_generator

# One possible modification is to use a different distribution for job sizes or and/or interarrival times.
# Weibull distributions (https://en.wikipedia.org/wiki/Weibull_distribution) are a generalization of the
# exponential distribution, and can be used to see what happens when values are more uniform (shape > 1,
# approaching a "bell curve") or less (shape < 1, "heavy tailed" case when most of the work is concentrated
# on few jobs).

# To use Weibull variates, for a given set of parameter do something like
# from workloads import weibull_generator
# gen = weibull_generator(shape, mean)
#
# and then call gen() every time you need a random variable


# columns saved in the CSV file
CSV_COLUMNS = ['lambd', 'mu', 'max_t', 'n', 'd', 'w']  # TODO: add 'lb', 'sched' and 'workload' for graphs


class Queues(Simulation):
    """Simulation of a system with n servers and n queues.

    The system has n servers with one queue each. Jobs arrive at rate lambd and are served at rate mu.
    When a job arrives, according to the supermarket model, it chooses d queues at random and joins
    the shortest one.
    """

    def __init__(self, lambd, mu, n, d, lb, sched, workload, arrival_shape, size_shape):
        super().__init__()
        self.running = [None] * n  # if not None, the id of the running job (per queue)
        # NOTE: we don't keep the running jobs in self.queues
        self.arrivals = {}  # dictionary mapping job id to arrival time
        self.completions = {}  # dictionary mapping job id to completion time
        self.lambd = lambd
        self.n = n
        self.d = d
        self.mu = mu
        self.arrival_rate = lambd * n  # frequency of new jobs is proportional to the number of queues
        
        self.qlen_counts = collections.defaultdict(int)
        self.qlen_samples_count = 0

        self.lb = lb
        self.sched = sched
        self.rr_index = 0

        self.job_sizes = {}
        self.remaining_times = {}
        self.run_versions = collections.defaultdict(int)
        self.start_times = {}

        # Use a min-heap for priority-based scheduling, or a deque for FIFO
        queue_factory = list if self.sched in {"sjf", "srpt"} else collections.deque

        if self.lb == "scq":
            self.central_queue = queue_factory()
        else:
            self.queues = [queue_factory() for _ in range(n)]

        # Initialize arrival and job size generators based on the chosen workload
        if workload == "weibull":
            self.arrival_gen = weibull_generator(arrival_shape, 1.0 / self.arrival_rate)
            self.size_gen = weibull_generator(size_shape, 1.0 / self.mu)
        elif workload == "mustang":
            trace = parse_mustang()
            normalized_trace = normalize_trace(trace, self.arrival_rate, self.mu)

            delays, sizes = zip(*normalized_trace)
            
            delay_iter = itertools.cycle(delays)
            size_iter = itertools.cycle(sizes)
            
            self.arrival_gen = lambda: next(delay_iter)
            self.size_gen = lambda: next(size_iter)
        else:
            self.arrival_gen = lambda: expovariate(self.arrival_rate)
            self.size_gen = lambda: expovariate(self.mu)

        self.schedule(self.arrival_gen(), Arrival(0))  # schedule the first arrival

    def select_server(self):
        """Select a target server according to the load balacing policy.
        
        Returns the server index, or None if using a central queue and all servers are busy."""
        
        if self.lb == "scq":
            return next((i for i, job in enumerate(self.running) if job is None), None)
        
        if self.lb == "rr":
            server = self.rr_index
            self.rr_index = (self.rr_index + 1) % self.n
            return server
        
        # Default: "sm"
        sampled_queues = sample(range(self.n), self.d)
        return min(sampled_queues, key=self.queue_len)
        
    def start_job(self, job_id, server_index):
        """Assing a job to an idle server and schedule its completion."""
        self.running[server_index] = job_id
        self.start_times[job_id] = self.t
        self.run_versions[job_id] += 1  # TODO: check if it's necessary
        self.schedule_completion(job_id, server_index)

    def enqueue_job(self, queue, job_id, priority):
        """Insert a job into a waiting queue according to the scheduling policy."""
        if self.sched in {"sjf", "srpt"}:
            heapq.heappush(queue, (priority, job_id))
        else:
            queue.append(job_id)

    def dequeue_job(self, queue):
        """Extract the next job to run from a waiting queue."""
        if self.sched in {"sjf", "srpt"}:
            return heapq.heappop(queue)[1]
        return queue.popleft()

    def schedule_arrival(self, job_id):
        """Schedule the arrival of a new job."""

        # schedule the arrival following an exponential distribution, to compensate the number of queues the arrival
        # time should depend also on "n"

        # memoryless behavior results in exponentially distributed times between arrivals (we use `expovariate`)
        # the rate of arrivals is proportional to the number of queues

        self.schedule(self.arrival_gen(), Arrival(job_id))

    def schedule_completion(self, job_id, queue_index):
        """Schedule the completion of a job."""
        
        # schedule the time of the completion event
        # check `schedule_arrival` for inspiration
        
        self.schedule(self.remaining_times[job_id], Completion(job_id, queue_index, self.run_versions[job_id]))

    def queue_len(self, i):
        """Returns the length of the i-th queue.
        
        Notice that the currently running job is counted even if it is not in self.queues[i]."""

        if self.lb == "scq":
            return self.running[i] is not None

        return (self.running[i] is not None) + len(self.queues[i])


class Arrival(Event):
    """Event representing the arrival of a new job."""

    def __init__(self, job_id):
        self.id = job_id

    def process(self, sim: Queues):
        sim.arrivals[self.id] = sim.t  # set the arrival time of the job

        # Generate job size
        job_size = sim.size_gen()
        sim.job_sizes[self.id] = job_size
        sim.remaining_times[self.id] = job_size

        chosen_server = sim.select_server()
        target_queue = sim.central_queue if sim.lb == "scq" else sim.queues[chosen_server]

        # Chosen server is idle -> start immediately
        if chosen_server is not None and sim.running[chosen_server] is None:
            sim.start_job(self.id, chosen_server)
            
        # Chosen server is busy -> check for SRPT preemption
        elif sim.sched == "srpt" and chosen_server is not None:
            running_job = sim.running[chosen_server]
            elapsed = sim.t - sim.start_times[running_job]
            true_remaining = sim.remaining_times[running_job] - elapsed

            if job_size < true_remaining:
                # Preempt the currently running job and push it back to the queue
                sim.remaining_times[running_job] = true_remaining
                sim.run_versions[running_job] += 1
                sim.enqueue_job(target_queue, running_job, true_remaining)
                sim.start_job(self.id, chosen_server)

        # Enqueue the arriving job if it was not started immediately
        if chosen_server is None or sim.running[chosen_server] != self.id:
            sim.enqueue_job(target_queue, self.id, job_size)

        sim.schedule_arrival(self.id + 1)


class Completion(Event):
    """Job completion."""

    def __init__(self, job_id, queue_index, run_version=0):
        self.job_id = job_id  # currently unused, might be useful when extending
        self.queue_index = queue_index
        self.run_version = run_version

    def process(self, sim: Queues):
        # Ignore stale completion events caused by SRPT preemtpion
        if sim.sched == "srpt" and sim.run_versions[self.job_id] != self.run_version:
            return

        queue_index = self.queue_index
        assert sim.running[queue_index] == self.job_id  # the job must be the one running
        sim.completions[self.job_id] = sim.t

        queue = sim.central_queue if sim.lb == "scq" else sim.queues[queue_index]
        
        if queue:  # queue is not empty
            next_job_id = sim.dequeue_job(queue)
            sim.start_job(next_job_id, queue_index)
        else:
            sim.running[queue_index] = None  # no job is running on the queue


class MonitorQueues(Event):
    """Queues sampling."""
    
    def __init__(self, interval, max_len=14):
        self.interval = interval
        self.max_len = max_len

    def process(self, sim: Queues):
        lengths = [sim.queue_len(i) for i in range(sim.n)]
        
        for i in range(1, self.max_len + 1):
            sim.qlen_counts[i] += sum(1 for l in lengths if l >= i)
        sim.qlen_samples_count += 1
        
        sim.schedule(self.interval, self)


def main():
    parser = argparse.ArgumentParser(formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    parser.add_argument('--lambd', type=float, default=0.7, help="arrival rate")
    parser.add_argument('--mu', type=float, default=1, help="service rate")
    parser.add_argument('--max-t', type=float, default=1_000_000, help="maximum time to run the simulation")
    parser.add_argument('--n', type=int, default=1, help="number of servers")
    parser.add_argument('--d', type=int, default=1, help="number of queues to sample")
    parser.add_argument('--csv', help="CSV file in which to store results")
    parser.add_argument("--seed", help="random seed")
    parser.add_argument("--verbose", action='store_true')
    parser.add_argument("--csv-qlen", help="CSV file in which to store queue lengths")
    parser.add_argument("--warmup", type=float, default=10_000, help="warm-up time before start sampling queues lengths")
    parser.add_argument("--monitor-interval", type=int, default=1, help="interval between queue length samples")
    parser.add_argument("--lb", choices=["sm", "scq", "rr"], default="sm", help="load balancing policy: Supermarket, Single Central Queue, Round Robin")
    parser.add_argument("--sched", choices=["fifo", "sjf", "srpt"], default="fifo", help="scheduling policy: First In First Out, Shortest Job First, Shortest Remaining Processing Time")
    parser.add_argument("--workload", choices=["exp", "weibull", "mustang"], default="exp", help="workload type")
    parser.add_argument("--arrival-shape", type=float, default=None, help="shape of the Weibull distribution for arrival rate")
    parser.add_argument("--size-shape", type=float, default=None, help="shape of the Weibull distribution for job sizes")
    args = parser.parse_args()

    params = [getattr(args, column) for column in CSV_COLUMNS[:-1]]
    # corresponds to params = [args.lambd, args.mu, args.max_t, args.n, args.d]

    if any(x <= 0 for x in params):
        logging.error("lambd, mu, max-t, n and d must all be positive")
        sys.exit(1)

    if args.workload != "weibull" and (args.arrival_shape is not None or args.size_shape is not None):
        logging.warning("arrival-shape and size-shape have meaning only with workload=weibull")

    if args.arrival_shape is None:
        args.arrival_shape = 1.0
    if args.size_shape is None:
        args.size_shape = 0.5

    if args.seed:
        seed(args.seed)  # set a seed to make experiments repeatable
    if args.verbose:
        # output info on stderr
        logging.basicConfig(format='{levelname}:{message}', level=logging.INFO, style='{')

    if args.lambd >= args.mu:
        logging.warning("The system is unstable: lambda >= mu")

    sim = Queues(args.lambd, args.mu, args.n, args.d, args.lb, args.sched, args.workload, args.arrival_shape, args.size_shape)
    
    if args.csv_qlen:
        sim.schedule(args.warmup, MonitorQueues(args.monitor_interval))
    
    sim.run(args.max_t)

    completions = sim.completions
    W = ((sum(completions.values()) - sum(sim.arrivals[job_id] for job_id in completions))
         / len(completions))
    print(f"Average time spent in the system: {W}")
    if args.mu == 1 and args.lambd != 1:
        print(f"Theoretical expectation for random server choice (d=1): {1 / (1 - args.lambd)}")

    if args.csv is not None:
        with open(args.csv, 'a', newline='') as f:
            writer = csv.writer(f)
            writer.writerow(params + [W])
            
    if args.csv_qlen:
        with open(args.csv_qlen, 'a', newline='') as f:
            writer = csv.writer(f)
            for i in range(1, 15):
                fraction = sim.qlen_counts[i] / (sim.qlen_samples_count * sim.n)
                # [lambd, d, size, fraction]
                writer.writerow([params[0], params[-1], i, fraction])


if __name__ == '__main__':
    main()
