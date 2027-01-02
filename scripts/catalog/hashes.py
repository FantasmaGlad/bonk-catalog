# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 FantasmaGlad
import contextlib
import hashlib
import re
import time

from catalog.network import SourceError, request, require_complete, require_file, require_same_site


DOWNLOAD_SECONDS = 60 * 60


class WrongFile(SourceError):
    pass


SUMS_LINE = re.compile(r"^([0-9a-fA-F]{128}|[0-9a-fA-F]{64})\s+\*?(\S+)$")


SUMS_BSD = re.compile(r"^SHA256 \((.+)\) = ([0-9a-fA-F]{64})$")


def parse_sums(text):
    found = {}
    for line in text.splitlines():
        line = line.strip()
        if match := SUMS_LINE.match(line):
            name, published = match[2].removeprefix("./"), match[1].lower()
            if len(published) == 64 or name not in found:
                found[name] = published
        elif match := SUMS_BSD.match(line):
            found[match[1]] = match[2].lower()
    return found


def version_key(version):
    return [int(part) for part in re.findall(r"\d+", version)]


def pick_file(hashes, pattern):
    matches = []
    for name, sha256 in hashes.items():
        if match := re.fullmatch(pattern, name):
            matches.append((version_key(match[1]), name, match[1], sha256))
    if not matches:
        raise SourceError(f"no file matches {pattern}")
    _, name, version, sha256 = max(matches)
    return name, version, sha256


def find_in_listing(listing, pattern):
    names = {match[0] for match in re.finditer(pattern, listing)}
    if not names:
        raise SourceError(f"no hash file matches {pattern}")
    return max(names, key=lambda name: (version_key(name), name))


def newest_folder(source, fetch):
    """The newest folder of the publisher's listing that holds the hash file: a dated folder may receive
    other images first (OpenIndiana opens its cloud images before its installers)."""
    parent = source["folders"]
    found = re.finditer(rf'href="(?:\./)?({source["folder_pattern"]})/"', fetch(parent))
    for name in sorted({match[1] for match in found}, key=lambda name: (version_key(name), name), reverse=True):
        base = f"{parent}{name}/"
        try:
            return base, find_in_listing(fetch(base), source["sums_pattern"])
        except SourceError:
            continue
    raise SourceError(f"{parent}: no folder holds a file matching {source['sums_pattern']}")


def hash_url(url, algorithm=None, expected=None, signed=None):
    """The file's SHA-256, while checking the weaker or longer hash its publisher lists, or its signature, if any."""
    digest = hashlib.sha256()
    check = hashlib.new(algorithm) if algorithm else None
    readers = [reader for reader in (digest, check, signed) if reader is not None]
    deadline = time.monotonic() + DOWNLOAD_SECONDS
    with signed or contextlib.nullcontext(), request(url) as response:
        if len(readers) == 1:
            require_same_site(url, response)
        require_file(url, response)
        while chunk := response.read(1 << 20):
            if time.monotonic() > deadline:
                raise ConnectionError(f"{url}: still downloading after {DOWNLOAD_SECONDS // 60} minutes")
            for reader in readers:
                reader.update(chunk)
        require_complete(url, response)
        if signed:
            signed.require_valid(url)
    if check and check.hexdigest() != expected:
        raise WrongFile(f"{url}: does not match the publisher's {algorithm}")
    return digest.hexdigest()


def lines_naming(text, name):
    return [line for line in text.splitlines() if name and re.search(rf"[\s(/*]{re.escape(name)}(?:[\s)]|$)", line)]


def first_hash(text, length, name=None):
    lines = lines_naming(text, name)
    found = re.findall(rf"\b[0-9a-fA-F]{{{length}}}\b", "\n".join(lines) or text)
    if not found or (not lines and len(set(found)) > 1):
        raise SourceError(f"no hash for {name} in the publisher's file")
    return found[0].lower()


def published_sha256(text, name):
    if not lines_naming(text, name) and not re.fullmatch(r"\s*[0-9a-fA-F]{64}\s*", text):
        raise SourceError(f"the publisher's hash file does not name {name}: {' '.join(text.split())[:120]}")
    return first_hash(text, 64, name)
