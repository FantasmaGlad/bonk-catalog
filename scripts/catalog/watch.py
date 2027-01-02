# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 FantasmaGlad
import re
import sys
import traceback

from catalog.hashes import parse_sums, version_key
from catalog.kept import release_numbers
from catalog.limits import HostTime, source_host
from catalog.network import Memo, SourceError, fetch_text
from catalog.sources import resolve


WATCH_SECONDS = 5 * 60


ADDRESSES = ("listing", "base", "url_template", "url_prefix", "page", "latest")


RELEASE_FOLDER = re.compile(r"(https://[^?]+?/)([^/?]*?)(\d+(?:\.\d+)*)([^/?\d]*)/")


ARCHITECTURE = re.compile(r"(?:x86|amd|arm|aarch|riscv|i\d86|evb|bcm)", re.IGNORECASE)


PRERELEASE = re.compile(r"alpha|beta|preview|nightly|snapshot|testing|(?<![a-z])(?:rc|pre|dev)(?![a-z])", re.IGNORECASE)


VERSION_GROUP = re.compile(r"\(\?P<version>")


def release_folder(source):
    for key in ADDRESSES:
        for parent, before, version, after in RELEASE_FOLDER.findall(source.get(key, "")):
            if not ARCHITECTURE.search(before + version + after) and "{" not in before + after:
                return parent, before, version, after
    return None


def with_release(text, old, new, word=""):
    """The release number swapped where it stands alone, or after its own word, `SP4`; `8` in `x86_64` is no release."""
    for before, after in ((old, new), (re.escape(old), re.escape(new))):
        text = re.sub(rf"(?<![\w.]){word}{re.escape(before)}(?!\d)", lambda _: word + after, text)
    return text


def moved(value, old, new, word):
    if isinstance(value, dict):
        return {key: moved(item, old, new, word) for key, item in value.items()}
    if isinstance(value, list):
        return [moved(item, old, new, word) for item in value]
    return with_release(value, old, new, word) if isinstance(value, str) else value


def published(source):
    return resolve(source, compute=lambda *_, **__: "0" * 64, verify=lambda data, *_: data)


def newer(version, tracked):
    number, followed = version_key(version), [version_key(one) for one in tracked]
    latest = max(followed)
    if number[:2] > latest[:2]:
        return len(latest) > 1 or number[0] > latest[0]
    line = [one for one in followed if len(one) == len(number) > 1 and one[:-1] == number[:-1]]
    return bool(line) and number > max(line)


def folder_releases(source, folder, tracked, fetch, listings):
    parent, before, _, after = folder
    index = source.get("releases", parent)
    if index not in listings:
        try:
            listings[index] = fetch(index)
        except (OSError, ValueError, SourceError) as error:
            print(f"{index}: release listing unreadable: {error}", file=sys.stderr)
            listings[index] = ""
    listed = re.findall(rf'(?:"|/){re.escape(before)}(\d+(?:\.\d+)*){re.escape(after)}/', listings[index])
    return [version for version in sorted(set(listed), key=version_key) if newer(version, tracked)]


def takes_highest(source, version_pattern):
    chosen = "page" not in source or source.get("newest")
    return chosen and not re.search(r"\d", re.sub(r"\\.|\{[\d,]*\}", "", version_pattern))


def named_releases(source, image, fetch):
    if {"folders", "version"} & source.keys() or not {"page", "sums"} & source.keys():
        return []
    pattern = source["pattern"]
    start = VERSION_GROUP.search(pattern) or re.search(r"\((?!\?)", pattern)
    if not start:
        return []
    end = closing(pattern, start.end())
    if takes_highest(source, pattern[start.end():end]):
        return []
    opened = pattern[:start.end()] + r"\d+(?:\.\d+)*" + pattern[end:]
    text = fetch(source["page"] if "page" in source else source["base"] + source["sums"])
    if "page" in source:
        found = [(match[0], match["version"]) for match in re.finditer(opened, text, re.DOTALL)]
    else:
        found = [(name, match[1]) for name in parse_sums(text) if (match := re.fullmatch(opened, name))]
    current = release_numbers(image["version"])
    return sorted({v for name, v in found if release_numbers(v) > current and not PRERELEASE.search(name)}, key=version_key)


def closing(pattern, position):
    depth = 1
    while depth:
        if pattern[position] == "\\":
            position += 1
        elif pattern[position] in "()":
            depth += 1 if pattern[position] == "(" else -1
        position += 1
    return position - 1


def followed_sources(sources):
    return [source for source in sources if source.get("channel") != "archive" and "official_page" not in source]


def skipped_versions(sources):
    skipped = {}
    for source in sources:
        skipped.setdefault(source["family"], set()).update(source.get("skipped", {}))
    return skipped


def groups_of(sources):
    groups, tracked = {}, {}
    for source in followed_sources(sources):
        folder = release_folder(source)
        if folder is None:
            continue
        parent, before, version, after = folder
        tracked.setdefault((source["family"], before, after), set()).add(version)
        template = with_release(source.get("base") or source.get("page") or source["latest"], version, "{}")
        kept = groups.setdefault((source["family"], parent, template), (source, folder))
        if version_key(kept[1][2]) < version_key(version):
            groups[(source["family"], parent, template)] = (source, folder)
    return groups, tracked


def newer_folders(source, folder, tracked, fetch, listings, probe):
    parent, before, old, after = folder
    word = re.search(r"[A-Za-z]*$", before)[0]
    for version in folder_releases(source, folder, tracked[(source["family"], before, after)], fetch, listings):
        candidate = moved(source, old, version, word)
        try:
            image = probe(candidate)
        except (OSError, ValueError, SourceError):
            continue
        if not PRERELEASE.search(image["url"].rsplit("/", 1)[-1]):
            named = image["version"] if re.search(r"\d", before) else version
            yield {"family": source["family"], "version": named, "where": f"{parent}{before}{version}{after}/"}


def newer_names(source, image, versions, fetch):
    for version in named_releases(source, image, fetch):
        if tuple(release_numbers(version)) not in versions[source["family"]]:
            yield {"family": source["family"], "version": version, "where": source.get("page") or source["base"]}


def readings(sources, images, fetch, probe):
    (groups, tracked), listings = groups_of(sources), {}
    for source, folder in groups.values():
        yield source, newer_folders(source, folder, tracked, fetch, listings, probe)
    published_by, versions = {image["id"]: image for image in images}, {}
    for image in images:
        versions.setdefault(image["family"], set()).add(tuple(release_numbers(image.get("version", ""))))
    for source in followed_sources(sources):
        image = published_by.get(source["id"])
        if image and "version" in image:
            yield source, newer_names(source, image, versions, fetch)


def answers(source, reading, time_of):
    try:
        with time_of(source_host(source)):
            return list(reading)
    except (OSError, ValueError, SourceError) as error:
        print(f"{source['id']}: releases not read: {error}", file=sys.stderr)
    except Exception as error:
        traceback.print_exception(error)
    return []


def newer_releases(sources, images=(), fetch=None, probe=published):
    fetch, time_of = fetch or Memo(fetch_text), HostTime(WATCH_SECONDS)
    skipped, found = skipped_versions(sources), []
    for source, reading in readings(sources, images, fetch, probe):
        for update in answers(source, reading, time_of):
            if update not in found and update["version"] not in skipped[update["family"]]:
                found.append(update)
    return found
