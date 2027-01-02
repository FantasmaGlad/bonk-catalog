# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 FantasmaGlad
from catalog.sites import site_of


def hash_addresses(source):
    for key in ("base", "folders", "direct"):
        if key in source:
            return [source[key]]
    start = source.get("page") or source.get("latest")
    if not start:
        return []
    if "(?P<sha256>" in source["pattern"] or "(?P<sha512>" in source["pattern"]:
        return [start]
    if "hash_template" in source:
        return [start, source["hash_template"]]
    image = source.get("url_prefix") or source.get("url_template") or start
    written = source.get("hash_replace", ("", ""))[1]
    return [start, written if written.startswith("https://") else image]


def site_errors(source, sites):
    if "signature" in source:
        unread = "(?P<sha256>" in source.get("pattern", "")
        return [f"image {source['id']}: its page gives the hash, no signature is checked"] if unread else []
    known = {site_of(source["homepage"]), *sites}
    others = sorted({site_of(address) for address in hash_addresses(source) if address.startswith("https://")} - known)
    return [f"image {source['id']}: unsigned hash read on {site}, not on the publisher's site" for site in others]


def two_pages(origins):
    return isinstance(origins, list) and len(set(origins)) >= 2 and all(o.startswith("https://") for o in origins)


def provenance_errors(sources, sites):
    errors = []
    for source in sources:
        errors += site_errors(source, sites)
        if "key_sources" in source.get("signature", {}) and not two_pages(source["signature"]["key_sources"]):
            errors.append(f"image {source['id']}: key_sources needs two https addresses")
        skipped = source.get("skipped", {})
        if not isinstance(skipped, dict) or not all(isinstance(why, str) and why for why in skipped.values()):
            errors.append(f"image {source['id']}: skipped needs a reason for each version")
    return errors
