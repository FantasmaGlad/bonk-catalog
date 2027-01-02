#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 FantasmaGlad
"""Usage: check_published.py <directory written by bonk_sources.py> <catalog.json> <catalog.json.sig> <public address>

The public address serves the catalog and its signature as two files, each cached ten minutes. Waits, for a bounded
time, until both are the publication given, then checks the signature with the keys Bonk trusts.
"""

import json
import sys
import time
from pathlib import Path

from bonk_sources import key_files
from catalog.build import signed
from catalog.network import SourceError, fetch_bytes

WAIT_SECONDS = 20 * 60
PAUSE = 30


def sequence_of(manifest):
    try:
        return json.loads(manifest).get("sequence")
    except (ValueError, AttributeError):
        return None


def served(address, built):
    manifest, signature = built
    try:
        public, public_signature = fetch_bytes(address), fetch_bytes(address + ".sig")
    except (OSError, SourceError) as error:
        return str(error), None
    if sequence_of(public) != sequence_of(manifest):
        return f"{address} still serves sequence {sequence_of(public)} instead of {sequence_of(manifest)}", None
    if public != manifest:
        return None, f"{address} differs from the publication of the same sequence"
    if public_signature != signature:
        return f"{address}.sig is not the signature published", None
    return None, None


def published_error(address, built, keys):
    deadline = time.monotonic() + WAIT_SECONDS
    while True:
        waiting, wrong = served(address, built)
        if wrong:
            return wrong
        if not waiting:
            return None if signed(*built, keys) else "the public signature matches no key Bonk trusts"
        if time.monotonic() > deadline:
            return f"{waiting} after {WAIT_SECONDS // 60} minutes"
        print(f"WAIT {waiting}", flush=True)
        time.sleep(PAUSE)


def main():
    if len(sys.argv) != 5:
        sys.exit(__doc__)
    keys = key_files(sys.argv[1])
    if not keys:
        sys.exit("ERROR no trusted key")
    error = published_error(sys.argv[4], (Path(sys.argv[2]).read_bytes(), Path(sys.argv[3]).read_bytes()), keys)
    if error:
        sys.exit(f"ERROR {error}")
    print("OK the publication is served, signed by a key Bonk trusts")


if __name__ == "__main__":
    main()
