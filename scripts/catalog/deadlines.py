# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 FantasmaGlad
import contextlib
import http.client
import io
import socket
import threading
import time
import urllib.request

CURRENT = threading.local()


class Allowance:
    def __init__(self, seconds):
        self.deadline = time.monotonic() + seconds

    def left(self):
        return self.deadline - time.monotonic()


@contextlib.contextmanager
def allowed(seconds):
    outer, started = getattr(CURRENT, "allowance", None), time.monotonic()
    CURRENT.allowance = Allowance(seconds)
    try:
        yield CURRENT.allowance
    finally:
        CURRENT.allowance = outer
        if outer:
            outer.deadline += time.monotonic() - started


def spent():
    allowance = getattr(CURRENT, "allowance", None)
    return allowance is not None and allowance.left() <= 0


def next_wait(timeout):
    allowance = getattr(CURRENT, "allowance", None)
    if allowance is None:
        return timeout
    if spent():
        raise TimeoutError("the time given to this publisher is over")
    return min(timeout, max(allowance.left(), 0.001))


class BoundedStream(io.RawIOBase):
    def __init__(self, stream, sock, timeout):
        self.stream, self.sock, self.timeout = stream, sock, timeout

    def readable(self):
        return True

    def readinto(self, buffer):
        self.sock.settimeout(next_wait(self.timeout))
        return self.stream.readinto(buffer)

    def close(self):
        self.stream.close()
        super().close()


class BoundedResponse(http.client.HTTPResponse):
    def __init__(self, sock, *args, **options):
        super().__init__(sock, *args, **options)
        self.fp = io.BufferedReader(BoundedStream(self.fp.detach(), sock, sock.gettimeout()))


def first_answering(address, timeout, source_address=None):
    failure = OSError(f"{address[0]}: no address")
    for *_, resolved in socket.getaddrinfo(*address, 0, socket.SOCK_STREAM):
        wait = next_wait(timeout)
        try:
            sock = socket.create_connection(resolved[:2], wait, source_address)
        except OSError as error:
            failure = error
            continue
        try:
            sock.settimeout(next_wait(timeout))
        except TimeoutError:
            sock.close()
            raise
        return sock
    raise failure


def connection(host, **options):
    opened = http.client.HTTPSConnection(host, **options)
    opened._create_connection = first_answering
    opened.response_class = BoundedResponse
    return opened


class BoundedHttps(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(connection, req)
