import logging

# TODO: implement the event queue!
# suggestion: have a look at the heapq library (https://docs.python.org/dev/library/heapq.html)
# and in particular heappush and heappop

# About event_id: what you store in the queue are tuples (time, event_id, event). Tuples are
# compared element by element, so if two events have the same time, Python moves on to compare
# the event_ids; and if there were no event_id, it would try to compare the Event objects
# themselves, which is not what we want (events have no natural order).
# The event_id is just a counter that goes up by one each time an event is scheduled. It is
# different for every event, so ties are always broken by it, and events scheduled for the same
# time are processed in the order in which they were scheduled (which makes runs reproducible).
# So: keep a counter in the Simulation (see __init__), put its current value in the tuple you
# push in schedule(), and increment it right after. In run(), the event_id is not needed anymore
# once the event has been extracted from the queue.

class Simulation:
    """Subclass this to represent the simulation state.

    Here, self.t is the simulated time and self.events is the event queue.
    """

    def __init__(self):
        """Extend this method with the needed initialization.

        You can call super().__init__() there to call the code here.
        """

        self.t = 0  # simulated time
        # TODO: set up self.events as an empty queue
        # TODO: set up the counter used to generate event_ids, e.g. self.event_id = 0

    def schedule(self, delay, event):
        """Add an event to the event queue after the required delay."""

        # TODO: add the tuple (self.t + delay, event_id, event) to the queue, using the current
        # value of the counter as event_id; then increment the counter,
        # so that the next event gets a different event_id.

    def run(self, max_t=float('inf')):
        """Run the simulation. If max_t is specified, stop it at that time."""

        while ...:  # TODO: as long as the event queue is not empty:
            t, event_id, event = ... # TODO: get the first event from the queue (the tuple with the smallest t, and among those the smallest event_id)
            if t > max_t:
                break
            self.t = t
            event.process(self)

    def log_info(self, msg):
        logging.info(f'{self.t:.2f}: {msg}')


class Event:
    """
    Subclass this to represent your events.

    You may need to define __init__ to set up all the necessary information.
    """

    def process(self, sim: Simulation):
        raise NotImplementedError

    def __lt__(self, other):
        """Last-resort tie-breaker if two queue entries compare equal on everything else.

        If you use event_id correctly, you never get here: you don't need to touch this method.
        """

        return id(self) < id(other)
