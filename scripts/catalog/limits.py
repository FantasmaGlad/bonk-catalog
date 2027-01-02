# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 FantasmaGlad
"""Load one publication puts on publishers' servers and on the runner."""

import contextlib
import threading
from collections import Counter
from urllib.parse import urlsplit

from catalog.deadlines import allowed
from catalog.hashes import DOWNLOAD_SECONDS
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


class HostTime:
    def __init__(self, seconds):
        self.seconds = seconds
        self.lock = threading.Lock()
        self.spent = {}

    @contextlib.contextmanager
    def __call__(self, host):
        with self.lock:
            given = self.seconds - self.spent.get(host, 0)
        with allowed(given) as allowance:
            try:
                yield
            finally:
                with self.lock:
                    self.spent[host] = self.spent.get(host, 0) + given - allowance.left()


class ComputeBudget:
    """Whole downloads allowed in one publication, in all and from one server; past them an image waits for the next."""

    def __init__(self, compute, limit, per_host=None, seconds=DOWNLOAD_SECONDS):
        self.compute = compute
        self.limit = limit
        self.per_host = per_host or limit
        self.time = HostTime(seconds)
        self.lock = threading.Lock()
        self.used = Counter()

    def __call__(self, url, *args, **options):
        host = urlsplit(url).hostname
        with self.lock:
            if self.used.total() >= self.limit or self.used[host] >= self.per_host:
                limit = self.limit if self.used.total() >= self.limit else self.per_host
                raise Deferred(f"{url}: hash budget of {limit} downloads reached, left to the next publication")
            self.used[host] += 1
        with self.time(host):
            return self.compute(url, *args, **options)
