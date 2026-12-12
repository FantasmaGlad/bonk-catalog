import os
import threading
import urllib.request
from email.utils import parsedate_to_datetime


TIMEOUT_SECONDS = 60


USER_AGENT = "bonk-catalog"


TEXT_LIMIT = 4 << 20


class SourceError(Exception):
    pass


def request(url, method="GET"):
    headers = {"User-Agent": USER_AGENT}
    # Without a token GitHub allows 60 API calls an hour per address, shared by every runner on it.
    token = os.environ.get("GH_TOKEN")
    if token and url.startswith("https://api.github.com/"):
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, method=method, headers=headers)
    return urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS)


def fetch_bytes(url, limit=TEXT_LIMIT):
    with request(url) as response:
        return response.read(limit)


def fetch_text(url):
    return fetch_bytes(url).decode("utf-8", "replace")


class Memo:
    """One request per address in a publication, even side by side; a failure is not kept, so a retry asks again."""

    def __init__(self, read):
        self.read = read
        self.lock = threading.Lock()
        self.locks = {}
        self.values = {}

    def __call__(self, url):
        with self.lock:
            address_lock = self.locks.setdefault(url, threading.Lock())
        with address_lock:
            if url not in self.values:
                self.values[url] = self.read(url)
            return self.values[url]


def reachable(url):
    with request(url) as response:
        if not response.geturl().startswith("https://"):
            raise SourceError(f"{url}: redirected out of https")


def head(url):
    """Size and date of a file; the final address must still be https after redirects."""
    with request(url, "HEAD") as response:
        if not response.geturl().startswith("https://"):
            raise SourceError(f"{url}: redirected out of https")
        size = int(response.headers.get("Content-Length") or 0)
        modified = response.headers.get("Last-Modified")
    if size <= 0:
        raise SourceError(f"{url}: no size")
    if not modified:
        raise SourceError(f"{url}: no date")
    return size, parsedate_to_datetime(modified).date().isoformat()
