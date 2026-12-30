"""Load one publication puts on publishers' servers and on the runner."""

import threading
from urllib.parse import urlsplit

from catalog.network import SourceError

ADDRESS_KEYS = ("base", "folders", "page", "latest", "direct", "official_page")
FWLINK_HOST = "go.microsoft.com"


class Deferred(SourceError):
    pass


def source_host(source):
    if "fwlink" in source:
        return FWLINK_HOST
    for key in ADDRESS_KEYS:
        if key in source:
            return urlsplit(source[key]).hostname or ""
    return ""


class HostSlots:
    """At most `per_host` sources of one server are resolved at once."""

    def __init__(self, per_host):
        self.per_host = per_host
        self.lock = threading.Lock()
        self.slots = {}

    def __call__(self, source):
        host = source_host(source)
        with self.lock:
            return self.slots.setdefault(host, threading.BoundedSemaphore(self.per_host))


class ComputeBudget:
    """Whole downloads allowed in one publication; past them an image waits for the next publication."""

    def __init__(self, compute, limit):
        self.compute = compute
        self.limit = limit
        self.lock = threading.Lock()
        self.used = 0

    def __call__(self, url, *args, **options):
        with self.lock:
            if self.used >= self.limit:
                raise Deferred(f"{url}: hash budget of {self.limit} downloads reached, left to the next publication")
            self.used += 1
        return self.compute(url, *args, **options)
