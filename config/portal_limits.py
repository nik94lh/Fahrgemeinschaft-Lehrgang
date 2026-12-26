"""Bounded, per-worker admission control before sessions and form parsing."""

from collections import OrderedDict
from dataclasses import dataclass
from threading import Lock
from time import monotonic


PORTAL_BODY_LIMIT = 16 * 1024
MAX_SOURCES = 1024


@dataclass(frozen=True)
class _Rate:
    burst: int
    per_second: int

    def available(self, state, now):
        if state is None:
            return self.burst
        remaining, checked = state
        return min(self.burst, remaining + (now - checked) * self.per_second)


class _Budget:
    def __init__(self, *, source, worker):
        self.source_rate = source
        self.worker_rate = worker
        self.sources = OrderedDict()
        self.worker = None
        self.lock = Lock()

    def accept(self, source):
        # A refused request consumes neither budget and creates no new entry.
        with self.lock:
            now = monotonic()
            total = self.worker_rate.available(self.worker, now)
            available = self.source_rate.available(self.sources.get(source), now)
            if total < 1 or available < 1:
                return False
            self.worker = total - 1, now
            self.sources[source] = available - 1, now
            self.sources.move_to_end(source)
            if len(self.sources) > MAX_SOURCES:
                self.sources.popitem(last=False)
            return True


class PortalLimits:
    def __init__(self):
        self.reads = _Budget(source=_Rate(60, 8), worker=_Rate(160, 40))
        self.posts = _Budget(source=_Rate(30, 1), worker=_Rate(64, 8))
        self.replies = _Budget(source=_Rate(20, 2), worker=_Rate(48, 8))

    def accept(self, request):
        # accounts.models imports config.middleware while Django starts.
        from accounts.login_throttle import client_address

        if request.method in {"GET", "HEAD"}:
            budget = self.reads
        elif request.method == "POST" and request.path_info == "/teilnahme/antwort/":
            budget = self.replies
        else:
            budget = self.posts
        # Only a process-local key is kept in memory, never the address itself.
        return budget.accept(hash(client_address(request, group_ipv6=True)))
