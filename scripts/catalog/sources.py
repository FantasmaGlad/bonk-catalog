import re
from datetime import date
from email.utils import parsedate_to_datetime
from urllib.parse import quote, urlsplit

from catalog.hashes import (
    find_in_listing, first_hash, hash_url, newest_folder, parse_sums, pick_file, published_sha256, version_key,
)
from catalog.network import SourceError, fetch_bytes, fetch_text, head, reachable, request
from catalog.signatures import SignedDownload, signed_text, signer_of, verify_signed


IMAGE_KEPT = (
    "id", "family", "name", "channel", "arch", "homepage", "edition", "note", "usb_boot", "vault", "hybrid",
    "desktop", "kind", "media", "ram_mb", "ram_source",
)


def resolve_computed(source, image, previous, compute):
    """The publisher lists no SHA-256 (Microsoft evaluation images, TempleOS): it is computed once from
    its own file, and kept as long as the address and the size do not change."""
    if "direct" in source:
        link = source["direct"]
    else:
        link = f"https://go.microsoft.com/fwlink/?linkid={source['fwlink']}&clcid=0x409&culture=en-us&country=us"
    with request(link, "HEAD") as response:
        url = response.geturl()
        size = int(response.headers.get("Content-Length") or 0)
        modified = response.headers.get("Last-Modified")
    host = urlsplit(url).hostname or ""
    trusted_host = "fwlink" not in source or host == "microsoft.com" or host.endswith(".microsoft.com")
    if not trusted_host or not url.lower().endswith(".iso"):
        raise SourceError(f"{link}: leads to {url}")
    if size <= 0 or not modified:
        raise SourceError(f"{url}: no size or date")
    known = previous.get("url") == url and previous.get("size_bytes") == size
    sha256 = previous["sha256"] if known else compute(url)
    image.update(
        version=source["version"],
        released=parsedate_to_datetime(modified).date().isoformat(),
        url=url,
        sha256=sha256,
        size_bytes=size,
    )
    return image


def read_address(source, fetch):
    """The image address and the named groups of the pattern that found it."""
    if "latest" in source:
        with request(source["latest"], "HEAD") as response:
            text = response.geturl()
    else:
        text = fetch(source["page"])
    matches = list(re.finditer(source["pattern"], text, re.DOTALL))
    if not matches:
        raise SourceError(f"no address matches {source['pattern']}")
    order = source.get("newest_by", ["version"])
    match = max(matches, key=lambda m: [version_key(m[group] or "") for group in order]) if source.get("newest") else matches[0]
    groups = match.groupdict()
    if "url_template" in source:
        url = source["url_template"].format(**{key: quote(value) if value else value for key, value in groups.items()})
    else:
        url = source.get("url_prefix", "") + groups.get("url", match[0])
    if url.startswith("//"):
        url = "https:" + url
    if not url.startswith("https://"):
        raise SourceError(f"{url}: not https")
    return url, groups


def page_sha256(source, url, groups, known, compute):
    sha256 = groups["sha256"].lower()
    if not re.fullmatch(r"[0-9a-f]{64}", sha256):
        raise SourceError(f"{url}: published SHA-256 is not 64 hexadecimal digits")
    if not source.get("hash_names_no_file") or known == sha256:
        return sha256
    return compute(url, "sha256", sha256)


def checked_download(source, url, groups, address, sums, compute, fetch_raw):
    signature = source.get("signature", {})
    if "image_suffix" in signature:
        signed = SignedDownload(fetch_raw(address + signature["image_suffix"]), signer_of(signature))
        return compute(url, signed=signed)
    for algorithm in ("sha512", "sha1"):
        if groups.get(algorithm):
            return compute(url, algorithm, groups[algorithm].lower())
    if "verify_suffix" not in source:
        return compute(url)
    named = re.search(r"sha(?:1|256|512)|md5", source["verify_suffix"].lower())
    if not named:
        raise SourceError(f"{source['verify_suffix']}: no known hash algorithm in the name")
    lengths = {"md5": 32, "sha1": 40, "sha256": 64, "sha512": 128}
    expected = first_hash(sums(address + source["verify_suffix"]), lengths[named[0]], url.rsplit("/", 1)[-1])
    return compute(url, named[0], expected)


def read_hash(source, url, groups, known, fetch, compute, fetch_raw, verify):
    name = url.rsplit("/", 1)[-1]
    address = re.sub(*source["hash_replace"], url) if "hash_replace" in source else url

    def sums(where):
        return signed_text(source, where, fetch_raw, verify) if "signature" in source else fetch(where)

    if groups.get("sha256"):
        return page_sha256(source, url, groups, known, compute)
    if "hash_template" in source:
        return published_sha256(sums(source["hash_template"].format(**groups)), groups.get("file") or name)
    if "hash_suffix" in source:
        return published_sha256(sums(address + source["hash_suffix"]), name)
    return known or checked_download(source, url, groups, address, sums, compute, fetch_raw)


def file_name(source, url, groups):
    """A share link names its file by number, a listing may name it with spaces: the download keeps the listing's
    name, or the source's `file_name` template."""
    named = source["file_name"].format(**groups) if "file_name" in source else groups.get("file")
    if not named or url.rsplit("/", 1)[-1] == named:
        return {}
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]*", named):
        raise SourceError(f"{named}: not a plain file name")
    return {"file_name": named}


def page_date(written):
    """A mirror can rewrite file dates: the date the publisher writes in its page, `2023.04.01` or `2023-04-01`."""
    match = re.fullmatch(r"(\d{4})[.-](\d{2})[.-](\d{2})", written.strip())
    try:
        return date(*map(int, match.groups())).isoformat() if match else None
    except ValueError:
        return None


def resolve_read(source, image, previous, fetch, stat, compute, fetch_raw=fetch_bytes, verify=verify_signed):
    """Publishers without a hash list for a directory: the address comes from a page, a JSON answer or
    a redirect to the latest file, and the hash from that answer or from a file next to the image."""
    url, groups = read_address(source, fetch)
    size_bytes, released = stat(url)
    if groups.get("released"):
        released = page_date(groups["released"])
        if released is None:
            raise SourceError(f"{groups['released']!r}: not a date")
    if groups.get("size"):
        size_bytes = int(groups["size"])
    unchanged = previous.get("url") == url and previous.get("size_bytes") == size_bytes
    known = previous["sha256"] if unchanged else None
    sha256 = read_hash(source, url, groups, known, fetch, compute, fetch_raw, verify)
    image.update(
        version=source.get("version", groups.get("version")),
        released=released,
        url=url,
        sha256=sha256,
        size_bytes=size_bytes,
        **file_name(source, url, groups),
    )
    return image


def resolve_official(source, image, reach):
    """A publisher that serves no direct file: the catalog links its download page."""
    reach(source["official_page"])
    image.update(
        version=source["version"],
        released=source["released"],
        official_page=source["official_page"],
    )
    return image


def listing_sums(source, fetch):
    """The folder of the release and the name of its hash file."""
    if "folders" in source:
        base, sums = newest_folder(source, fetch)
    else:
        base = source["base"]
    if not base.startswith("https://"):
        raise SourceError(f"{base}: not https")
    if "folders" not in source:
        sums = source.get("sums") or find_in_listing(
            fetch(source.get("listing", base)), source["sums_pattern"]
        )
    return base, sums


def resolve_listing(source, image, previous, fetch, stat, compute, fetch_raw, verify):
    """A folder that publishes a hash list: the image is the newest file the list names."""
    base, sums = listing_sums(source, fetch)
    if "signature" in source:
        text = signed_text(source, base + sums, fetch_raw, verify)
    else:
        text = fetch(base + sums)
    name, version, published = pick_file(parse_sums(text), source["pattern"])
    url = source.get("download_base", base) + name
    size, released = stat(url)
    if len(published) == 64:
        sha256 = published
    elif previous.get("url") == url and previous.get("size_bytes") == size:
        sha256 = previous["sha256"]
    else:
        sha256 = compute(url, "sha512", published)
    image.update(
        version=source.get("version", version), released=released, url=url, sha256=sha256, size_bytes=size
    )
    return image


def resolve(
    source, fetch=fetch_text, stat=head, previous=None, compute=hash_url, reach=reachable,
    fetch_raw=fetch_bytes, verify=verify_signed,
):
    image = {
        key: source[key]
        for key in IMAGE_KEPT
        if key in source
    }
    previous = previous or {}
    if "signature" in source:
        fetch = lambda address: fetch_raw(address).decode("utf-8", "replace")
    if "official_page" in source:
        return resolve_official(source, image, reach)
    if "fwlink" in source or "direct" in source:
        return resolve_computed(source, image, previous, compute)
    if "page" in source or "latest" in source:
        return resolve_read(source, image, previous, fetch, stat, compute, fetch_raw, verify)
    return resolve_listing(source, image, previous, fetch, stat, compute, fetch_raw, verify)
