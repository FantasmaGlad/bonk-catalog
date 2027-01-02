#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 FantasmaGlad
"""Usage: check_signature.py <directory written by bonk_sources.py> <catalog.json> <catalog.json.sig>

Succeeds when one key that Bonk's latest release trusts signed the catalog, as Bonk itself checks it.
"""

import sys
from pathlib import Path

from bonk_sources import key_files
from catalog.build import signed


def main():
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    keys = key_files(sys.argv[1])
    if not keys:
        sys.exit("ERROR no trusted key")
    if not signed(Path(sys.argv[2]).read_bytes(), Path(sys.argv[3]).read_bytes(), keys):
        sys.exit("ERROR the signature matches no key Bonk trusts")
    print(f"OK signed by a key Bonk trusts ({len(keys)} checked)")


if __name__ == "__main__":
    main()
