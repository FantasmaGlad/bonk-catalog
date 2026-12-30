import contextlib
import http.client
import os
import threading
import urllib.request
from email.utils import parsedate_to_datetime

from catalog.sites import same_site


TIMEOUT_SECONDS = 60


USER_AGENT = "bonk-catalog"


TEXT_LIMIT = 4 << 20


GITHUB_API = "https://api.github.com/"


class SourceError(Exception):
    pass


class HttpsRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.startswith("https://"):
            fp.close()
            raise SourceError(f"{req.full_url}: redirected out of https to {newurl}")
        follow = super().redirect_request(req, fp, code, msg, headers, newurl)
        token = req.unredirected_hdrs.get("Authorization")
        if token and newurl.startswith(GITHUB_API):
            follow.add_unredirected_header("Authorization", token)
        return follow


@contextlib.contextmanager
def request(url, method="GET"):
    if not url.startswith("https://"):
        raise SourceError(f"{url}: not https")
    req = urllib.request.Request(url, method=method, headers={"User-Agent": USER_AGENT})
    token = os.environ.get("GH_TOKEN")
    if token and url.startswith(GITHUB_API):
        req.add_unredirected_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.build_opener(HttpsRedirects).open(req, timeout=TIMEOUT_SECONDS) as response:
            yield response
    except http.client.InvalidURL as error:
        raise SourceError(f"{url}: invalid address ({error})") from error
    except http.client.HTTPException as error:
        raise ConnectionError(f"{url}: malformed HTTP response ({type(error).__name__})") from error


def require_complete(url, response):
    if response.length:
        raise ConnectionError(f"{url}: download cut, {response.length} announced bytes missing")


def require_same_site(url, response):
    if not same_site(url, response.geturl()):
        raise SourceError(f"{url}: answered by {response.geturl()}, another site, without a signature")


def fetch_bytes(url, limit=TEXT_LIMIT, unsigned=False):
    with request(url) as response:
        if unsigned:
            require_same_site(url, response)
        data = response.read() if limit is None else response.read(limit + 1)
        if limit is not None and len(data) > limit:
            raise SourceError(f"{url}: larger than {limit} bytes")
        require_complete(url, response)
    return data


def fetch_text(url):
    return fetch_bytes(url, unsigned=True).decode("utf-8", "replace")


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
    with request(url):
        pass


def is_web_page(response):
    return (response.headers.get("Content-Type") or "").lower().startswith("text/html")


def head(url):
    """Size and date of a file; the final address must still be https after redirects."""
    with request(url, "HEAD") as response:
        size = int(response.headers.get("Content-Length") or 0)
        modified = response.headers.get("Last-Modified")
        if is_web_page(response):
            raise SourceError(f"{url}: a web page instead of a file")
    if size <= 0:
        raise SourceError(f"{url}: no size")
    if not modified:
        raise SourceError(f"{url}: no date")
    return size, parsedate_to_datetime(modified).date().isoformat()
